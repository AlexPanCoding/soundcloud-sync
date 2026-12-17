"""Learn from your own cues: songs you marked as cued the way you want them teach the smart cue setter where your
parts start and what you call them.

Each marked song's cues (read from rekordbox on this Mac, never written) are matched to the parts smartcues.py
finds, on rekordbox's bars: a cue at the bar where it puts a part of the same kind is a hit. "Learn" tries the
setter's settings (smartcues.STEP) one at a time, keeps each change that gets more of your cues right without
adding cues you didn't set, and keeps the result only when it beats the settings it started from. It also learns
how you name cues: "Drop 1" for the first drop, the bar after the name ("Drop 1 (37.1)"), a "1.1 Bars" cue on the
first downbeat.

Settings learnt here are this Mac's own (smart-learn.json); Reset puts back the built-in ones. The marks, the
settings and the last result need only the standard library (the page's server reads them); learning itself runs
on The Crate's own python: `python3 cuelearn.py learn <The Crate's folder> <music folder>`."""
import bisect, json, os, re, sys, time

FILE = "smart-learn.json"
PROGRESS = "smart-learn-progress.json"  # how far a Learn has got, for the page: {"step", "done", "total"}
PARTS = {"Intro", "Build-up", "Drop", "Breakdown", "Outro"}  # (smartcues.NAMES)
# rekordbox's colour codes Michael gives each part (a cue named only by its bar goes by its colour)
BYCOLOR = {38: "Build-up", 32: "Build-up", 42: "Drop", 1: "Breakdown", 56: "Outro", 9: "Intro", 5: "Intro",
           22: "Start"}
PATTERNS = (("Intro", r"intro"), ("Build-up", r"build[\s-]*up"), ("Drop", r"drop"), ("Breakdown", r"break\s*down"),
            ("Outro", r"outro"), ("Other", r"verse|bridge|chorus|hook"))
# the settings Learn tries, each value in turn (today's first)
CHOICES = {
    "names": ["all", "ends", "none"], "cuts": ["rb", "both"], "snap": [0.0, 1.0],
    "on8": [0.7, 0.5, 1.0], "on4": [1.3, 99.0], "on16": [0.7, 0.4], "gap": [4, 8],
    "kick_drop": [99.0, 3.0, 4.0], "drop_bass": [3.0, 4.5], "drop_loud": [2.5, 4.0],
    "intro": ["first", "entry"], "outro": [0, 8], "grid": ["phrase", "free"], "full": [3.0, 2.0, 4.5],
}


def kinds(name, color=None):
    """The parts a cue of yours may mark, from its name (or its colour when the name is only a bar): a set of
    "Intro", "Build-up", "Drop", "Breakdown", "Outro"; {"Start"} for the 1.1 Bars cue, {"Hit"} for a late hit,
    {"Other"} for anything else (a verse, a vocal)."""
    n = (name or "").lower()
    if re.search(r"1\.1\s*bars", n):
        return {"Start"}
    if re.search(r"\bhit\b|fake", n):
        return {"Hit"}
    out = {k for k, pat in PATTERNS if re.search(pat, n)}
    if not out and re.fullmatch(r"\s*\(?\d+\.\d\)?\s*", n) and color in BYCOLOR:
        out.add(BYCOLOR[color])
    return out or {"Other"}


def barno(t, at):
    """Where a time (rekordbox's clock) is in the song's bars, counting from 1 (bar 9 halfway: 9.5)."""
    at = [float(x) for x in at]
    if len(at) < 2:
        return 1.0
    i = max(0, min(bisect.bisect_right(at, t + 1e-3) - 1, len(at) - 2))
    return i + 1 + (t - at[i]) / (at[i + 1] - at[i])


def truth(cues, at):
    """Your cues [(seconds on rekordbox's clock, name, colour code)] as [{"bar", "kinds", "name"}]."""
    return [{"bar": barno(s, at), "kinds": kinds(nm, col), "name": nm or ""} for s, nm, col in cues]


