"""Where an MP3's time 0 is, in Engine DJ and in rekordbox, so a cue set on one lands on the same sound on the other.

Engine DJ plays an MP3 as ffmpeg does (its decoder is ffmpeg's libavcodec; benched on 129 of the songs: the same
sample count to within one sample): the encoder's silent start, as the file's LAME tag gives it, is cut off.
rekordbox mostly doesn't cut it, and on a few songs it cuts it anyway, so its start can't be read from the file's
header alone. So each song is measured: ffmpeg's reading of its first minute is lined up against rekordbox's own
detail waveform of it (PWV3, 150 slices a second, in the song's .EXT analysis file on this Mac), one sample at a
time. The answer is only taken when it lands within 1 ms of a start an MP3 decoder can really have (none cut, the
tag's delay cut, or either plus whole MP3 frames: 1152 samples, 576 below 32 kHz); it is then that exact value.
A song that can't be measured (no rekordbox analysis, no ffmpeg, an unclear match) keeps its cues apart from
Engine, and the page names it.

    mp3clock.py FILE.mp3 ANLZ.EXT     prints what it measured

Results in mp3-clock.json, per song: {"size", "mtime", "ext" (the analysis file's mtime), "d" (samples: rekordbox's
time = Engine's + d / rate), "rate", "off" (seconds), "res" (how far the measurement was from d, samples), "r"
(how well the two lined up, 0-1)}, plus "why" when it couldn't be used."""
import json, os, shutil, struct, subprocess, sys, time

TOL = 44           # samples (1 ms at 44.1 kHz): how far the measurement may be from a real start
MIN_R = 0.6        # how well the two waveforms must line up
SECONDS = 60       # how much of the song is lined up
LO, HI = -1500, 6000
FILE = "mp3-clock.json"
KINDS = (".mp3",)  # M4A/AAC: Engine's clock for them isn't benched yet, so they stay apart (named on the page)


class Missing(Exception):
    """A tool this Mac lacks for now (ffmpeg, numpy): the song is measured once it's there, nothing kept."""


def ffmpeg():
    try:
        import mp3tools
        found = mp3tools.find("ffmpeg")
    except Exception:
        found = ""
    return found or shutil.which("ffmpeg") or next((p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg")
                                                    if os.path.exists(p)), "")


BR = {1: [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],
      2: [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160]}
SR = {3: [44100, 48000, 32000], 2: [22050, 24000, 16000], 0: [11025, 12000, 8000]}


def header(path):
    """The first MP3 frame: {"rate", "spf" (samples a frame), "trim" (samples ffmpeg cuts from the start)}."""
    with open(path, "rb") as f:
        d = f.read(1 << 20)
        i = 0
        if d[:3] == b"ID3":
            i = 10 + ((d[6] & 127) << 21 | (d[7] & 127) << 14 | (d[8] & 127) << 7 | (d[9] & 127)) + (10 if d[5] & 16 else 0)
            if i + 4096 > len(d):  # (a big cover in the tag)
                f.seek(i)
                d, i = f.read(1 << 16), 0
    while i + 4 <= len(d):
        h = d[i:i + 4]
        if h[0] != 0xFF or (h[1] & 0xE0) != 0xE0:
            i += 1
            continue
        ver, lay, bri, sri, pad = (h[1] >> 3) & 3, (h[1] >> 1) & 3, h[2] >> 4, (h[2] >> 2) & 3, (h[2] >> 1) & 1
        if ver == 1 or lay != 1 or bri in (0, 15) or sri == 3:
            i += 1
            continue
        rate, spf = SR[ver][sri], 1152 if ver == 3 else 576
        size = (144 if ver == 3 else 72) * BR[1 if ver == 3 else 2][bri] * 1000 // rate + pad
        j = i + size
        if not (j + 2 <= len(d) and d[j] == 0xFF and d[j + 1] & 0xE0 == 0xE0):
            i += 1
            continue  # (a false sync)
        mono = (h[3] >> 6) == 3
        x = i + 4 + ((17 if mono else 32) if ver == 3 else (9 if mono else 17))
        trim = 0
        if d[x:x + 4] in (b"Xing", b"Info"):
            fl, y = struct.unpack(">I", d[x + 4:x + 8])[0], x + 8
            y += 4 * bool(fl & 1) + 4 * bool(fl & 2) + 100 * bool(fl & 4) + 4 * bool(fl & 8)
            if d[y:y + 4] in (b"LAME", b"Lavf", b"Lavc"):  # (as ffmpeg's mp3 reader: only these, case and all)
                dp = d[y + 21:y + 24]
                trim = ((dp[0] << 4) | (dp[1] >> 4)) + 529
        return {"rate": rate, "spf": spf, "trim": trim}
    return None


