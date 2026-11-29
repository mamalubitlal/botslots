#!/usr/bin/env python3
"""Metadata enrichment via opencode zen free-tier TEXT model: RU+EN catalog
descriptions, watchability score, and an independent license sanity verdict
against the owner's table. Graceful fallback to heuristic copy if zen fails.
"""
import json
import re
import subprocess

TEXT_MODEL = "opencode/deepseek-v4.1-flash-free"

PROMPT = """You curate a paid classic-movie catalog (BotSlots Films).
Below is archive.org metadata for one film.

TITLE: %s
YEAR: %s
LICENSE: %s (%s)
ARCHIVE DOWNLOADS: %s
DESCRIPTION: %s

License table (owner): CC0 / CC BY / CC BY-SA / CC BY-ND (uncut only) = paid
OK. Anything with NC = never monetize. PD = OK.
%s
Reply with ONLY this JSON (no markdown fences):
{"desc_en": "<2 sentences, hooky but factual>",
 "desc_ru": "<2 sentences in Russian, natural tone>",
 "watchability": <1-10, would modern viewers finish it?>,
 "best_for_clips": true/false,
 "license_verdict": "<OK: <short license> | REJECT: <reason>>",
 "credit": "<on-screen credit line: title (c) year source>"}"""


def zen_enrich(cand):
    prompt = PROMPT % (cand["title"], cand.get("year") or "?", cand.get("license", ""),
                       cand.get("license_short"), cand.get("downloads"),
                       (cand.get("desc") or "")[:500],
                       ("NOTE: license says ND - the film must never be cut."
                        if cand.get("no_edit") else ""))
    cmd = ["timeout", "-k", "5", "180", "opencode", "run", "--format", "json",
           "-m", TEXT_MODEL, prompt]
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=200)
        if r.returncode != 0:
            return None
        text = ""
        for line in r.stdout.decode("utf-8", "replace").splitlines():
            try:
                ev = json.loads(line)
            except Exception:
                continue
            if ev.get("type") == "text":
                text += ev["part"].get("text", "")
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return None
        return json.loads(m.group(0))
    except Exception:
        return None


def enrich(cand):
    z = zen_enrich(cand) or {}
    watch = z.get("watchability")
    try:
        watch = int(watch)
    except (TypeError, ValueError):
        watch = 5
    verdict = str(z.get("license_verdict") or "")
    if verdict.upper().startswith("REJECT"):
        license_ok_flag = False
        reject_reason = verdict
    elif cand.get("license_short") in ("PD", "CC0", "CC BY", "CC BY-SA", "CC BY-ND"):
        license_ok_flag = True
        reject_reason = ""
    else:
        license_ok_flag = False
        reject_reason = "license not in allow-list"
    return {
        "desc_en": str(z.get("desc_en") or cand.get("desc") or cand["title"])[:300],
        "desc_ru": str(z.get("desc_ru") or cand["title"] + " — классика на BotSlots Films.")[:300],
        "watchability": watch,
        "best_for_clips": bool(z.get("best_for_clips", True)) and not cand.get("no_edit"),
        "license_ok": license_ok_flag,
        "license_verdict": verdict or ("OK: " + str(cand.get("license_short"))),
        "reject_reason": reject_reason,
        "credit": str(z.get("credit") or "%s (%s)" % (cand["title"], cand.get("year") or "n/a"))[:120],
        "zen_used": bool(z),
    }
