"""A song's file swapped for another copy of the same song (a good copy of one that doesn't play through, a better
copy, the artist's original in place of a Soulseek one), with everything he did to it kept.

`replace()` runs while the old file is still there, just before it goes to the Trash:
  - the two files' sound is lined up (ffmpeg, the first 40 s, in the analyser's Python), so a copy that starts a few
    ms earlier or later is known, then put on rekordbox's clock (an MP3's start: mp3clock.py);
  - a note in dj-replaced.tsv (old, new, shift in ms, day): dj.follow() reads it, so every record and every deck
    library's row moves to the new file (playlists, cues, grid, analysis files) instead of getting a new song;
    usb_tidy doesn't, so the USB's old copy goes to the USB's Trash (usb-thrown.tsv) and the new file is copied;
  - his cues go to the new file as a Cue Editor save (cueedit.queue), moved by that shift, so every library and
    Engine DJ's own clock get them right; the beat grid the same (gridedit.put), when the start moved.
A copy whose sound can't be lined up (another master, a too-short file) keeps its cues and grid as they were, and
the log says so. Standard library only (dj.py and soulseek.py run on the Mac's own Python); numpy only in
`offset()`, which runs in the analyser's Python.
"""
import json, os, subprocess, sys, time

REPLACED = "dj-replaced.tsv"  # old rel, new rel, shift (ms, rekordbox's clock), day
DAMAGED = "damaged"  # better.tsv's third column: a good copy is looked for because this one doesn't play through
RATE = 11025  # what the sound is lined up at: a sample is 0.09 ms
SECS = 40
SEARCH = 3.0  # s: how far apart the two starts may be
NEAR = 1.0  # ms: closer than this is the same start
HERE = os.path.dirname(os.path.abspath(__file__))
PY = next((p for p in map(os.path.expanduser, ("~/.local/share/crate-dj/python/bin/python3",
                                               "~/.local/share/crate-dj/venv/bin/python")) if os.path.exists(p)), "")


def ffmpeg():
    import shutil
    return shutil.which("ffmpeg") or next((p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg",
                                                       os.path.expanduser("~/.local/share/crate-mp3/bin/ffmpeg"),
                                                       os.path.expanduser("~/.local/bin/ffmpeg")) if os.path.exists(p)), "")


def pcm(path, tool):
    import numpy as np
    r = subprocess.run([tool, "-v", "error", "-nostdin", "-i", path, "-t", str(SECS), "-ac", "1", "-ar", str(RATE),
                        "-f", "s16le", "-"], capture_output=True, timeout=120)
    return np.frombuffer(r.stdout, dtype="<i2").astype(np.float64)


def offset(old, new, tool=None):
    """Seconds the new file's sound comes later than the old one's, both read by ffmpeg (Engine DJ's clock), or None
    when they don't line up (another master, silence)."""
    import numpy as np
    tool = tool or ffmpeg()
    if not tool:
        return None
    a, b = pcm(old, tool), pcm(new, tool)
    if min(len(a), len(b)) < RATE * 5:
        return None
    a, b = a - a.mean(), b - b.mean()
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    c = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)  # c[k]: b[i + k] against a[i]
    lim = int(SEARCH * RATE)
    lags = np.concatenate([np.arange(0, lim + 1), np.arange(-lim, 0)])
    vals = np.concatenate([c[:lim + 1], c[n - lim:]])
    i = int(np.argmax(vals))
    k = int(lags[i])
    m = min(len(a), len(b)) - abs(k)
    if m < RATE * 5:
        return None
    sa = a[max(0, -k):max(0, -k) + m]
    sb = b[max(0, k):max(0, k) + m]
    r = float(np.dot(sa, sb) / (np.linalg.norm(sa) * np.linalg.norm(sb) + 1e-9))
    if r < 0.5:
        return None
    y0, y1, y2 = (vals[(i - 1) % len(vals)], vals[i], vals[(i + 1) % len(vals)])
    frac = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2) if (y0 - 2 * y1 + y2) else 0.0
    return (k + max(-0.5, min(0.5, frac))) / RATE


def measure(old, new):
    """offset(), from the Mac's own Python: in the analyser's (numpy), or here when numpy is here. None: not lined up."""
    try:
        import numpy  # noqa: F401
        return offset(old, new)
    except ImportError:
        pass
    if not PY:
        return None
    try:
        r = subprocess.run([PY, os.path.join(HERE, "swap.py"), "offset", old, new], capture_output=True, text=True,
                           timeout=300)
        got = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else None
        return float(got) if got is not None else None
    except (OSError, ValueError, subprocess.SubprocessError, IndexError):
        return None


def clock(dir, rel, path):
    """Seconds rekordbox's time runs ahead of ffmpeg's for this file: none for lossless files; an MP3's as
    mp3clock.py measured it, else what ffmpeg cuts from its start that rekordbox doesn't."""
    if os.path.splitext(path)[1].lower() != ".mp3":
        return 0.0
    import mp3clock
    m = mp3clock.load(dir).get(rel)
    if isinstance(m, dict) and "off" in m and not m.get("why"):
        return float(m["off"])
    try:
        head = mp3clock.header(path)
    except OSError:
        head = None
    return head["trim"] / head["rate"] if head else 0.0