def starts(head):
    """Every start an MP3 decoder can have, against ffmpeg's: none cut or the tag's delay cut, plus whole frames."""
    out = {k * head["spf"] for k in range(5)}
    if head["trim"]:
        out |= {head["trim"] + k * head["spf"] for k in range(5)}
    return sorted(out)


def pwv3(ext):
    """rekordbox's detail waveform heights (0-31), 150 a second."""
    import numpy as np
    with open(ext, "rb") as f:
        d = f.read()
    i = struct.unpack(">I", d[4:8])[0]
    while i + 12 <= len(d):
        tag = d[i:i + 4]
        hl, tl = struct.unpack(">II", d[i + 4:i + 12])
        if tag == b"PWV3":
            n = struct.unpack(">I", d[i + 16:i + 20])[0]
            return (np.frombuffer(d[i + hl:i + hl + n], np.uint8) & 31).astype(np.float64)
        if tl <= 0:
            break
        i += tl
    return None


def measure(path, ext, head=None):
    """(d, res, r): rekordbox's time = Engine's + d samples; res: how far the measurement was from d."""
    import numpy as np
    head = head or header(path)
    if not head:
        raise ValueError("no MP3 sound found in the file")
    h = pwv3(ext) if ext and os.path.isfile(ext) else None
    if h is None or not len(h):
        raise ValueError("rekordbox's analysis of it is missing")
    ff = ffmpeg()
    if not ff:
        raise Missing("ffmpeg isn't on this Mac")
    rate = head["rate"]
    p = subprocess.run([ff, "-v", "error", "-nostdin", "-i", path, "-t", str(SECONDS + 1), "-vn", "-ac", "1",
                        "-ar", str(rate), "-f", "f32le", "-"], capture_output=True, timeout=120)
    a = np.abs(np.frombuffer(p.stdout, np.float32).astype(np.float64))
    if len(a) < rate * 5:
        raise ValueError("ffmpeg couldn't read it")
    w = rate / 150
    n = min(len(h), int((len(a) + LO) / w) - 1, SECONDS * 150)
    h = h[:n] - h[:n].mean()
    c2 = np.concatenate([[0.0], np.cumsum(a * a)])
    base = np.round(np.arange(n) * w).astype(np.int64)
    span = int(round(w))

    def corr(d):
        st = base - d
        ok = (st >= 0) & (st + span <= len(a))
        e = np.zeros(n)
        e[ok] = np.sqrt((c2[st[ok] + span] - c2[st[ok]]) / span)
        e -= e.mean()
        return float(h @ e / (np.linalg.norm(h) * np.linalg.norm(e) + 1e-12))
    rough = {d: corr(d) for d in range(LO, HI + 1, 16)}
    k = max(rough, key=rough.get)
    fine = {d: corr(d) for d in range(k - 24, k + 25)}
    got = max(fine, key=fine.get)
    d = min(starts(head), key=lambda s: abs(s - got))
    return d, got - d, fine[got]