def score(pred, tru, tol=0.5):
    """pred: [(bar, part)]. Each of your part cues is a hit (a point within half a bar, of that part), wrong (a
    point there, another part) or missed; an extra is a point at a bar where you put no cue."""
    want = [t for t in tru if t["kinds"] & PARTS]
    hit = wrong = miss = 0
    used = set()
    for t in want:
        near = [(abs(b - t["bar"]), i) for i, (b, _) in enumerate(pred) if abs(b - t["bar"]) <= tol and i not in used]
        if not near:
            miss += 1
            continue
        i = min(near)[1]
        used.add(i)
        if pred[i][1] in t["kinds"]:
            hit += 1
        else:
            wrong += 1
    other = [t["bar"] for t in tru if not t["kinds"] & PARTS]  # (a point on your start, hit or verse cue is fine)
    extra = sum(1 for i, (b, _) in enumerate(pred) if i not in used and not any(abs(b - o) <= tol for o in other))
    return {"hit": hit, "wrong": wrong, "miss": miss, "extra": extra, "n": len(want)}


def total(examples, step):
    """The counts over all examples [(analysed song, truth)] with these settings."""
    import smartcues
    tot = {"hit": 0, "wrong": 0, "miss": 0, "extra": 0, "n": 0}
    for song, tru in examples:
        pred = [(barno(p["s"], song["at"]), p["label"].split(" ")[0]) for p in smartcues.place(song, step)]
        for k, v in score(pred, tru).items():
            tot[k] += v
    return tot


def merit(t):
    """One number to better: your cues got right, less half a point for each cue you didn't set."""
    return t["hit"] - 0.5 * t["extra"] - 0.25 * t["wrong"]


ROUNDS = 4  # (fit: rounds at most)


def fit(examples, start=None, tick=None):
    """Settings that get more of your cues right: each setting in turn, each of its values, kept when it's better
    (ties: the one nearer the built-in settings), until a round changes nothing. Returns (step, counts).
    tick(done, total): each setting tried, out of the most it could try (the rest skipped when it settles early)."""
    import smartcues
    step = {k: smartcues.STEP[k] for k in CHOICES}
    step.update({k: v for k, v in (start or {}).items() if k in CHOICES})
    near = lambda s: -sum(s[k] != smartcues.STEP[k] for k in CHOICES)
    best = (merit(total(examples, step)), near(step))
    per = sum(len(vals) - (step[k] in vals) for k, vals in CHOICES.items())
    most, done = ROUNDS * per, 0
    for _ in range(ROUNDS):
        moved = False
        for k, vals in CHOICES.items():
            for v in vals:
                if v == step[k]:
                    continue
                trial = {**step, k: v}
                sc = (merit(total(examples, trial)), near(trial))
                if sc > best:
                    best, step, moved = sc, trial, True
                done += 1
                if tick:
                    tick(min(done, most), most)
        if not moved:
            break
    if tick:
        tick(most, most)
    return step, total(examples, step)


def held_out(examples, start=None):
    """How well learning does on songs it didn't learn from: each song in turn left out, the settings learnt from
    the rest, scored on it. Returns (counts learnt, counts with the starting settings), both over the left-out songs."""
    import smartcues
    got = {"hit": 0, "wrong": 0, "miss": 0, "extra": 0, "n": 0}
    was = dict(got)
    for i in range(len(examples)):
        step, _ = fit(examples[:i] + examples[i + 1:], start)
        for k, v in total([examples[i]], step).items():
            got[k] += v
        for k, v in total([examples[i]], {**smartcues.STEP, **(start or {})}).items():
            was[k] += v
    return got, was


def style(names):
    """How you name your cues, from their names: {"number": "Drop 1" for a first drop, "bars": the bar after the
    name ("Drop 1 (37.1)"), "start": a "1.1 Bars" cue on the first downbeat}. None where your cues don't say."""
    parts = [n for n in names if n and kinds(n) & PARTS]
    out = {"number": None, "bars": None, "start": None}
    if parts:
        numbered = [n for n in parts if re.search(r"(intro|up|drop|down|outro)\s*1\b", n, re.I)]
        out["number"] = len(numbered) * 2 >= sum(1 for n in parts if re.search(r"drop|build", n, re.I)) > 0 or None
        out["bars"] = sum(1 for n in parts if re.search(r"\d+\.\d\)?\s*$", n)) * 2 > len(parts)
    if names:
        out["start"] = any(kinds(n) == {"Start"} for n in names if n)
    return out


