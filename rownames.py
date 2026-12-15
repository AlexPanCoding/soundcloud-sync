"""Every deck library's row shows the song's own name (dj.py, each run, before the libraries are written).

A row used to follow a name only when it still showed one the song had been called on the page (naming.follows):
a name that changed any other way (a Soulseek file swapped for the right one, a file's tags put right, a row written
from an older file's tags: "Promo" as the artist) stayed wrong on the decks for good. Now each library's rows are read
first (shown.py for rekordbox on this Mac and the USB's rekordbox library, engine.names_there for Engine DJ), and a
row follows the song's name unless you typed that name there yourself:

  - it shows the song's name: nothing to do
  - it shows what it showed after The Crate's last run, or nothing, or a name the song went by: it follows
  - it shows something else: you typed it (in rekordbox or Engine DJ), so it stays, and stays yours until you
    type the song's own name there again

names-shown.json keeps what each library showed after the last run ("seen") and the names you typed ("hand").
The first run has no record, so every row follows; what each showed then is kept in names-sweep.json, and each
library was backed up before it was written (dj-backups/). The older USB library (export.pdb) and Serato follow:
export.pdb copies the USB's rekordbox library's names (rekordbox_pdb.py), Serato reads the USB copy's own tags.

Standard library only (dj.py's Python). Libraries: "rekordbox" (this Mac), "usb:<USB>" (its rekordbox library),
"engine:<USB>" (its Engine DJ library)."""
import json, os, subprocess, unicodedata

FILE, SWEEP = "names-shown.json", "names-sweep.json"
FIELDS = ("artist", "title")


def nfc(s):
    return unicodedata.normalize("NFC", str(s or "")).strip()


def load(d):
    try:
        with open(os.path.join(d, FILE), encoding="utf-8") as f:
            r = json.load(f)
        return {"seen": r.get("seen") or {}, "hand": r.get("hand") or {}}
    except (OSError, ValueError):
        return {"seen": {}, "hand": {}}


def save(d, rec, name=FILE):
    with open(os.path.join(d, name + ".tmp"), "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=0, sort_keys=True)
    os.replace(os.path.join(d, name + ".tmp"), os.path.join(d, name))


def moves(d, src):
    """Each file a song was before ({was: is}, both inside the music folder): dj.py's moves, conversions (aiff.py) and
    Soulseek's From Soulseek/ moves."""
    out, root = {}, os.path.join(src, "")
    for name in ("dj-moved.tsv", "dj-converted.tsv", "soulseek-moved.tsv"):
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    if len(p) < 2:
                        continue
                    a, b = (x[len(root):] if x.startswith(root) else x for x in p[:2])
                    if not os.path.isabs(a) and not os.path.isabs(b):
                        out.setdefault(a, b)
        except OSError:
            pass
    return out


def run(py, args, job):
    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run([py, os.path.join(here, "shown.py"), *args], input=json.dumps(job), capture_output=True,
                       text=True, timeout=300)
    if r.returncode:
        raise RuntimeError((r.stderr.strip().splitlines() or ["stopped"])[-1][:300])
    return json.loads(r.stdout or "null")


def read(d, src, songs, deck, stick, py):
    """({library: {rel: [artist, title]}}, [rekordbox rows on this Mac that are only leftovers: shown.left]). A
    library that isn't there (or can't be read) is left out: nothing about it changes."""
    import engine
    shown, left = {}, []
    if py and os.path.exists(py):
        mac = run(py, [], {"src": src, "rels": [s["rel"] for s in songs], "moves": moves(d, src)})
        if mac is not None:
            shown["rekordbox"], left = mac["names"], mac["left"]
        if stick:
            usb = run(py, ["--usb"], {"usb": stick, "songs": deck})
            if usb is not None:
                shown["usb:" + os.path.basename(stick)] = usb
    if stick:
        e = engine.names_there(stick, deck)
        if e is not None:
            shown["engine:" + os.path.basename(stick)] = e
    return shown, left


def plan(d, songs, shown):
    """What each library does with each song's name: {library: {rel: {"follow": {field: shown}, "hand": [field]}}}.
    Notes the names you typed (names-shown.json "hand") and, the first time, what every row showed before."""
    rec, by, out, first = load(d), {s["rel"]: s for s in songs}, {}, {}
    for lib, rows in shown.items():
        seen, hand = rec["seen"].get(lib), rec["hand"].setdefault(lib, {})
        for rel, now in rows.items():
            s = by.get(rel)
            if s is None:
                continue
            went = s.get("named") or {}
            for i, field in enumerate(FIELDS):
                want, there = nfc(s.get(field)), nfc(now[i])
                mine = hand.setdefault(rel, {})
                if not want or there == want:
                    if field in mine:  # the song's own name again: no longer yours alone
                        mine.pop(field)
                    continue
                if field in mine and nfc(mine[field]) == there:
                    out.setdefault(lib, {}).setdefault(rel, {"follow": {}, "hand": []})["hand"].append(field)
                    continue
                last = (seen or {}).get(rel)
                if seen is None or last is None or not there or there == nfc(last[i]) or \
                        there in {nfc(x) for x in went.get(field) or []}:
                    out.setdefault(lib, {}).setdefault(rel, {"follow": {}, "hand": []})["follow"][field] = now[i]
                    if seen is None:
                        first.setdefault(lib, {})[rel] = now
                else:  # typed in that library: it stays
                    mine[field] = now[i]
                    out.setdefault(lib, {}).setdefault(rel, {"follow": {}, "hand": []})["hand"].append(field)
            if rel in hand and not hand[rel]:
                hand.pop(rel)
    rec["hand"] = {k: v for k, v in rec["hand"].items() if v}
    save(d, rec)
    if first:
        try:
            with open(os.path.join(d, SWEEP), encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            old = {}
        for lib, rows in first.items():
            old.setdefault(lib, {}).update({r: v for r, v in rows.items() if r not in old.get(lib, {})})
        save(d, old, SWEEP)
    return out


def ahead(songs, todo):
    """The songs as one library's writer gets them: a row to follow has the name it shows among the song's former
    names (naming.follows then renames it), a name you typed there is never among them, and "hand" lists your
    fields (engine.py's not-yet-analysed rows, which take the song's name every run otherwise, skip those)."""
    if not todo:
        return songs
    out = []
    for s in songs:
        t = todo.get(s["rel"])
        if not t:
            out.append(s)
            continue
        named = {f: list(v) for f, v in (s.get("named") or {}).items()}
        for f, v in t["follow"].items():
            named.setdefault(f, []).append(v)
        for f in t["hand"]:
            named[f] = [x for x in named.get(f) or [] if nfc(x) != nfc(s.get(f))]
        out.append({**s, "named": named, **({"hand": sorted(t["hand"])} if t["hand"] else {})})
    return out


def remember(d, shown):
    """What each library shows after this run: next run, a row showing something else was typed there."""
    rec = load(d)
    for lib, rows in shown.items():
        rec["seen"][lib] = rows
    save(d, rec)


def count(songs, shown):
    """{library: rows showing another name than the song's own (yours included)}: for the log and the page."""
    by = {s["rel"]: s for s in songs}
    return {lib: sum(1 for rel, now in rows.items() if rel in by and any(
        nfc(by[rel].get(f)) and nfc(now[i]) != nfc(by[rel].get(f)) for i, f in enumerate(FIELDS)))
        for lib, rows in shown.items()}
