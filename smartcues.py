"""Smart cues: finds where a song's Intro, Build-up, Drop, Breakdown and Outro start, on its bars, so cues.py can
put them in the hot cue slots that are still empty.

Where rekordbox on this Mac has analysed the song with its phrase analysis, its phrases (the PSSI part of the song's
.EXT analysis file) give the start of each part exactly; rekordbox's "Up" is a Build-up, "Down" a Breakdown,
"Chorus" a Drop. Its other phrase moods (Verse, Bridge...) and every other song are worked out here from the sound:
the song's bars (beats.py's grid), each bar's loudness, bass and highs, and where they change on the 8-bar phrases
EDM is built on. A drop is where the kick and bass come in loud; a build-up rises with the low end out, right before
a drop; a breakdown is low with no kick. Numpy alone, about a second a song.

    smartcues.py FILE        prints the parts it finds

points(path, pssi=None) -> {"points": [{"s": seconds on rekordbox's clock, "label"}], "bar": seconds, "lead": ...}
find(dir, src, rels, pssi) works out the songs not done yet (a few minutes a run at most), kept in smart-cues.json."""
import json, os, sys, time

import numpy as np

import beats

VERSION = 5   # raise it to work the songs not cued yet out again after a change here (cued ones: only redo(),
# and once smartedit.upgrade(): songs cued before smartedit.FIX)
NAMES = ("Intro", "Build-up", "Drop", "Breakdown", "Outro")
# rekordbox's phrase kinds in its "high" mood (the one it picks for EDM): 1 Intro, 2 Up, 3 Down, 5 Chorus, 6 Outro.
HIGH = {1: "Intro", 2: "Build-up", 3: "Breakdown", 5: "Drop", 6: "Outro"}
# its "mid" and "low" moods: Intro and Outro are sure, the rest (Verse, Bridge, Chorus) is judged by the sound
MIDLOW = {1: "Intro", 10: "Outro"}
# how big a change starts a new part (dB of bass, loudness, highs), and how near the loudest a drop is (dB)
# (tuned on 31 bass songs against rekordbox's phrases, checked on 31 others). names: which of rekordbox's phrase
# names are kept ("all", "ends": Intro and Outro, the rest judged by the sound, as Michael's own cues bear out: it
# calls a pulsing build-up a Chorus; "none"); cuts: where parts may start ("rb": rekordbox's phrases, "both": the
# sound's too); intro "entry": the Intro where the beat comes in after a beatless start; outro: bars before the end of
# the full sound (0: where the last 8 bars fade); snap: bars within which a phrase goes onto the 4-bar grid;
# number: "Drop 1", "Drop 2" (else "Drop", "Drop 2"). grid: "phrase" puts every cue on the 8-bar lines counted
# from 1.1 (phrased(), as Michael cues: 1.1 Bars, Build-up 8 bars before its Drop, a late hit kept as "Drop 1 Hit",
# the eight that matter most when there are more), "free" where each part starts (the setter before Dec 15); full:
# dB under the song's full bass an 8-bar block still counts as a drop; nine: an Intro cue on 9.1 when the intro runs on
# past it (Michael, Dec 15: "the intro would start at 9.1, so we can mark it at 9.1"; Learn's style keeps it, never
# turns it off). cuelearn.py learns them from songs you cued.
STEP = {"bass": 4.0, "loud": 4.0, "high": 4.0, "on8": 0.7, "on4": 1.3, "drop_bass": 3.0, "drop_loud": 2.5,
        "on16": 0.7, "gap": 4, "kick_drop": 99.0, "names": "ends", "cuts": "rb", "intro": "first", "outro": 0,
        "snap": 0.0, "number": False, "grid": "phrase", "full": 3.0, "nine": True}
# which cues get the 8 hot cue pads when a song has more (the rest are left off): Michael's order; a cue with no
# number counts as the first ("Drop" as "Drop 1"). 1.1 Bars is always there (his ask, Dec 14), whatever the Learn
# style "start" says: that style is for the free grid
FIRST = ("Start", "Drop 1", "Build-up 1", "Drop 2", "Build-up 2", "Intro", "Outro", "Breakdown 1", "Drop 1 Hit", "Drop 2 Hit",
         "Drop 3", "Build-up 3", "Breakdown 2", "Drop 3 Hit", "Breakdown 3")
PADS = 8
from smartedit import COLORS, FIX, edited, upgrade  # noqa: E402,F401 (each kind's colour; cued before the fix)


def bars(grid):
    """Each bar's first beat, in seconds on ffmpeg's clock, and the beat length."""
    P = 60 / grid["bpm"]
    late = beats.LATE + grid.get("lead", 0)
    return [t - late for t, k in beats.times(grid) if k == 1], P


def profile(W, starts, secs):
    """[bars, 4]: each bar's loudness, bass, highs (dB) and kick (how hard the bass pulses on the beat)."""
    out = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else min(secs, s + (starts[1] - starts[0] if len(starts) > 1 else 2))
        a, b = int(max(s, 0) * beats.PER), int(max(e, 0) * beats.PER)
        seg = W[a:b] if b > a else W[a:a + 1]
        if not len(seg):
            out.append([-90, -90, -90, 0])
            continue
        rms, bass, high = (float(np.sqrt(np.mean(seg[:, j] ** 2))) for j in (1, 2, 4))
        lo = seg[:, 2]
        kick = float(np.percentile(lo, 90) / (np.percentile(lo, 30) + 1e-6)) if len(lo) > 4 else 1
        out.append([20 * np.log10(rms + 1e-6), 20 * np.log10(bass + 1e-6), 20 * np.log10(high + 1e-6),
                    min(kick, 10.0)])
    return np.array(out, float)


