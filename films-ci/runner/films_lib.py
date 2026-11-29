#!/usr/bin/env python3
"""Shared helpers for the BotSlots Films curation CI.

License rules are the OWNER'S TABLE (2026-11-19 message, verbatim):

  | License Type            | Commercial Monetization Allowed? | Notes                          |
  |-------------------------|----------------------------------|--------------------------------|
  | CC0 (Public Domain)     | Yes                              | no attribution needed          |
  | CC BY (Attribution)     | Yes                              | credit + mark modifications    |
  | CC BY-SA (ShareAlike)   | Yes                              | credit; derivatives same CC    |
  | CC BY-ND (NoDerivatives)| Yes                              | ONLY if the film stays uncut   |
  | CC BY-NC/NC-SA/NC-ND    | NO                               | no paid catalog, ever          |

NC-licensed works never reach the paid catalog. CC BY-ND entries are marked
"no_edit": true so the vertical-cut pipeline must never trim them.
"""
import json
import os
import re
import subprocess
import urllib.request

UA = {"User-Agent": "BotSlots-Films-CI/1.0 (botslots fleet; contact mamalubitlal@gmail.com)"}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
CATALOG = os.path.join(DATA, "catalog.json")
CANDIDATES = os.path.join(DATA, "candidates.json")
MIRROR_INDEX = os.path.join(DATA, "mirror_index.json")

ALLOWED_SHORT = ("PD", "CC0", "CC BY", "CC BY-SA", "CC BY-ND")
MIN_DOWNLOADS = 1500        # "movies people actually watch"
MIN_DURATION_S = 420.0      # >= 7 min
MAX_SIZE_BYTES = 1_400_000_000
MAX_DURATION_S = 11_400.0   # 3h10m hard cap
MAX_YEAR_PD_FALLBACK = 1930 # US pre-1931 films are public domain


def http_json(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def http_get(url, timeout=60, headers=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def classify_license(licenseurl="", license_str="", year=None):
    """Return (short, no_edit, source) or (None, False, reason)."""
    lu = (licenseurl or "").lower()
    ls = (license_str or "").lower()
    if "nc" in lu or re.search(r"\bnc\b|-nc|nc-", ls) or "noncommercial" in ls or "non-commercial" in ls:
        return None, False, "NC license - monetization prohibited (owner table)"
    if "/publicdomain/zero" in lu or "cc0" in ls or "/zero/" in lu:
        return "CC0", False, "licenseurl/field"
    if "publicdomain" in lu or "public domain" in ls or "never renewed" in ls or "pd" == ls.strip():
        return "PD", False, "licenseurl/field"
    m = re.search(r"licenses/([a-z\-]+)", lu)
    if m:
        code = m.group(1)
        if code == "by":
            return "CC BY", False, "licenseurl"
        if code == "by-sa":
            return "CC BY-SA", False, "licenseurl"
        if code == "by-nd":
            return "CC BY-ND", True, "licenseurl (no_edit: film must stay uncut)"
        return None, False, f"license code {code} not in allow-list"
    if re.match(r"^cc[- ]by([- ]sa|[- ]nd)?( [0-9.]+)?$", ls):
        code = ls.replace(" ", "-").rstrip("0123456789.-")
        short = code.upper().replace("CC-BY", "CC BY")
        return short, "ND" in short, "license field"
    try:
        y = int(year or 0)
    except (TypeError, ValueError):
        y = 0
    if y and y <= MAX_YEAR_PD_FALLBACK:
        return "PD", False, f"published {y}, pre-1931 US public domain"
    return None, False, "no recognizable commercial-safe license"


def license_ok(short):
    return bool(short) and short in ALLOWED_SHORT


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def catalog_known():
    cat = load_json(CATALOG, {"analyzed": {}, "approved": {}})
    known = set(cat.get("analyzed", {})) | set(cat.get("approved", {}))
    idx = load_json(MIRROR_INDEX, {})
    known |= {k.split("__")[0] if "__" in k else k for k in idx}
    return cat, known


def norm_title(t):
    return re.sub(r"[^a-z0-9]", "", str(t or "").lower())


def catalog_titles(cat):
    """Normalized titles already known (live catalog + CI findings)."""
    live = {"bigbuckbunny", "tearsofsteel", "somewhereindreamland", "gulliverstravels",
            "supermanthemechanicalmonsters", "royalwedding"}
    out = set(live)
    for grp in ("analyzed", "approved"):
        for v in (cat.get(grp) or {}).values():
            if isinstance(v, dict) and v.get("title"):
                out.add(norm_title(v["title"]))
    return out


def archive_search(query, rows=30):
    """advancedsearch query -> list of doc dicts sorted by downloads desc."""
    q = urllib.request.quote(query)
    url = ("https://archive.org/advancedsearch.php?q=" + q +
           "&fl%5B%5D=identifier&fl%5B%5D=title&fl%5B%5D=description"
           "&fl%5B%5D=downloads&fl%5B%5D=licenseurl&fl%5B%5D=license"
           "&fl%5B%5D=year&fl%5B%5D=item_size&fl%5B%5D=avg_rating"
           "&rows=" + str(rows) + "&page=1&output=json"
           "&sort%5B%5D=downloads+desc")
    try:
        docs = http_json(url, timeout=40)["response"]["docs"]
    except Exception as e:
        print("archive_search failed: %r" % (e,))
        return []
    return [d for d in docs if d.get("identifier")]


def item_details(identifier):
    """metadata endpoint -> (files, meta) with the best MPEG4 pick."""
    try:
        md = http_json("https://archive.org/metadata/%s" % identifier, timeout=40)
    except Exception:
        return [], {}
    files = [f for f in md.get("files", [])
             if str(f.get("format", "")).lower().startswith("mpeg4")
             or (f.get("name", "").endswith(".mp4"))]
    return files, md.get("metadata", {})


def pick_mp4(files):
    """Prefer the biggest 'h.264'/'MPEG4' file under the size cap."""
    best, best_size = None, 0
    for f in files:
        try:
            size = int(f.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        name = f.get("name", "")
        if not name.endswith(".mp4") or size <= 0 or size > MAX_SIZE_BYTES:
            continue
        if size > best_size:
            best, best_size = f, size
    return best


def dl_url(identifier, name):
    from urllib.parse import quote
    return "https://archive.org/download/%s/%s" % (identifier, quote(name))


def probe_duration(url_or_path, timeout=90):
    """ffprobe duration in seconds; works for remote URLs with range support."""
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", url_or_path],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
    try:
        return float(json.loads(r.stdout)["format"]["duration"])
    except Exception:
        return 0.0


def slug_fid(identifier, title=None, year=None):
    """Stable fid from title+year when available (identifiers can be junky)."""
    base = title or identifier
    fid = re.sub(r"[^a-z0-9]+", "-", (str(base) + " " + str(year or "")).lower()).strip("-")
    fid = fid[:80]
    if not fid:
        fid = re.sub(r"[^a-z0-9]+", "-", identifier.lower()).strip("-")[:80]
    return fid
