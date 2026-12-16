"""What the rekordbox libraries show as each Crate song's name now, read only (dj.py's names step, names.py).

  mac:  rekordbox on this Mac (master.db): {rel: [artist, title]}, and the rows it still keeps for a file that became
        another (a FLAC now an AIFF, a WAV now an MP3, a Soulseek file moved out of From Soulseek/) whose new file has
        its own row there already: `left`, each with everything it holds also on that row (its cues), so taking it
        out loses nothing (rekordbox.py forget()).
  usb:  the USB's own rekordbox library (PIONEER/rekordbox/exportLibrary.db), read from a copy made here.

Runs with the analyser's Python (pyrekordbox). Never writes anything."""
import json, os, shutil, sys, tempfile, unicodedata

import place
import rekordbox
import rekordbox_usb


def nfc(s):
    return unicodedata.normalize("NFC", str(s or "")).strip()


def stem(p):
    return os.path.splitext(p)[0]


def mac(job, db_file=None):
    """{"names": {rel: [artist, title]}, "left": [path, ...]}; None without rekordbox on this Mac."""
    db = rekordbox.opened(db_file)
    if db is None:
        return None
    try:
        src = job["src"]
        rows = [c for c in db.get_content().all() if c.FolderPath]
        have = {nfc(c.FolderPath): c for c in rows}
        names = {}
        for rel in job["rels"]:
            c = have.get(nfc(os.path.join(src, rel)))
            if c is not None:
                names[rel] = [c.Artist.Name if c.Artist is not None else "", c.Title or ""]
        return {"names": names, "left": left(have, src, job["rels"], job.get("moves") or {})}
    finally:
        db.close()


def left(have, src, rels, moves):
    """Rows in the music folder whose file is gone, where the song now lives on as another file that has its own
    row (by the moves dj.py keeps: was -> is, or the same name in the same folder as another kind of file), and
    every cue the old row holds is on the new one too (a hot cue on the same pad within 0.1 s, a memory cue the
    same): the old row is only a leftover. One with a cue the new row lacks is kept, so nothing is lost.
    [[old path, the new file's path]]: the new row takes the old one's playlist places, rating and colour."""
    root = nfc(os.path.join(src, ""))
    live = {nfc(r) for r in rels}
    by_stem = {}
    for r in live:
        by_stem.setdefault(stem(r), []).append(r)
    moves = {nfc(k): nfc(v) for k, v in moves.items()}
    out = []
    for p, c in have.items():
        if not p.startswith(root) or os.path.exists(p):
            continue
        rel, seen = p[len(root):], set()
        while rel in moves and rel not in seen and rel not in live:
            seen.add(rel)
            rel = moves[rel]
        twin = rel if rel in live else ""
        if not twin:
            same = [r for r in by_stem.get(stem(p[len(root):]), []) if r != p[len(root):]]
            twin = same[0] if len(same) == 1 else ""
        t = have.get(nfc(os.path.join(src, twin))) if twin else None
        if t is None or t is c or not os.path.exists(nfc(os.path.join(src, twin))):
            continue
        theirs = [(int(q.Kind or 0), int(q.InMsec or 0)) for q in t.Cues]
        if all(any(k == kind and abs(ms - at) <= 100 for k, ms in theirs) for kind, at in
               ((int(q.Kind or 0), int(q.InMsec or 0)) for q in c.Cues)):
            out.append([p, nfc(os.path.join(src, twin))])  # (the new row takes its playlist places, rekordbox.py)
    return sorted(out)


def usb(job):
    """{rel: [artist, title]} from the USB's own rekordbox library; None when it has none. Read from a copy."""
    stick = job["usb"].rstrip("/")
    db_file = os.path.join(stick, "PIONEER", "rekordbox", "exportLibrary.db")
    if not os.path.isfile(db_file):
        return None
    from sqlalchemy import text
    tmp = tempfile.mkdtemp(prefix="crate-names-")
    try:
        for end in ("", "-wal", "-shm"):
            if os.path.isfile(db_file + end):
                shutil.copy2(db_file + end, os.path.join(tmp, "exportLibrary.db" + end))
        lib = rekordbox_usb.opened(os.path.join(tmp, "exportLibrary.db"))
        try:
            rows = {nfc(p): [a or "", t or ""] for p, t, a in lib.session.execute(text(
                "SELECT c.path, c.title, ar.name FROM content c "
                "LEFT JOIN artist ar ON ar.artist_id = c.artist_id_artist")) if p}
        finally:
            lib.close() if hasattr(lib, "close") else None
        music, out = place.web(stick), {}
        for s in job["songs"]:
            p = nfc(rekordbox_usb.device(s.get("at") or s["rel"], music))
            if p in rows:
                out[s["rel"]] = rows[p]
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    job = json.load(sys.stdin)
    if "--usb" in sys.argv:
        print(json.dumps(usb(job)))
    else:
        print(json.dumps(mac(job, os.environ.get("REKORDBOX_DB") or None)))