def grade(path):
    """(lossless, bit depth, sample rate, kbps) of a file, by macOS's own afinfo; None when it can't be read."""
    import re
    try:
        out = subprocess.run(["afinfo", path], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    import audio
    t = re.search(r"^File type ID:\s*(\S+)", out, re.M)
    if not t or t.group(1) not in {**audio.LOSSLESS, **audio.LOSSY}:
        return None
    fmt = (re.search(r"^Data format:(.*)$", out, re.M) or [None, ""])[1]
    bits = re.search(r"^source bit depth:\s*[IF](\d+)", out, re.M)
    rate = re.search(r"(\d+) Hz", fmt)
    kbps = re.search(r"^bit rate:\s*(\d+)", out, re.M)
    return (t.group(1) in audio.LOSSLESS or " alac " in fmt, int(bits.group(1)) if bits else 0,
            int(rate.group(1)) if rate else 0, round(int(kbps.group(1)) / 1000) if kbps else 0)


def worse(new, old):
    """Why the copy that came in is of lower quality than the song it would replace ("" when it isn't, or when the
    old file can't be read to tell): lossy for lossless, fewer bits or a lower rate, a lower bit rate."""
    a, b = grade(new), grade(old)
    if not a or not b:
        return ""
    if b[0] and not a[0]:
        return "lossy, for a lossless file"
    if a[0] and b[0] and (a[1] and b[1] and a[1] < b[1] or a[2] and b[2] and a[2] < b[2]):
        return f"{a[1]}-bit {a[2] / 1000:g} kHz, for {b[1]}-bit {b[2] / 1000:g} kHz"
    if not a[0] and not b[0] and a[3] and b[3] and a[3] < b[3] - 8:
        return f"{a[3]} kbps, for {b[3]} kbps"
    return ""


def jload(dir, name):
    try:
        with open(os.path.join(dir, name)) as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def rows(dir):
    try:
        with open(os.path.join(dir, REPLACED)) as f:
            return [(l.rstrip("\n").split("\t") + ["", "", ""])[:4] for l in f if l.strip()]
    except OSError:
        return []


def cues_of(dir, rel):
    """The song's cues as every library has them now ({key: cue}, rekordbox's clock), his waiting edit in."""
    import cueedit
    t = (jload(dir, "cues-state.json").get("tracks") or {}).get(rel) or {}
    return cueedit.view(dir, rel, t.get("truth") or t.get("alone") or {})


def grid_of(dir, rel):
    """(bpm, a downbeat in ms on rekordbox's clock, base when he set it) of the song's grid, or None. (Every one
    moves with the sound: the decks' rows and The Crate's own count go along to the new file.)"""
    import gridedit
    e = gridedit.load(dir).get(rel)
    if isinstance(e, dict) and e.get("bpm"):
        return e["bpm"], e["ms"], e.get("base")
    g = (jload(dir, "dj-tempo.json").get(rel) or {}).get("grid")
    if not g or not g.get("bpm"):
        return None
    import cueedit
    p = cueedit.grid(g, 0)
    if not p:
        return None
    bpm, ms = gridedit.from_page(p["bpm"], p["t0"], p["b0"])
    return bpm, ms, None


def replace(dir, src, old, new, measure=measure):
    """old (still there) is about to go to the Trash for new: the note that carries every record and deck row over,
    and his cues and grid moved by the difference in start. Returns a few words for the log."""
    old_rel, new_rel = os.path.relpath(old, src), os.path.relpath(new, src)
    if old_rel == new_rel:
        return ""
    s = measure(old, new)
    shift = None if s is None else round((s + clock(dir, new_rel, new) - clock(dir, old_rel, old)) * 1000.0, 1)
    if not any(r[0] == old_rel and r[1] == new_rel for r in rows(dir)):  # (a swap tried again: noted once)
        with open(os.path.join(dir, REPLACED), "a") as f:
            f.write(f"{old_rel}\t{new_rel}\t{'' if shift is None else shift}\t{time.strftime('%Y-%m-%d')}\n")
    move = shift or 0.0
    said = []
    cues = cues_of(dir, old_rel)
    if cues:
        import cueedit  # (always: Engine DJ reads the new file on its own clock, even when rekordbox's is the same)
        want = {k: dict(v, ms=max(0, int(round(v["ms"] + move)))) for k, v in cues.items() if isinstance(v, dict)}
        cueedit.queue(dir, new_rel, cues, want)
        said.append(f"{len(want)} cue{'s' if len(want) != 1 else ''}")
    g = grid_of(dir, old_rel)
    if g and (abs(move) > NEAR or abs(clock(dir, new_rel, new) - clock(dir, old_rel, old)) * 1000 > NEAR):
        import gridedit
        bpm, ms, base = g
        # his own grid moves to the new file, Reset going back to what it came with. The old file's stays until
        # the swap is done (done()): a swap tried again (the Trash said no) finds its grid already there and
        # leaves it, never writing the analysed grid over his
        if new_rel not in gridedit.load(dir):
            b = (base[0], base[1] + move) if base else (bpm, ms + move)
            gridedit.put(dir, new_rel, bpm, ms + move, was=b, why="replaced by another copy")
        said.append("the beat grid")
    how = "kept as they were (the two copies' sound couldn't be lined up)" if shift is None else \
        "kept (both copies start together)" if abs(shift) <= NEAR else f"moved {shift:+.0f} ms with the sound"
    return (" and ".join(said) + f" {how}") if said else ""


def done(dir, src, old, new):
    """The old file is in the Trash: the swap is finished, and its grid edit (now the new file's, replace()) goes.
    One that wasn't moved (the copies start together) stays for dj.follow to carry over."""
    import gridedit
    old_rel, new_rel = os.path.relpath(old, src), os.path.relpath(new, src)
    with gridedit._lock(dir):
        edits = gridedit.load(dir)
        if old_rel in edits and new_rel in edits and old_rel != new_rel:
            edits.pop(old_rel)
            gridedit.save(dir, edits)


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "offset":
    print(json.dumps(offset(sys.argv[2], sys.argv[3])))