def load(dir):
    try:
        with open(os.path.join(dir, FILE)) as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def save(dir, data):
    tmp = os.path.join(dir, FILE + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(dir, FILE))


def step(dir):
    """This Mac's learnt settings for the smart cue setter ({} for the built-in ones)."""
    got = load(dir).get("step") or {}
    return {k: v for k, v in got.items() if k in CHOICES and v in CHOICES[k]}


def tag(st):
    """A short mark of the settings a song's parts were worked out with (a song worked out with others is redone)."""
    return json.dumps({k: st[k] for k in sorted(st)}, sort_keys=True) if st else ""


def learn(dir, examples, names, rels=()):
    """Learns from the marked songs: examples [(analysed song, truth)], names: all their cue names. Saves the
    settings (when they beat the ones in use) and the naming style; returns the line for the page (kept as last)."""
    import smartcues
    now = {**smartcues.STEP, **step(dir)}
    before = total(examples, now)
    new, after = fit(examples, step(dir), lambda done, most: progress(dir, "Trying settings", done, most))
    kept = merit(after) > merit(before)
    n = before["n"]
    if not n:
        line = "No part cues (Intro, Build-up, Drop, Breakdown, Outro) on the marked songs yet"
    elif not kept:
        line = f"Already as good as it gets on these songs: {before['hit']} of {n} of your cues right"
    else:
        line = (f"Learnt from {len(examples)} songs: {before['hit']} → {after['hit']} of your {n} cues right. "
                "Songs not cued yet get your style")
    data = load(dir)  # (read again: songs marked or unmarked while it learnt stay so)
    if kept:
        data["step"] = {k: v for k, v in new.items() if v != smartcues.STEP[k]}
    data["style"] = {k: v for k, v in style(names).items() if v is not None}
    data["style_at"] = int(time.time())  # (when the style itself last changed: the cloud's newest-wins goes by it)
    data.pop("style_from", None)  # (learnt here, from these songs: cloud.sync_shared may share it)
    data["last"] = {"before": before, "after": after if kept else before, "songs": len(examples),
                    "at": int(time.time()), "line": line, "from": list(rels) if n else []}  # (from: the songs it learnt from)
    save(dir, data)
    return line


def progress(dir, what, done, most):
    """Notes how far a Learn has got (smart-learn-progress.json): the page shows "Reading your songs: 2 of 5"."""
    try:
        tmp = os.path.join(dir, PROGRESS + ".tmp")
        with open(tmp, "w") as f:
            json.dump({"step": what, "done": int(done), "total": int(most)}, f)
        os.replace(tmp, os.path.join(dir, PROGRESS))
    except OSError:  # (only the page's progress bar: never stops a Learn)
        pass


