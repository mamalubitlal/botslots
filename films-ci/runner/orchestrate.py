#!/usr/bin/env python3
"""Orchestrate the films CI run:

  curate (license table + popularity) -> enrich (zen text model)
  -> ad-break analysis (zen VL model on frames) -> approve gate
  -> mirror to GitHub release -> commit-ready JSON in data/.

Approve gate = license in owner table AND watchability >= 6/10 AND media
within caps. Everything degrades gracefully: if the zen free tier is
unavailable, heuristics still produce a usable candidate with zen_used=false.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import adbreak  # noqa: E402
import curate as curate_mod  # noqa: E402
import enrich as enrich_mod  # noqa: E402
import mirror as mirror_mod  # noqa: E402
from films_lib import (CATALOG, CANDIDATES, MAX_DURATION_S, catalog_known,  # noqa: E402
                       catalog_titles, load_json, probe_duration, save_json,
                       slug_fid)

ANALYZE_BUDGET = 3
MIRROR_BUDGET = 2
WATCHABILITY_GATE = 6


def main():
    started = time.time()
    cat, known = catalog_known()
    print("known fids:", len(known))

    cands = curate_mod.curate(known, catalog_titles(cat))
    print("curated:", len(cands))

    zen_ok = 0
    zen_fail = 0
    analyzed, approved, mirrored = [], [], []

    for c in cands[:ANALYZE_BUDGET]:
        fid = slug_fid(c["identifier"], c.get("title"), c.get("year"))
        e = enrich_mod.enrich(c)
        zen_ok += 1 if e.get("zen_used") else 0
        zen_fail += 0 if e.get("zen_used") else 1

        url_probe = None
        dur = 0.0
        try:
            from films_lib import dl_url
            dur = probe_duration(dl_url(c["identifier"], c["file"]), timeout=120)
        except Exception:
            dur = 0.0
        ab = adbreak.analyze(c["identifier"], c["file"], dur,
                             allow_clip=not c.get("no_edit"))
        zen_ok += 1 if ab.get("zen_used") else 0
        zen_fail += 0 if ab.get("zen_used") else 1

        rec = {**c, **e, "ad_break": ab, "fid": fid,
               "approve": bool(e["license_ok"]) and e["watchability"] >= WATCHABILITY_GATE,
               "runtime_s": ab.get("runtime_s") or round(dur, 1)}
        if rec["runtime_s"] and (rec["runtime_s"] > MAX_DURATION_S or rec["runtime_s"] < 420):
            rec["approve"] = False
            rec["reject_reason"] = rec.get("reject_reason") or "runtime outside 7min..3h10m"
        analyzed.append(rec)
        if rec["approve"]:
            approved.append(rec)

    if approved and MIRROR_BUDGET > 0:
        rel = mirror_mod.get_release()
        assets = mirror_mod.asset_names(rel)
        for rec in approved[:MIRROR_BUDGET]:
            try:
                info = mirror_mod.mirror_film(rec["identifier"], rec["file"],
                                              rec["fid"], release=rel, assets=assets)
                rec["mirror"] = info
                assets[info["asset"]] = {"name": info["asset"], "url": info.get("api_url")}
                if info["state"] in ("mirrored", "already-mirrored"):
                    mirrored.append(rec["fid"])
            except Exception as ex:
                rec["mirror"] = {"state": "error", "error": repr(ex)[:200]}

    if mirrored:
        mirror_mod.update_index([r.get("mirror", {}) | {"fid": r["fid"]}
                                 for r in analyzed if r.get("mirror")])

    # Catalog memory: only keep entries that are fully processed (approved
    # AND mirrored). Mirror-failed films stay unknown -> retried next run.
    for rec in analyzed:
        fully = rec["approve"] and rec.get("mirror", {}).get("state") in ("mirrored", "already-mirrored")
        if rec["approve"] and not fully:
            print("retry-later (mirror not ok):", rec["fid"],
                  rec.get("mirror", {}).get("state"))
            continue
        cat["analyzed"][rec["fid"]] = {
            "ts": time.time(), "title": rec["title"], "license_short": rec["license_short"],
            "downloads": rec["downloads"], "watchability": rec["watchability"]}
        if rec["approve"]:
            cat["approved"][rec["fid"]] = rec
    save_json(CATALOG, cat)
    save_json(CANDIDATES, {
        "ts": time.time(), "zen_calls_ok": zen_ok, "zen_calls_failed": zen_fail,
        "analyzed": analyzed, "approved_fids": [r["fid"] for r in approved],
        "mirrored_fids": mirrored,
        "run_seconds": round(time.time() - started, 1)})
    print("RUN DONE: analyzed=%d approved=%d mirrored=%d zen_ok=%d zen_fail=%d"
          % (len(analyzed), len(approved), len(mirrored), zen_ok, zen_fail))
    for r in analyzed:
        print("  %-50s %s w=%d %s%s" % (r["fid"], r["license_short"], r["watchability"],
              "APPROVED" if r["approve"] else ("reject: " + (r.get("reject_reason") or "gate")),
              " +mirror" if r.get("mirror", {}).get("state", "").startswith("mirror") else ""))


if __name__ == "__main__":
    main()