def load(dir):
    try:
        with open(os.path.join(dir, FILE)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(dir, data):
    tmp = os.path.join(dir, FILE + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(dir, FILE))


NOT_YET = "not analysed in rekordbox on this Mac yet"


def audio(path):
    """The sound's own fingerprint: the first 256 KB after the ID3 tag (where the start is decided), so a tag edit
    (names, genre, cover, smart cues in Serato's tag) never sends a song back to be timed."""
    import hashlib
    with open(path, "rb") as f:
        d = f.read(10)
        i = 0
        if d[:3] == b"ID3" and len(d) == 10:
            i = 10 + ((d[6] & 127) << 21 | (d[7] & 127) << 14 | (d[8] & 127) << 7 | (d[9] & 127)) + (10 if d[5] & 16 else 0)
        f.seek(i)
        return hashlib.sha256(f.read(1 << 18)).hexdigest()[:24]


def stamp(path, ext):
    st = os.stat(path)
    return {"size": st.st_size, "mtime": int(st.st_mtime),
            "ext": int(os.stat(ext).st_mtime) if ext and os.path.isfile(ext) else 0}


def clocks(dir, src, songs, budget=120.0):
    """({rel: seconds to add to Engine's time to get rekordbox's}, {rel: why it couldn't be}) for songs: {rel:
    rekordbox's .EXT for it on this Mac, or ""}. Kept in mp3-clock.json, by the sound itself (audio()): measured again
    when rekordbox analyses it again, while the last one still counts until then (also when rekordbox's library
    can't be read this run, or the time runs out); a song never measured and not reached within budget is in
    neither result, measured next run."""
    data, out, why, end, changed = load(dir), {}, {}, time.time() + budget, False
    for rel in sorted(songs):
        path = os.path.join(src, rel)
        if os.path.splitext(rel)[1].lower() not in KINDS:
            why[rel] = "Engine DJ's start for this kind of file isn't checked yet"
            continue
        ext = songs[rel]
        try:
            now = stamp(path, ext)
            old = data.get(rel)
            same = bool(old) and old.get("size") == now["size"] and old.get("mtime") == now["mtime"]
            if old and (not same or "audio" not in old):
                now["audio"] = audio(path)
                same = old.get("audio", now["audio"] if same else None) == now["audio"]
                if same and any(old.get(k) != now[k] for k in ("size", "mtime", "audio")):
                    old = data[rel] = dict(old, size=now["size"], mtime=now["mtime"], audio=now["audio"])
                    changed = True
        except OSError:
            continue
        kept = old if same and "off" in old and not old.get("why") else None  # (still this sound's start)
        if not same or (ext and (old.get("ext") != now["ext"] or old.get("why") == NOT_YET)):
            if not ext:
                if not kept:
                    old = dict(now, why=NOT_YET)
                    data[rel], changed = old, True
            elif time.time() > end:
                if not kept:
                    continue
            else:
                try:
                    now.setdefault("audio", audio(path))
                    head = header(path)
                    d, res, r = measure(path, ext, head)
                    old = dict(now, d=d, rate=head["rate"], off=d / head["rate"], res=res, r=round(r, 4))
                    if abs(res) > TOL or r < MIN_R:
                        old["why"] = "its start couldn't be matched exactly with rekordbox's"
                except (Missing, ImportError, OSError, subprocess.SubprocessError):  # (not this run: kept as it was)
                    if not kept:
                        continue
                    old = kept
                except Exception as e:  # (an odd file: it stays apart, said by name)
                    old = dict(now, why=str(e) or type(e).__name__)
                if old is not kept:
                    data[rel], changed = old, True
        if old.get("why"):
            why[rel] = old["why"]
        else:
            out[rel] = old["off"]
    if changed:
        save(dir, data)
    return out, why


if __name__ == "__main__":
    hd = header(sys.argv[1])
    d, res, r = measure(sys.argv[1], sys.argv[2], hd)
    print(json.dumps({"head": hd, "d": d, "ms": round(d * 1000 / hd["rate"], 3), "res": res, "r": round(r, 4)}))