def how_far(dir):
    """How far the Learn running now has got: {"step", "done", "total"}, or None."""
    try:
        with open(os.path.join(dir, PROGRESS)) as f:
            got = json.load(f)
        return {"step": str(got["step"]), "done": int(got["done"]), "total": int(got["total"])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def marked(dir):
    """The songs you marked as cued the way you want ("Learn from this song")."""
    return [r for r in load(dir).get("songs") or [] if isinstance(r, str)]


def mark(dir, rel, on=True):
    """Marks a song to learn from (on) or takes the mark off."""
    data = load(dir)
    got = [r for r in data.get("songs") or [] if isinstance(r, str) and r != rel]
    data["songs"] = sorted(got + [rel]) if on else got
    save(dir, data)


def code(color):
    """rekordbox's colour code for a cue's colour ("#e62828" or "e62828": 42), None if it isn't one of its own."""
    import cues
    c = "#" + str(color or "").lstrip("#").lower()
    return next((k for k, v in cues.HOT.items() if v == c), None)


def examples(src, rels, pssi, mine, tick=None, used=None):
    """The marked songs, analysed, with your cues: [(song, truth)], and all your cue names. pssi: {rel: (ext,
    dat)}, rekordbox's analysis files; mine(rel): your cues in the song, [{"ms" on rekordbox's clock, "name",
    "color"}] (The Crate's smart cues left out). A song that can't be read is left out. tick(done, total): each
    song read."""
    import smartcues
    out, names = [], []
    for n, rel in enumerate(rels):
        if tick:
            tick(n, len(rels))
        have = [c for c in mine(rel) or [] if c and "ms" in c]
        if not have:
            continue
        try:
            song = smartcues.analyse(os.path.join(src, rel), pssi.get(rel))
        except Exception:
            continue
        if not len(song["F"]):
            continue
        if used is not None:
            used.append(rel)
        out.append((song, truth([(c["ms"] / 1000, c.get("name") or "", code(c.get("color"))) for c in have],
                                song["at"])))
        names += [c.get("name") or "" for c in have]
    return out, names


def reset(dir):
    """Back to the built-in settings and names (the marked songs stay marked)."""
    data = load(dir)
    data.pop("step", None), data.pop("style", None), data.pop("last", None), data.pop("style_from", None)
    data["style_at"] = int(time.time())  # (a reset is a change too: it reaches the account and the other Macs)
    save(dir, data)


def pssi_of(src, rels):
    """{rel: (ext, dat)}: rekordbox's analysis files for these songs on this Mac, read from its library (never
    written); {} without rekordbox."""
    import cues
    try:
        db = cues.mac_open(None)
    except Exception:
        return {}
    try:
        have = cues.mac_read(db, src, rels)
        share = os.environ.get("REKORDBOX_SHARE") or os.path.join(os.path.dirname(cues.mac_file(db, None)), "share")
        if not os.path.isdir(share):
            share = os.path.expanduser("~/Library/Pioneer/rekordbox/share")
        out = {}
        for rel, h in have.items():
            if h.get("anlz"):
                dat = share + h["anlz"] if h["anlz"].startswith("/") else os.path.join(share, h["anlz"])
                out[rel] = (dat[:-4] + ".EXT", dat)
        return out
    except Exception:
        return {}
    finally:
        try:
            db.close()
        except Exception:
            pass


def yours(dir, rel):
    """Your cues in a song as the Cue Editor shows them: the ones every deck shares (cues-state.json, cues.py), or
    rekordbox's own when cues aren't kept in step, with an edit of yours not carried yet already in; hot and memory
    cues, less the smart cues The Crate put there that are still as it put them."""
    import cueedit, dj, smartedit
    try:
        with open(os.path.join(dir, "cues-state.json")) as f:
            track = (json.load(f).get("tracks") or {}).get(rel) or {}
    except (OSError, ValueError, AttributeError):
        track = {}
    shown = cueedit.view(dir, rel, track.get("truth") if dj.options(dir)["cues"] else track.get("alone"))
    song = smartedit.view(dir)["songs"].get(rel) or {}
    ours = [(p["s"], smartedit.forms(song, p["s"], smartedit.shown(song, p)))
            for p in smartedit.ids(song) if p["id"] in smartedit.placed(song)]
    out = []
    for c in shown.values():
        if not isinstance(c, dict) or not isinstance(c.get("ms"), (int, float)):
            continue
        if any(abs(c["ms"] / 1000 - s) < 0.01 and c.get("name") in names for s, names in ours):
            continue
        out.append(c)
    return out


def run(dir, src):
    """Learn: the marked songs, read and analysed, teach the setter (learn). Returns the line for the page."""
    rels = [r for r in marked(dir) if os.path.isfile(os.path.join(src, r))]
    if not rels:
        line = "Mark songs you cued the way you want first (Cue Editor: Learn on a song)"
    else:
        progress(dir, "Reading your songs", 0, len(rels))
        took = []
        got, names = examples(src, rels, pssi_of(src, rels), lambda rel: yours(dir, rel),
                              lambda done, most: progress(dir, "Reading your songs", done, most), took)
        progress(dir, "Reading your songs", len(rels), len(rels))
        if not got:
            line = "None of the marked songs has cues of yours to learn from yet"
        else:
            return learn(dir, got, names, took)
    data = load(dir)
    data["last"] = {**(data.get("last") or {}), "line": line, "at": int(time.time())}
    save(dir, data)
    return line


if __name__ == "__main__" and sys.argv[1:2] == ["learn"]:
    print(json.dumps({"line": run(sys.argv[2], sys.argv[3])}))
