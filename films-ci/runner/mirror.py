#!/usr/bin/env python3
"""Mirror storage: keep every approved film as a GitHub Release asset.

Repo layout doubles as free storage:
  * release tag `library` holds `<fid>.mp4` assets (up to 2 GB each);
  * data/mirror_index.json maps fid -> asset name -> download info.

This is the second storage layer: VPS disk (primary) + Backblaze B2 bucket
videosbotslots (existing) + this GitHub release (redundant mirror), all on
logins the fleet already owns. Auth for private asset downloads = repo PAT
(used server-side on the VPS only, never committed).
"""
import json
import os
import urllib.request
import urllib.error

from films_lib import MIRROR_INDEX, dl_url, load_json, save_json, slug_fid

API = "https://api.github.com/repos/%s" % os.environ.get("FILMS_REPO", "")
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")


def _hdr(extra=None, json_body=True):
    h = {"Authorization": "Bearer " + TOKEN, "User-Agent": "films-mirror/1.0",
         "Accept": "application/vnd.github+json"}
    if json_body:
        h["Content-Type"] = "application/json"
    h.update(extra or {})
    return h


def _call(url, data=None, method=None, extra=None, raw=False):
    req = urllib.request.Request(url, data=data, headers=_hdr(extra), method=method)
    with urllib.request.urlopen(req, timeout=120) as r:
        body = r.read()
    return body if raw else (json.loads(body) if body else {})


def get_release():
    try:
        return _call(API + "/releases/tags/library")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return _call(API + "/releases", json.dumps({
                "tag_name": "library", "name": "BotSlots Films mirror library",
                "body": "Redundant storage mirror for chator.space/movie. Films are PD/CC per owner license table.",
                "draft": False, "prerelease": False}).encode(), "POST")
        raise


def asset_names(release):
    return {a["name"]: a for a in release.get("assets", [])}


def upload_asset(release, name, path):
    up = release.get("upload_url", "").split("{", 1)[0]
    url = "%s?name=%s" % (up, urllib.request.quote(name))
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        data = fh.read()
    req = urllib.request.Request(url, data=data, method="POST", headers=_hdr({
        "Content-Type": "application/octet-stream", "Content-Length": str(size)},
        json_body=False))
    with urllib.request.urlopen(req, timeout=1800) as r:
        return json.loads(r.read())


def download_asset(asset_api_url, dest, pat=None):
    """Server-side fetch for the VPS promote script (PAT-authenticated)."""
    h = {"Authorization": "Bearer " + (pat or TOKEN or ""),
         "Accept": "application/octet-stream", "User-Agent": "films-promote/1.0"}
    req = urllib.request.Request(asset_api_url, headers=h)
    with urllib.request.urlopen(req, timeout=3600) as r, open(dest, "wb") as fh:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
    return os.path.getsize(dest)


def mirror_film(identifier, fname, fid, release=None, assets=None):
    """Download from archive.org and store as release asset. Returns info."""
    release = release or get_release()
    assets = assets if assets is not None else asset_names(release)
    name = slug_fid(fid) + ".mp4"
    if name in assets:
        return {"fid": fid, "asset": name, "state": "already-mirrored",
                "url": assets[name]["url"], "api_url": assets[name]["url"]}
    import tempfile
    import subprocess
    tmp = os.path.join(tempfile.mkdtemp(prefix="mirr_"), name)
    subprocess.run(["curl", "-sL", "--max-time", "2400", "-o", tmp,
                    dl_url(identifier, fname)], timeout=2500, check=True)
    if os.path.getsize(tmp) < 100_000:
        return {"fid": fid, "asset": name, "state": "download-failed"}
    a = upload_asset(release, name, tmp)
    os.remove(tmp)
    return {"fid": fid, "asset": name, "state": "mirrored",
            "size_mb": round(a.get("size", 0) / 1048576, 1), "url": a.get("url"),
            "api_url": a.get("url")}


def update_index(entries):
    idx = load_json(MIRROR_INDEX, {})
    for e in entries:
        if e.get("state") in ("mirrored", "already-mirrored"):
            idx[e["fid"]] = {"asset": e["asset"], "api_url": e.get("api_url") or e.get("url"),
                             "size_mb": e.get("size_mb")}
    save_json(MIRROR_INDEX, idx)
    return idx
