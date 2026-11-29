#!/usr/bin/env python3
"""Curate: find movies that (a) fall under the owner's commercial license
table and (b) people actually watch.

Strategy: a seed list of classics with a proven real audience (they already
get millions of views on YouTube/Tubi in the public-domain circuit), crossed
with archive.org license metadata + download counts, plus a blind discovery
query over CC-licensed films. Everything is license-gated per owner table.
"""
import re

from films_lib import (MIN_DOWNLOADS, archive_search, item_details, pick_mp4,
                       classify_license, license_ok, norm_title, slug_fid)

SEEDS = [
    # (archive title query, expected year hint) - classics with real audiences
    ("night of the living dead 1968", 1968),
    ("nosferatu 1922", 1922),
    ("cabinet of dr caligari", 1920),
    ("metropolis lang 1927", 1927),
    ("his girl friday", 1940),
    ("plan 9 from outer space", 1959),
    ("charade 1963", 1963),
    ("the general keaton", 1926),
    ("sherlock jr keaton", 1924),
    ("safety last keaton", 1923),
    ("phantom of the opera 1925", 1925),
    ("battleship potemkin", 1925),
    ("house on haunted hill 1959", 1959),
    ("carnival of souls", 1962),
    ("last man on earth 1964", 1964),
    ("d.o.a. 1949", 1949),
    ("hitch-hiker 1953", 1953),
    ("beat the devil 1953", 1953),
    ("the little shop of horrors 1960", 1960),
    ("the kid chaplin", 1921),
]

DISCOVERY_QUERIES = [
    # NC is rejected client-side by classify_license (owner table)
    'mediatype:(movies) AND licenseurl:*creativecommons.org/licenses/by* AND downloads:[2000 TO *] AND year:[1910 TO 1980]',
    'mediatype:(movies) AND licenseurl:*publicdomain* AND downloads:[5000 TO *] AND year:[1910 TO 1965]',
]


def _desc(d):
    ds = d.get("description")
    if isinstance(ds, list):
        ds = " ".join(str(x) for x in ds)
    return re.sub(r"<[^>]+>", " ", str(ds or ""))[:400].strip()


def candidates_from_search(query, known, known_titles, out, limit=6, expect_year=None):
    for d in archive_search(query, rows=20):
        ident = d["identifier"]
        if ident in known or any(c["identifier"] == ident for c in out):
            continue
        if norm_title(d.get("title")) in known_titles:
            continue  # same film, different archive item (variant rip)
        try:
            downloads = int(d.get("downloads") or 0)
        except (TypeError, ValueError):
            downloads = 0
        if downloads < MIN_DOWNLOADS:
            continue
        short, no_edit, lic_src = classify_license(
            d.get("licenseurl") or "", d.get("license") or "", d.get("year"))
        if not license_ok(short):
            continue
        files, meta = item_details(ident)
        f = pick_mp4(files)
        if not f:
            continue  # no usable mp4 under the size cap
        out.append({
            "identifier": ident,
            "title": str(d.get("title") or meta.get("title") or ident)[:120],
            "year": int(d.get("year") or meta.get("year") or 0),
            "downloads": downloads,
            "license": (d.get("licenseurl") or d.get("license") or "")[:160],
            "license_short": short,
            "license_source": lic_src,
            "no_edit": no_edit,
            "file": f["name"],
            "size_mb": round(int(f["size"]) / 1048576, 1),
            "desc": _desc(d),
            "seeds_matched": None if expect_year is None else True,
        })
        if len(out) >= limit:
            return out
    return out


def curate(known, known_titles):
    """Return deduped candidate list, license-clean and popular."""
    out = []
    for title_q, year in SEEDS:
        # NOTE: no format: filter - pick_mp4() gates the file client-side;
        # archive 'format' tokens vary too much to trust server-side.
        q = ('mediatype:(movies) AND title:("%s") AND year:%d'
             % (title_q.replace('"', ""), year))
        try:
            candidates_from_search(q, known, known_titles, out, limit=1, expect_year=year)
        except Exception as e:
            print("seed failed:", title_q, repr(e))
        if len(out) >= 6:
            break
    if len(out) < 2:
        for q in DISCOVERY_QUERIES:
            try:
                candidates_from_search(q, known, known_titles, out, limit=4)
            except Exception as e:
                print("discovery failed:", q[:60], repr(e))
            if len(out) >= 4:
                break
    return out


if __name__ == "__main__":
    import json
    import os
    import time
    from films_lib import CATALOG, catalog_known, catalog_titles, save_json
    cat, known = catalog_known()
    cand = curate(known, catalog_titles(cat))
    out_path = os.path.join(os.path.dirname(CATALOG), "curated.json")
    save_json(out_path, {"ts": __import__("time").time(), "candidates": cand})
    print("curated:", len(cand), "->", out_path)
    for c in cand:
        print("  -", c["identifier"], c["license_short"], f'{c["downloads"]}dl',
              f'{c["size_mb"]}MB', "(no_edit)" if c["no_edit"] else "")
