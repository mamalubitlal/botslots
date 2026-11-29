#!/usr/bin/env python3
"""Ad-break analysis: use opencode zen (free tier) VIDEO-SEEING model to pick
the best mid-roll ad break time for a movie, plus the best 30s window for a
vertical clip.

Method:
  1. stream three 40s windows of the film (35% / 45% / 55% runtime) via
     ffmpeg range requests (cheap, no full download);
  2. scene-detect each window locally (ffmpeg select=gt(scene,...));
  3. extract 6 small JPEG frames across the windows;
  4. opencode run --model opencode/nemotron-3.5-super-vl-free -f frames...
     -> strict JSON verdict {best_break_s, alt_break_s, clip_window,
     reason, hook_score};
  5. graceful fallback: nearest-to-40% scene cut wins (no zen needed).

CC BY-ND films MUST stay uncut, so for them only `best_break_s` (a mid-roll
ad timestamp) is produced - never a clip window.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile

from films_lib import dl_url, probe_duration

VL_MODEL = "opencode/nemotron-3.5-super-vl-free"
TEXT_MODEL = "opencode/deepseek-v4.1-flash-free"


def _run(cmd, timeout=180):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout)


def stream_windows(url, dur, windows=3, win_len=40.0):
    """Download win_len seconds at each window start as mp4 chunks."""
    paths = []
    for i in range(windows):
        t = max(1.0, dur * (0.35 + 0.10 * i) - win_len / 2)
        out = os.path.join(_DIR, f"win{i}_{int(t)}.mp4")
        r = _run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                  "-ss", f"{t:.1f}", "-i", url, "-t", f"{win_len:.1f}",
                  "-c", "copy", "-movflags", "+faststart", out], timeout=120)
        if r.returncode == 0 and os.path.getsize(out) > 50_000:
            paths.append((float(t), out))
    return paths


def scene_cuts(path):
    """Scene-change timestamps (seconds, local to the chunk)."""
    r = _run(["ffmpeg", "-i", path, "-vf",
              "select='gt(scene,0.30)',showinfo", "-f", "null", "-"],
             timeout=120)
    cuts = []
    for line in r.stderr.decode("utf-8", "replace").splitlines():
        m = re.search(r"pts_time:([0-9.]+)", line)
        if m:
            cuts.append(float(m.group(1)))
    return cuts


def grab_frames(url, dur, count=6):
    """count JPEG frames spread over 30%..60% runtime."""
    frames = []
    for i in range(count):
        t = dur * (0.30 + 0.30 * i / max(1, count - 1))
        out = os.path.join(_DIR, f"frame_{i}_{int(t)}.jpg")
        r = _run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                  "-ss", f"{t:.1f}", "-i", url, "-frames:v", "1",
                  "-vf", "scale=480:-2", "-q:v", "5", out], timeout=90)
        if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 3_000:
            frames.append((float(t), out))
    return frames


PROMPT = """You are picking the best mid-roll AD BREAK for a classic movie.
Attached: %d frames, named frame_<index>_<seconds>.jpg - the filename tells you
the exact timestamp inside the film. Judging criteria: a moment where the scene
changes or the plot pauses, nothing shocking or suspenseful on screen, viewer
does not lose the thread. Also pick a %s window of maximum visual interest for
a vertical short clip. Reply with ONLY this JSON, no markdown:
{"best_break_s": <number>, "alt_break_s": <number>, "clip_start_s": <number>, "hook_score": <1-10>, "reason": "<max 25 words>"}"""


def zen_verdict(frames, allow_clip):
    """opencode CLI + zen VL model -> dict or None."""
    if not frames:
        return None
    clip_rule = "30s" if allow_clip else "DISABLED (reply clip_start_s: null - film must stay uncut)"
    prompt = PROMPT % (len(frames), clip_rule)
    cmd = ["timeout", "-k", "5", "240", "opencode", "run", "--format", "json",
           "-m", VL_MODEL, prompt]
    for _, p in frames:
        cmd += ["-f", p]
    try:
        r = _run(cmd, timeout=260)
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
        d = json.loads(m.group(0))
        for k in ("best_break_s", "alt_break_s"):
            if k in d and d[k] is not None:
                d[k] = float(d[k])
        return d
    except Exception:
        return None


def heuristic(frames, cuts_abs, dur):
    """Fallback: frame closest to 40% runtime near a scene cut."""
    target = dur * 0.40
    best_t = min((t for t, _ in frames), key=lambda t: abs(t - target),
                 default=dur * 0.40) if frames else target
    near = [c for c in cuts_abs if abs(c - best_t) < 45]
    if near:
        best_t = min(near, key=lambda c: abs(c - target))
    return {"best_break_s": round(best_t, 1),
            "alt_break_s": None,
            "clip_start_s": None,
            "hook_score": 5,
            "reason": "heuristic: nearest scene cut to 40% runtime"}


_DIR = tempfile.mkdtemp(prefix="adbreak_")


def analyze(identifier, fname, dur, allow_clip=True):
    """Full pipeline for one film. Returns dict with break + meta."""
    global _DIR
    url = dl_url(identifier, fname)
    if not dur or dur <= 0:
        dur = probe_duration(url) or 0.0
    if not dur:
        return {"ok": False, "error": "no duration"}
    wins = stream_windows(url, dur)
    cuts_abs, frames = [], []
    for t0, p in wins:
        cuts_abs += [round(t0 + c, 1) for c in scene_cuts(p)]
    frames = grab_frames(url, dur)
    for _, p in wins:
        try:
            os.remove(p)
        except OSError:
            pass
    v = zen_verdict(frames, allow_clip)
    used_zen = bool(v)
    if not v:
        v = heuristic(frames, cuts_abs, dur)
    # sanity: clamp verdicts into runtime
    for k in ("best_break_s", "alt_break_s", "clip_start_s"):
        if v.get(k) is not None:
            v[k] = round(min(max(float(v[k]), dur * 0.05), dur * 0.95), 1)
    v.update({
        "ok": True,
        "zen_used": used_zen,
        "model": VL_MODEL if used_zen else "heuristic",
        "runtime_s": round(dur, 1),
        "scene_cuts_sample": cuts_abs[:12],
    })
    for _, p in frames:
        try:
            os.remove(p)
        except OSError:
            pass
    shutil.rmtree(_DIR, ignore_errors=True)
    _DIR = tempfile.mkdtemp(prefix="adbreak_")
    return v