def boundaries(F, step=None):
    """The bars where a new part starts, and the bar the phrases count from: on the 8-bar phrase grid that changes
    most, every step where the bass, the loudness or the highs move a lot (4 bars each side, by their median, so one
    fill bar doesn't count); on a 4-bar step only when the change is big; on the 16-bar grid a little more readily."""
    st = {**STEP, **(step or {})}
    n = len(F)
    if n < 12:
        return [0], 0
    D = np.maximum(F[:, :3], F[:, :3].max(0) - 40)  # silence counts as 40 dB down, no lower
    nov = np.zeros(n)
    for b in range(1, n - 1):
        w = min(4, b, n - b)
        d = np.abs(np.median(D[b:b + w], 0) - np.median(D[b - w:b], 0))
        nov[b] = max(d[1] / st["bass"], d[0] / st["loud"], d[2] / st["high"])
    best = max(range(8), key=lambda o: nov[o::8].mean() if len(nov[o::8]) else 0)
    b16 = max((best, best + 8), key=lambda o: nov[o::16].mean() if len(nov[o::16]) else 0)
    out = [0]
    for b in range(1, n):
        need = (min(st["on16"], st["on8"]) if (b - b16) % 16 == 0 else st["on8"] if (b - best) % 8 == 0
                else st["on4"] if (b - best) % 4 == 0 else 99)
        if nov[b] >= need:
            if b - out[-1] >= st["gap"]:
                out.append(b)
            elif out[-1] and nov[b] > nov[out[-1]]:
                out[-1] = b
    return out, best


def anchor(parts):
    """The bar 1.1 counts from: where rekordbox's first phrase starts when it starts half a bar before the first
    downbeat (rekordbox put its grid half a bar off the music and you count from the music: your cues sit there,
    though its later phrases follow its own grid), else bar 1."""
    if parts and -0.7 < parts[0][0] < -0.3:
        return float(parts[0][0])
    return 0.0


def _change(F, x):
    """How much the bass and the loudness change at bar x (4 bars each side, by their median)."""
    n, i = len(F), int(np.ceil(x - 1e-6))
    if i < 2 or i + 2 > n:
        return 0.0
    w = min(4, i, n - i)
    a, b = F[i - w:i], F[i:i + w]
    return abs(float(np.median(b[:, 1]) - np.median(a[:, 1]))) + abs(float(np.median(b[:, 0]) - np.median(a[:, 0])))


def phase(F, parts, a0=0.0):
    """Bars after 1.1 that the 8-bar lines start at (0-7): 1.1's own (1, 9, 17, 25...), as Michael counts, unless the
    drops land off them: where rekordbox calls parts drops (each one after a part that isn't), the line most of them
    start on, 1.1's on a tie (a 4-bar pickup with its drops on 21, 61 puts the lines on 5, 13, 21). Its other phrases
    never move the lines: on "23 (Whethan Remix)" they start on 4, 12, 20 with the drops on 25 and 65, and the lines
    from 4 put Build-up 1 on 20.1 (Dec 15: "build up would probably be at 17.1"). No drops named: the lines where the
    sound changes most (bar 1's unless another is clearly more)."""
    on, prev = [], None
    for x, name in parts:
        d = x - a0
        if name in ("Drop", "Chorus") and prev not in ("Drop", "Chorus") and d >= 2 and abs(d - round(d)) <= 0.15:
            on.append(int(round(d)) % 8)
        prev = name
    if on:
        most = max(on.count(r) for r in set(on))
        return 0 if on.count(0) == most else min(r for r in set(on) if on.count(r) == most)
    sc = [sum(_change(F, a0 + r + 8 * k) for k in range(len(F) // 8 + 1)) for r in range(8)]
    r = int(np.argmax(sc))
    return r if sc[r] > 1.25 * sc[0] else 0


def blocks(F, a0, r, full=3.0):
    """The song in 8-bar blocks from the line a0 + r: [{"L": bar it starts (0 = 1.1), "full": the bass is in (within
    full dB of the song's own), "hit": the bar a late drop really hits (the first bars of the block hold back), "dead":
    the fade at the end, or the last few bars (under 8) once the full sound is over}]. After a late hit the lines go on from it when the sound changes there more."""
    n, bass, loud = len(F), F[:, 1], F[:, 0]
    if not np.isfinite(loud.max()) or loud.max() < -60:  # (silent: nothing to call a drop)
        return [{"L": a0 + r + 8 * k, "full": False, "hit": None, "dead": False} for k in range(max(0, int((n - 2 - a0 - r) // 8) + 1))]
    alive = bass[loud > loud.max() - 30]
    top = float(np.percentile(alive, 85)) if len(alive) else float(bass.max())
    out, L = [], a0 + r
    while L < n - 2:
        i = int(np.ceil(L - 1e-6))
        hit = None
        if bass[i] < top - 10:
            for k in (1, 2, 3):
                if i + k < n and bass[i + k] >= top - full and all(bass[i + j] < top - 10 for j in range(k)):
                    hit = k
                    break
        j = i + (hit or 0)
        lv = float(np.median(bass[j:min(j + 8, n)]))
        tail = n - L < 8 and lv < top - full  # (the last few bars after the full sound: no room to mix out there)
        out.append({"L": L, "full": lv >= top - full, "hit": L + hit if hit else None, "dead": lv < top - 35 or tail})
        nxt = L + 8
        if hit and sum(_change(F, L + hit + 8 * k) for k in (1, 2, 3)) > 1.25 * sum(_change(F, L + 8 * k) for k in (1, 2, 3)):
            nxt = L + hit + 8
        L = nxt
    return out


def _named(bl, a0):
    """How many drops the blocks name: a full one after one that isn't, or a first one 8 bars or more after 1.1."""
    return sum(1 for i, b in enumerate(bl) if b["full"] and (not bl[i - 1]["full"] if i else b["L"] - a0 >= 8))


def flat(bl, a0):
    """The bass tells no parts apart: no drop, or one whose full sound runs on for three quarters of a song of 6
    blocks or more (to its outro)."""
    k = _named(bl, a0)
    if k == 0:
        return True
    first = next(i for i, b in enumerate(bl) if b["full"] and (i or b["L"] - a0 >= 8))
    run = next((j for j in range(first, len(bl)) if not bl[j]["full"]), len(bl)) - first
    return k == 1 and len(bl) >= 6 and run >= 0.75 * len(bl)


def relit(F, bl, parts, a0, full=3.0):
    """The drops from another sign when the bass tells no parts apart (flat: it reads the same all through, a song
    mastered loud from its first bar, as ALLEYCVT's "Take It Off"): rekordbox's Drop and Chorus phrases when it has them (a block
    is full when most of its bars lie in one), else the highs and the loudness together (a block within twice full
    dB of the song's own, when the song has 6 dB between its parts at all). Returns the blocks, "full" set again and
    no late hits, or bl as it was when neither tells the parts apart either."""
    n = len(F)
    if not bl:
        return bl
    drops = [(x, parts[i + 1][0] if i + 1 < len(parts) else n) for i, (x, nm) in enumerate(parts) if nm in ("Drop", "Chorus")]
    if drops:
        cover = lambda L: sum(max(0.0, min(L + 8, e) - max(L, x)) for x, e in drops)  # noqa: E731
        out = [{**b, "full": cover(b["L"]) > 4, "hit": None} for b in bl]
        if _named(out, a0) and not flat(out, a0):
            return out
    D = np.maximum(F[:, :3], F[:, :3].max(0) - 40)
    e = D[:, 0] + D[:, 2]
    lv = [float(np.median(e[int(np.ceil(b["L"] - 1e-6)):min(int(np.ceil(b["L"] - 1e-6)) + 8, n)])) for b in bl]
    top, low = float(np.percentile(lv, 85)), float(np.percentile(lv, 15))
    if top - low < 6:
        return bl
    out = [{**b, "full": v >= top - 2 * full, "hit": None} for b, v in zip(bl, lv)]
    return out if _named(out, a0) and not flat(out, a0) else bl


def phrased(song, step=None):
    """The cues on the 8-bar lines counted from 1.1, as Michael cues his songs: 1.1 Bars; each Drop where the bass
    comes in on a line, a late hit kept exactly as "Drop 1 Hit"; the Build-up the 8 bars before it (none before the
    first drop when the intro is only 8 bars); between drops a Breakdown, and its Build-up when it's 16 bars or more;
    the Outro where the full sound ends for the mix out. Numbered (Drop 1, Build-up 1) when you number yours; the
    eight that matter most (FIRST) when there are more, in time order. [{"s", "label"}]."""
    st = {**STEP, **(step or {})}
    F, at, parts = song["F"], [float(a) for a in song["at"]], song.get("parts") or []
    n = len(F)
    if n < 2 or len(at) < 2:
        return []
    a0 = anchor(parts)
    bl = [b for b in blocks(F, a0, phase(F, parts, a0), st["full"])]
    while bl and bl[-1]["dead"]:
        bl.pop()
    if flat(bl, a0):  # (the bass tells no parts apart: rekordbox's phrases or the highs may)
        bl = relit(F, bl, parts, a0, st["full"])
    runs = []
    for b in bl:
        if runs and runs[-1][0] == b["full"]:
            runs[-1][1].append(b)
        else:
            runs.append((b["full"], [b]))
    count = {}

    def nm(kind):
        count[kind] = count.get(kind, 0) + 1
        return f"{kind} {count[kind]}" if st["number"] else kind if count[kind] == 1 else f"{kind} {count[kind]}"

    pts = [(a0, "Start")]
    drops = 0
    for k, (full, run) in enumerate(runs):
        last = k == len(runs) - 1
        if full:
            if run[0]["L"] - a0 < 8 and k == 0:  # (the beat from the start: an intro, not a drop)
                if last and len(run) >= 2:  # (full all the way: the last 8 bars for the mix out)
                    pts.append((run[-1]["L"], "Outro"))
                continue
            d = nm("Drop")
            pts.append((run[0]["L"], d))
            if run[0]["hit"] is not None:
                pts.append((run[0]["hit"], d.split(" ")[0] + f" {count['Drop']} Hit"))
            drops += 1
            if last and len(run) >= 2:
                pts.append((run[-1]["L"], "Outro"))
        elif last:
            if drops:
                pts.append((run[0]["L"], "Outro"))
        elif not drops:
            if len(run) >= 2 or run[0]["L"] - a0 >= 8:
                pts.append((run[-1]["L"], "Build-up"))
            if st["nine"] and k == 0 and len(run) >= 3:  # (the intro's next phrase, 9.1, when the Build-up is later)
                pts.append((run[1]["L"], "Intro"))
        elif len(run) >= 2:
            pts.append((run[0]["L"], nm("Breakdown")))
            pts.append((run[-1]["L"], "Build-up"))
        else:
            pts.append((run[0]["L"], nm("Breakdown")))
    pts.sort(key=lambda p: p[0])
    out, ups = [], 0
    for x, label in pts:  # (each Build-up takes the number of the Drop after it)
        if label == "Build-up":
            nxt = next((l for y, l in pts if y > x and l.startswith("Drop") and not l.endswith("Hit")), None)
            ups += 1
            label = ("Build-up " + nxt.split(" ")[1]) if nxt and " " in nxt else ("Build-up" if not st["number"] and ups == 1 else f"Build-up {ups}")
        out.append((x, label))
    if len(out) > PADS:  # (the pads are 8: the ones that matter most, in time order)
        out = [out[i] for i in sorted(sorted(range(len(out)), key=lambda i: (rank(out[i][1]), i))[:PADS])]

    def t(x):
        i = max(0, min(int(np.floor(x)), len(at) - 2))
        return at[i] + (x - i) * (at[i + 1] - at[i])
    return [{"s": round(max(t(x), 0.0), 3), "label": label} for x, label in out]


def rank(lab):
    """Where a cue comes in FIRST (a first one counts with or without its number; Start, Intro and Outro have none)."""
    one = lab if lab in ("Start", "Intro", "Outro") or any(c.isdigit() for c in lab) else lab + " 1"
    return FIRST.index(one) if one in FIRST else len(FIRST)


def label(F, cuts, sure=None, step=None):
    """A part's name for each stretch between cuts (sure: names already known, None where not)."""
    st = {**STEP, **(step or {})}
    n = len(F)
    spans = [(a, b) for a, b in zip(cuts, cuts[1:] + [n])]
    # each stretch by its median bar (a fill or a gap bar at a phrase's end doesn't count)
    mid = np.array([np.median(F[a:b], 0) for a, b in spans])
    loud, bass, kick = mid[:, 0], mid[:, 1], mid[:, 3]
    top_bass, top_loud = np.percentile(bass, 90), np.percentile(loud, 90)
    is_sure = [bool(sure and sure[i]) for i in range(len(spans))]
    names = []
    for i, (a, b) in enumerate(spans):
        if is_sure[i]:
            names.append(sure[i])
            continue
        full = (bass[i] >= top_bass - st["drop_bass"] and loud[i] >= top_loud - st["drop_loud"]
                and kick[i] <= st["kick_drop"])
        names.append("Drop" if full else "Breakdown")
    # a build-up: the part (16 bars or fewer, rising, or with the low end pulsing) right before a drop that isn't one
    for i in range(len(spans) - 1):
        if names[i] != "Drop" and names[i + 1] == "Drop" and not is_sure[i]:
            a, b = spans[i]
            rise = F[b - 1, 0] - F[a, 0] if b - a > 1 else 0
            if b - a <= 16 or rise > 2 or kick[i] < kick[i + 1] * 0.8 or kick[i] > st["kick_drop"]:
                names[i] = "Build-up"
    # the start, before anything loud, is the Intro; the end, after the last drop, the Outro
    first = next((i for i, x in enumerate(names) if x in ("Drop", "Build-up")), len(names))
    for i in range(first):
        if not is_sure[i]:
            names[i] = "Intro"
    if names and not is_sure[0]:
        names[0] = "Intro"
    if st["intro"] == "entry" and first >= 2 and not any(is_sure[:first]):
        names[0] = "Start"  # bar 1 has its own cue: the Intro is where the beat comes in
    last = max((i for i, x in enumerate(names) if x == "Drop"), default=-1)
    if 0 <= last < len(names) - 1:
        for i in range(last + 1, len(names)):
            if not is_sure[i] and names[i] != "Build-up":
                names[i] = "Outro"
    elif last == len(names) - 1 and len(spans) > 3 and spans[-1][1] - spans[-1][0] >= 16:
        a, b = spans[-1]
        if st["outro"]:  # the song ends on its drop: the Outro is its last phrase of full sound
            full = [j for j in range(a, b) if F[j, 0] >= loud[last] - 3]
            cut = (full[-1] + 1 if full else b) - st["outro"]
            cut = a + int(round((cut - a) / 8)) * 8
        else:
            cut = b - 8 if F[b - 8:b, 0].mean() < loud[last] - 2 else None  # a long last drop that fades
        if cut is not None and a + 8 <= cut < b:
            spans.append((cut, b))
            names.append("Outro")
            cuts = cuts + [cut]
    return names, cuts


def rb_grid(dat):
    """rekordbox's beat grid from its .DAT: [(seconds on its clock, beat in bar 1-4)]."""
    import logging
    logging.disable(logging.WARNING)
    from pyrekordbox.anlz import AnlzFile
    tag = AnlzFile.parse_file(dat).get_tag("PQTZ")
    beats_, _, times = tag.get()
    return [(float(t), int(b)) for b, t in zip(beats_, times)]


def pssi_parts(ext, grid):
    """rekordbox's phrases: ([(seconds on rekordbox's clock, name or None)], mood) from its .EXT and its grid."""
    import logging
    logging.disable(logging.WARNING)
    from pyrekordbox.anlz import AnlzFile
    f = AnlzFile.parse_file(ext)
    if "PSSI" not in f.tag_types:
        return [], 0
    tag = f.get_tag("PSSI").content
    out = []
    for e in tag.entries:
        if 1 <= e.beat <= len(grid):
            out.append((grid[e.beat - 1][0], (HIGH if tag.mood == 1 else MIDLOW).get(e.kind)))
    return sorted(out), int(tag.mood)


def merge(names, starts, number=False):
    """One point where each part starts (the same part twice in a row is one); numbered: Drop, Drop 2... (number:
    Drop 1, Drop 2 where the song has more than one)."""
    out, seen, prev = [], {}, None
    for name, s in zip(names, starts):
        if name == prev:
            continue
        prev = name
        if name not in NAMES:  # (the song's start: the 1.1 Bars cue marks it)
            continue
        seen[name] = seen.get(name, 0) + 1
        if name in ("Intro", "Outro") and seen[name] > 1:
            continue
        out.append({"s": round(float(s), 3), "label": name if seen[name] == 1 else f"{name} {seen[name]}"})
    if number:
        many = {p["label"].split(" ")[0] for p in out if " " in p["label"]}
        for p in out:
            if p["label"] in many:
                p["label"] += " 1"
    return out


def analyse(path, pssi=None, grid=None):
    """What placing the parts needs from a song, worked out once (place() is quick, so settings can be tried on it):
    each bar's sound ("F", from bars(): rekordbox's own downbeats where it has the song's grid, as your cues are on
    them; else the grid the song is shown and written with, grid: dj-tempo.json's, tempo.py; else The Crate's own
    count), where each bar starts on rekordbox's clock ("at"), rekordbox's phrases as [(bar, name or None)]. pssi:
    (ext, dat), rekordbox's analysis files for the song."""
    rb = None
    if pssi and pssi[1] and os.path.isfile(pssi[1]):
        try:
            rb = rb_grid(pssi[1]) or None
        except Exception:
            rb = None
    parts = []
    if rb and pssi[0] and os.path.isfile(pssi[0]):
        try:
            parts, _ = pssi_parts(pssi[0], rb)
        except Exception:
            parts = []
    g, W = beats.analyse(path)
    late = beats.LATE + g["lead"]
    starts, P = bars(g)
    at = [s + late for s in starts]
    bar = 4 * P
    downs = [t for t, k in rb if k == 1] if rb else []
    if len(downs) > 8:  # rekordbox's downbeats, on its clock: its grid is the one its decks play by
        at = downs
        starts = [t - late for t in downs]
        bar = 4 * (rb[-1][0] - rb[0][0]) / max(len(rb) - 1, 1)  # (its bar too: its tempo can be half the detector's)
    elif grid and grid.get("bpm"):  # the grid the Cue Editor shows and the decks are written with (tempo.py)
        try:
            gd = [t for t, k in beats.times({"bar": 0, "lead": g["lead"], **grid, "secs": g["secs"]}, "rekordbox")
                  if k == 1]
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            gd = []
        if len(gd) > 8:
            at = gd
            starts = [t - beats.LATE - float(grid.get("lead", g["lead"])) for t in gd]  # (as cueedit.grid shows it)
            bar = 240 / float(grid["bpm"])
    keep = [i for i, s in enumerate(starts) if s < g["secs"] - P]
    starts, at = [starts[i] for i in keep], [at[i] for i in keep]
    F = profile(W, starts, g["secs"]) if starts else np.zeros((0, 4))
    marks = []
    for t, name in parts:  # each phrase on the bar it starts in (a fraction of a bar where the grid moved since)
        if at:
            i = max(0, min(int(np.searchsorted(at, t + 1e-3)) - 1, len(at) - 2)) if len(at) > 1 else 0
            frac = (t - at[i]) / (at[i + 1] - at[i]) if len(at) > 1 and at[i + 1] > at[i] else 0
            marks.append((i + float(frac), name))
    return {"F": F, "at": at, "parts": marks, "named": bool(parts) and all(n for _, n in parts),
            "bar": round(bar, 4), "lead": g["lead"]}


def place(song, step=None):
    """The parts of an analysed song (analyse()), with these settings (STEP's where not given): [{"s", "label"}]."""
    st = {**STEP, **(step or {})}
    if st["grid"] == "phrase":
        return phrased(song, st)
    F, at, parts = song["F"], song["at"], song["parts"]
    if not len(F):
        return []
    cuts, best = boundaries(F, st)
    sure = None
    if parts:  # rekordbox's phrase starts, onto the 4-bar grid where one is near (its phrases count from its grid)
        rb, names = [], []
        for x, name in parts:
            b = int(round(x))
            on = best + 4 * int(round((x - best) / 4))
            if abs(on - x) <= st["snap"]:
                b = on
            b = max(0, min(b, len(F) - 1))
            if rb and b <= rb[-1]:
                continue
            rb.append(b), names.append(name)
        if rb[0] != 0:
            rb, names = [0] + rb, [None] + names
        if st["cuts"] == "both":
            near = lambda c: any(abs(c - r) < st["gap"] for r in rb)
            rb2 = sorted(set(rb) | {c for c in cuts if not near(c)})
            names = [names[rb.index(c)] if c in rb else None for c in rb2]
            rb = rb2
        cuts = rb
        keep = {"all": NAMES, "ends": ("Intro", "Outro"), "none": ()}[st["names"]]
        sure = [n if n in keep else None for n in names]
        if song.get("named") and st["names"] == "all" and st["cuts"] == "rb":
            return merge(names, [at[c] for c in cuts], st["number"])  # rekordbox named every part: as they are
    names, cuts = label(F, cuts, sure, st)
    return merge(names, [at[c] for c in cuts], st["number"])


def points(path, pssi=None, step=None, grid=None):
    """The song's parts in time order, on rekordbox's clock: {"points", "bar": a bar in seconds, "down": the first
    downbeat (bar 1), "lead": rekordbox's clock less ffmpeg's, "from": "rekordbox" (its phrases) or "sound"}. pssi:
    (ext, dat), rekordbox's analysis files for the song; grid: its settled grid (analyse()). The parts start on
    downbeats."""
    song = analyse(path, pssi, grid)
    pts = place(song, step)
    if (step or {}).get("start") and len(song["at"]) and not any(abs(p["s"] - song["at"][0]) < song["bar"] / 2
                                                                  or p["label"] == "Start" for p in pts):
        pts.insert(0, {"s": round(float(song["at"][0]), 3), "label": "Start"})  # "1.1 Bars" (smartedit.name)
    out = {"points": pts, "bar": song["bar"], "lead": song["lead"], "from": "rekordbox" if song["parts"] else "sound"}
    if len(song["at"]):
        d = float(song["at"][0])
        if {**STEP, **(step or {})}["grid"] == "phrase" and len(song["at"]) > 1:  # (1.1 half a bar early: count from it)
            d += anchor(song.get("parts") or []) * (float(song["at"][1]) - d)
            if d < 0:
                d += float(song["at"][1]) - float(song["at"][0])
        out["down"] = round(d, 3)  # (bar numbers count from it: smartedit.bar)
    return out


from smartedit import grids, gridtag, on  # noqa: E402,F401 (the settled grid a song's points go by)


FILE = "smart-cues.json"
TRIES = 3  # runs a song cued before smartedit.FIX waits for its file or rekordbox's phrases before it stays as it is


def load(dir):
    try:
        with open(os.path.join(dir, FILE)) as f:
            got = json.load(f)
        return got if isinstance(got, dict) and isinstance(got.get("songs"), dict) else {"songs": {}}
    except (OSError, ValueError):
        return {"songs": {}}


def save(dir, data):
    tmp = os.path.join(dir, FILE + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=0, sort_keys=True)
    os.replace(tmp, os.path.join(dir, FILE))


def learnt(dir):
    """The settings and cue names learnt from songs you cued (cuelearn.py, Settings → Smart cues): STEP's where
    nothing was learnt."""
    import cuelearn
    st = cuelearn.step(dir)
    style = cuelearn.load(dir).get("style") or {}
    if style.get("number"):
        st["number"] = True
    if style.get("start"):  # a "1.1 Bars" cue on the first downbeat, as you put one
        st["start"] = True
    if style.get("nine"):  # an Intro on 9.1 (on by default too: STEP)
        st["nine"] = True
    return st


def remap(have, got):
    """A song worked out again whose smart cues The Crate put on the decks: each new point takes the id of the old
    one it replaces (the nearest of the same part, or another part right there), and notes where that was ("was"), so the cue The Crate
    put there moves and is renamed with it (cues.smart_fix); an old one with no new point is taken off ("gone"). A
    cue The Crate put that you then renamed or moved (on a deck or the page) is yours: it never matches, so it
    stays. New points beyond the old ones wait for a Fill on the page. Returns got, with ids and was."""
    import smartedit
    old = smartedit.ids(have)
    mine = smartedit.placed(have)
    old = [p for p in old if p["id"] in mine]
    look = have.get("look") or {}

    def shown(p):  # (the name its cue has: your name for the part where you gave one; the bar is matched either way)
        if p.get("name"):
            return p["name"]
        head, _, rest = p["label"].partition(" ")
        nm = (look.get(head) or {}).get("name") or head
        return f"{nm} {rest}" if rest else nm

    head = lambda p: p["label"].split(" ")[0]
    if "down" not in got:  # (bar numbers as its cues were named)
        got["bar"] = have.get("bar", got["bar"])
    near = 1.5 * float(got.get("bar") or have.get("bar") or 2.0)  # (another part only where the old one was)
    new = {**{k: have[k] for k in ("bars", "look") if k in have}, **got}  # (the names its cues get now)
    pairs = sorted(((head(a) != head(b), abs(a["s"] - b["s"]), i, j) for i, a in enumerate(got["points"])
                    for j, b in enumerate(old) if head(a) == head(b) or abs(a["s"] - b["s"]) <= near))
    took, used = {}, set()
    for _, _, i, j in pairs:
        if i not in took and j not in used:
            took[i] = j
            used.add(j)
    ids = {p["id"] for p in old} | {p["id"] for p in have.get("points") or [] if "id" in p}
    n = 0
    for i, p in enumerate(got["points"]):
        if i in took:
            b = old[took[i]]
            p["id"] = b["id"]
            if abs(b["s"] - p["s"]) < 0.005:  # (the same place, worked out a hair apart: its cue stays put)
                p["s"] = b["s"]
            was = [list(w) for w in b.get("was") or []]
            if abs(b["s"] - p["s"]) > 0.0005 or shown(b) != p["label"] or \
                    smartedit.shown(have, b, True) != smartedit.shown(new, p, True):
                # (its bar number counted afresh too, shown or not: a deck away while "Show the bar" was on has it)
                was = smartedit.gone_names(have, b)  # (every name its cue may have: bar on or off, earlier looks)
            if was:
                p["was"] = was
            continue
        while str(n) in ids:
            n += 1
        p["id"] = str(n)
        ids.add(p["id"])
    gone = [list(w) for w in have.get("gone") or []]
    for j, b in enumerate(old):
        if j not in used:
            gone += smartedit.gone_names(have, b)
    if gone:
        got["gone"] = gone
    got["put"] = sorted(b["id"] for b in old if b["id"] in {p["id"] for p in got["points"]})
    got["rev"] = have.get("rev", 0) + 1  # (Serato's copies follow an edit)
    got["moved"] = got["rev"]  # (an edit of yours on the page counts past this)
    got["lead"] = have.get("lead", got["lead"])  # (as its cues were put)
    return got


def ruled(have, got, step=None):
    """Michael's rule (Dec 15) on a song's smart cues as they are, for a song a fresh look would hear worse (it
    would lose a drop): each Drop (and its Hit) stays where it is; the Build-up before it moves to the 8 bars
    before it; the Intro goes on 9.1 when the first drop is 24 bars in or more (1.1 then the Start); a Breakdown
    from got (the fresh look) is added between two drops only where got hears both drops there too (within 2 bars).
    Only the cues The Crate put; no cue is taken off and names stay; points still waiting for a Fill stay unless
    one is within 2 bars of a cue. Returns points for remap(), as points() would
    (new ones wait for a Fill), or None."""
    import smartedit
    st = {**STEP, **(step or {})}
    size = float(have.get("bar") or 0)
    mine = smartedit.placed(have)
    pts = [{k: v for k, v in p.items() if k in ("s", "label", "name")} for p in smartedit.ids(have) if p["id"] in mine]
    if size <= 0 or not pts:
        return None
    first = smartedit.down(have)
    while first - size >= -0.02:
        first -= size
    x = lambda p: (p["s"] - first) / size  # noqa: E731 (0 = 1.1)
    head = lambda p: p["label"].split(" ")[0]  # noqa: E731
    drops = sorted((p for p in pts if head(p) == "Drop" and not p["label"].endswith("Hit")), key=x)
    near = lambda b, but=None: any(abs(x(q) - b) < 1 and q is not but for q in pts)  # noqa: E731
    for i, d in enumerate(drops):
        lo = x(drops[i - 1]) if i else -1.0
        ups = [p for p in pts if head(p) == "Build-up" and lo + 0.5 < x(p) < x(d) - 0.5]
        if ups and x(d) - 8 > lo + 0.5:
            b = max(ups, key=x)
            if not near(x(d) - 8, b):
                b["s"] = round(d["s"] - 8 * size, 3)
    wait = [{k: v for k, v in p.items() if k in ("s", "label", "name")} for p in smartedit.ids(have)
            if p["id"] not in mine and not any(abs(x(p) - x(q)) < 2 for q in pts)]  # (still waiting for a Fill)
    new = []
    if drops and st["nine"] and x(drops[0]) >= 23.5 and not near(8):
        one = next((p for p in pts if abs(x(p)) < 0.5 and head(p) in ("Intro", "Start")), None)
        if one is not None and head(one) == "Intro":  # (that cue moves to 9.1 and 1.1 is the Start, as points())
            one["s"] = round(first + 8 * size, 3)
            new.append({"s": round(first, 3), "label": "Start"})
        else:
            new.append({"s": round(first + 8 * size, 3), "label": "Intro"})
    heard = [(p["s"] - first) / size for p in got.get("points") or [] if head(p) == "Drop" and
             not p["label"].endswith("Hit")]
    for p in got.get("points") or []:
        b = (p["s"] - first) / size
        lo = [d for d in drops if x(d) < b - 7.5]
        hi = [d for d in drops if x(d) > b + 7.5]
        if head(p) != "Breakdown" or not lo or not hi or near(b) or \
                any(head(q) == "Breakdown" and x(lo[-1]) < x(q) < x(hi[0]) for q in pts + new):
            continue
        if all(any(abs(h - x(d)) <= 2 for h in heard) for d in (lo[-1], hi[0])):
            new.append({"s": round(first + round(b) * size, 3) if abs(b - round(b)) < 0.05 else p["s"],
                        "label": "Breakdown"})
    k = sum(1 for q in pts if head(q) == "Breakdown")
    for q in sorted(new, key=lambda q: q["s"]):
        if q["label"] == "Breakdown":
            k += 1
            q["label"] = f"Breakdown {k}" if st["number"] or k > 1 else "Breakdown"
    nine = [q for q in new if q["label"] in ("Start", "Intro")]  # (always: a Fill puts what has no pad on a memory cue)
    new = nine + [q for q in new if q not in nine][:max(PADS - len(pts) - len(nine), 0)]
    new += [q for q in wait if not any(abs(x(q) - x(n)) < 2 for n in new)]
    out = {"points": sorted(pts + new, key=lambda q: q["s"]), "bar": have["bar"], "lead": have.get("lead", 0)}
    out.update({k: have[k] for k in ("down", "from") if k in have})
    return out


KEEP = ("placed", "noroom", "asked", "kept", "gone", "off", "rev", "srev")  # what stays when a song is worked out again
MOVE = ("done", "look", "looks", "bars", "srev")  # and when the cues The Crate put move with it


def cued(song):
    """True once The Crate has put the song's smart cues on a deck: from then on only you change them (the Cue
    Editor, or redo() when you ask for it), never a sync."""
    return bool(song.get("placed") or song.get("put") or song.get("done"))


def redo(dir, src, rel, pssi=None, data=None, hold=False):
    """Works one song out again now, with the settings learnt, because you asked (the Cue Editor, after "are you
    sure"): the smart cues The Crate put move and are renamed to the new parts (remap; ones you edited on the page
    too), ones with no new part are taken off at the next update; cues you set yourself are never touched. Returns
    the song's new entry (saved), or None when the file can't be read or has no parts (a cued song then stays as
    it was). hold: its cues stay and only the rule moves them (ruled()), for a song a fresh look would hear worse."""
    data = data or load(dir)
    have = data["songs"].get(rel) or {}
    path = os.path.join(src, rel)
    try:
        size = os.stat(path).st_size
        try:
            step = learnt(dir)
        except Exception:
            step = {}
        got = points(path, pssi, step, **on(grids(dir).get(rel), path))
    except Exception:
        return None
    if hold:  # (its drops stay: Michael's rule on the cues as they are, ruled())
        got = ruled(have, got, step) if cued(have) else None
        if got is None:
            return None
        got = remap(have, got)
        if len(got.get("gone") or []) > len(have.get("gone") or []):  # (never: every cue it had is in got)
            return None
        keep = {k: v for k, v in have.items() if k in KEEP + MOVE}
        gs = gridtag(grids(dir).get(rel), path)
        song = {**keep, **got, "v": VERSION, "size": size, "rb": bool(pssi), "gs": gs}
        if step:  # (no "pst": a Replace works the song out afresh)
            song["st"] = json.dumps(step, sort_keys=True)
        data["songs"][rel] = song
        save(dir, data)
        return song
    if cued(have) and not got["points"]:  # (nothing found: its cues stay as they are, still known as ours)
        return None
    keep = {k: v for k, v in have.items() if k in KEEP}
    if cued(have) and have.get("points"):
        got = remap(have, got)
        keep.update({k: have[k] for k in MOVE if k in have})
    gs = gridtag(grids(dir).get(rel), path)
    song = {**keep, **got, "v": VERSION, "size": size, "rb": bool(pssi), "gs": gs, "pgs": gs,
            "pst": json.dumps(step, sort_keys=True) if step else ""}  # (the settings these points were worked out with)
    if step:
        song["st"] = json.dumps(step, sort_keys=True)
    data["songs"][rel] = song
    save(dir, data)
    return song


def fresh(dir, src, rel):
    """The song's parts as the setter works them out now, with the settings learnt and rekordbox's phrases (Replace
    all cues, in the Cue Editor): the ones worked out already when they still are, else worked out now; nothing is
    saved. {"points", "bar", "lead"}."""
    have = load(dir)["songs"].get(rel) or {}
    try:
        step = learnt(dir)
    except Exception:
        step = {}
    # ("pst", not "st": find() moves "st" on for a song already cued without working its points out again)
    path = os.path.join(src, rel)  # ("pgs": the grid they were worked out on, as "pst" the settings)
    if have.get("points") and have.get("v") == VERSION and have.get("rb") and \
            have.get("pst") == (json.dumps(step, sort_keys=True) if step else "") and \
            have.get("pgs", "") == gridtag(grids(dir).get(rel), path):
        return {k: have[k] for k in ("points", "bar", "lead", "down") if k in have}
    import cuelearn
    return points(os.path.join(src, rel), cuelearn.pssi_of(src, [rel]).get(rel), step, **on(grids(dir).get(rel), os.path.join(src, rel)))


def find(dir, src, rels, pssi, budget=240.0, data=None, before=None, ahead=None):
    """Works out the parts of the songs not cued yet (or changed since, or worked out with other settings than the
    ones learnt since), for up to budget seconds; the rest next run. A song whose cues are in is never worked out
    again here, whatever changed (redo() does that, when you ask for it), except once after the fix (upgrade()): then,
    as in redo(), only the cues still as The Crate put them move and are renamed; yours are never touched. pssi:
    {rel: (ext, dat)} where rekordbox has analysed the song. before(data): run on the data just before it is saved
    (cues.smart_clear: the move and what it takes off land together). ahead(rel, song): run on a song cued before
    the fix just before it is worked out again (cues.py reads your cues then). Returns the data (saved)."""
    data = data or load(dir)
    songs = data["songs"]
    first = set(data.get("both") or [])  # (the songs the page asks about: worked out first)
    rels = sorted(rels, key=lambda r: (r not in first, not upgrade(songs.get(r) or {})))
    grid = grids(dir)
    try:
        step = learnt(dir)
    except Exception:  # (a broken settings file: the built-in settings)
        step = {}
    tag = json.dumps(step, sort_keys=True) if step else ""
    t0, changed = time.time(), False
    for rel in rels:
        path = os.path.join(src, rel)
        try:
            st = os.stat(path)
        except OSError:
            continue
        have = songs.get(rel) or {}
        rb, gs = bool(pssi.get(rel)), gridtag(grid.get(rel), path)
        same = have.get("v") == VERSION and have.get("st", "") == tag and have.get("gs", "") == gs
        if same and have.get("size") == st.st_size and have.get("rb", rb) == rb:
            continue
        if cued(have) and not upgrade(have):  # its cues are in: a new version, settings, grid or analysis changes nothing
            if int(have.get("v") or 0) < FIX:  # (kept as you edited them; a Replace works them out afresh, on the downbeat)
                have.pop("pst", None), have.pop("pgs", None)
            have.update(v=VERSION, size=st.st_size, rb=rb, gs=gs, **({"st": tag} if tag else {}))
            changed = True
            continue
        if time.time() - t0 > budget:
            break
        if cued(have):  # (worked out before FIX: once more, its cues The Crate put follow)
            if ahead is not None:
                ahead(rel, have)
            got, phrases = None, have.get("from", "rekordbox" if have.get("rb") else "sound") == "rekordbox"
            if rb or not phrases:  # (cued from rekordbox's phrases: only with them again, not by ear)
                try:
                    got = points(path, pssi.get(rel), step, **on(grid.get(rel), path))
                except Exception:  # (a file that couldn't be read just now)
                    got = None
            if got is not None and phrases and got.get("from") != "rekordbox":  # (its phrases unreadable now)
                got = None
            if got is None and have.get("tries", 0) + 1 < TRIES:  # tried again next run
                have["tries"] = have.get("tries", 0) + 1
                changed = True
                continue
            if got and got["points"]:
                song = {**{k: v for k, v in have.items() if k in KEEP + MOVE}, **remap(have, got)}
                song["pst"], song["pgs"] = tag, gs
                if not song.get("put") and song.get("placed"):  # (none of the old ones matched: none on a deck now)
                    song["placed"] = 0
            else:  # (nothing found, or not now after TRIES runs: its cues stay as they were, not new work)
                song = have
                song.pop("pst", None), song.pop("pgs", None)  # (so a Replace or Learn works it out afresh: fresh() won't take these)
                song["old"] = True  # (from before the fix: they stay where they are, no new deck gets them)
            song.pop("tries", None)
            song.update(v=VERSION, size=st.st_size, rb=rb, gs=gs, **({"st": tag} if tag else {}))
            songs[rel] = song
            changed = True
            continue
        try:
            got = points(path, pssi.get(rel), step, **on(grid.get(rel), path))
        except Exception as e:  # a file that can't be decoded: said once, tried again when it changes
            got = {"points": [], "bar": 0, "lead": 0, "from": "", "error": str(e)[:200]}
        keep = {k: v for k, v in have.items() if k in KEEP}
        songs[rel] = {**keep, **got, "v": VERSION, "size": st.st_size, "rb": rb, "gs": gs, "pgs": gs, "pst": tag}
        if tag:
            songs[rel]["st"] = tag
        changed = True
    if before is not None and before(data):
        changed = True
    if changed:
        save(dir, data)
    return data


def counts(data):
    """(songs that got smart cues, songs where some had no room)."""
    s = data.get("songs", {}).values()
    return sum(1 for x in s if x.get("placed")), sum(1 for x in s if x.get("noroom"))


if __name__ == "__main__":
    p = points(sys.argv[1], tuple(sys.argv[2:4]) if len(sys.argv) > 3 else None)
    for x in p["points"]:
        print(f"{int(x['s'] // 60)}:{x['s'] % 60:05.2f}  {x['label']}")
