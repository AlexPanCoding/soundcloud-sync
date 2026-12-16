"""Skipped songs and their Undo: the main page's Skipped tab, the toast after "Don't get this song" or "Wrong or bad
file", and Restore in Options on /dj all come here (app.unskip).

  listing()  every song on the never-get list (ignore.py) and every file you threw back (soulseek-wrong.tsv, "you"),
             newest first. Ids: "ig:<ignore.ident>" and "tb:<when>:<bytes>".
  unignore() off the never-get list; its file back from the Trash when it went there (ignore.add's "trash") and its
             place is free, else its line back on the to-get list (the one ignore.add kept, or a plain one), so it is
             looked for again at once. Never when the song is already got.
  unthrow()  the throw-back's ban goes (soulseek-wrong.tsv: that file and that person may be taken again, and the
             30-day rest is lifted); the file comes back from the Trash with its records as they were (soulseek.tsv,
             free.tsv, free-tried.txt, blocked-originals.txt, off the to-get list) while the song is still to get
             and its place is free (or it was put back by hand); else it stays on the to-get list (or better.tsv)
             to be looked for again. A song got since, or no longer on either list, is left as it is: never two copies.

Each returns (error line or None, what happened: "back" (the file is back), "again" (to be looked for), "done"),
plus, for unignore, the file put back. Writes under the to-get list's lock; never deletes anything. Standard library
only."""
import json
import os
import shutil
import time

import ignore
import soulseek


def _lines(d, name):
    try:
        with open(os.path.join(d, name), errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return []


def _write(d, name, lines):
    p = os.path.join(d, name)
    with open(p + ".tmp", "w") as f:
        f.write("".join(l + "\n" for l in lines))
    os.replace(p + ".tmp", p)


def _drop(d, name, gone):
    """Takes the lines in gone off a file (the first of each only)."""
    lines, gone = _lines(d, name), list(gone)
    keep = []
    for l in lines:
        if l in gone:
            gone.remove(l)
        else:
            keep.append(l)
    if len(keep) != len(lines):
        _write(d, name, keep)


def _to_get(d):
    """link -> name of every song on the to-get list."""
    return {p[1]: p[0] for p in (l.split("\t") for l in _lines(d, "to-buy.tsv")) if len(p) > 1 and p[1]}


def _listing(d):
    """link -> "<extractor> <id>" (folded) of every track in the sync's last SoundCloud listing (.listing)."""
    out = {}
    for l in _lines(d, ".listing"):
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("webpage_url"):
            out[r["webpage_url"]] = f"{r.get('extractor_key', '')} {r.get('id', '')}".lower()
    return out


def _got(d, link):
    """The song is here already: from Soulseek, a free download or the Downloads pickup, found in the folder, or the
    artist's own file the sync downloaded (archive.txt)."""
    if not link:
        return False
    if any(r[0] == link and os.path.exists(r[2]) for name in ("soulseek.tsv", "free.tsv", "library.tsv")
           for r in soulseek.rows_of(d, name, 3)):
        return True
    key = _listing(d).get(link)
    return bool(key) and key in {" ".join(l.split()).lower() for l in _lines(d, "archive.txt")}


def _gone(d, link):
    """A SoundCloud song no longer on the playlist (the sync's last listing doesn't have it): never put back on."""
    seen = _listing(d)
    return bool(seen) and "soundcloud.com/" in str(link) and link not in seen


def _better(d):
    """Links of the better copies being looked for (better.tsv, app.better_back)."""
    return {p[1] for p in (l.split("\t") for l in _lines(d, soulseek.BETTER)) if len(p) > 1 and p[1]}


def _names(d):
    out = {}
    for name in ("library.tsv", "free.tsv", "soulseek.tsv"):
        out.update({r[0]: r[1] for r in soulseek.rows_of(d, name, 3) if r[0] and r[1]})
    out.update(_to_get(d))
    return out


def _slug(link):
    tail = str(link or "").rstrip("/").rsplit("/", 1)[-1].split("?")[0]
    return tail.replace("-", " ").strip() if tail and "." not in tail else ""


def _secs(when):
    try:
        return int(time.mktime(time.strptime(str(when), "%Y-%m-%d %H:%M")))
    except (ValueError, OverflowError):
        return 0


def listing(d, out, n=None):
    """[{id, kind: "skip" | "thrown", name, link, file (inside the music folder, a throw-back's), when (epoch)}]."""
    rows = [{"id": "ig:" + ignore.ident(r), "kind": "skip", "name": r.get("name") or _slug(r.get("link")) or r.get("link", ""),
             "link": r.get("link", ""), "file": "", "when": _secs(r.get("when"))} for r in ignore.load(d)]
    wrong = [w for w in soulseek.load_wrong(d) if w[5] == "you"]
    if wrong:
        notes = {(str(t.get("when")), str(t.get("size"))): t for t in soulseek.thrown(d)}
        names, root = _names(d), os.path.realpath(out) + os.sep
        for link, when, size, *_ in wrong:
            t = notes.get((when, size), {})
            was = str(t.get("was", ""))
            rows.append({"id": f"tb:{when}:{size}", "kind": "thrown", "link": link,
                         "name": t.get("name") or names.get(link) or _slug(link)
                         or os.path.splitext(os.path.basename(was))[0] or "A song",
                         "file": os.path.relpath(was, out) if os.path.realpath(was).startswith(root) else "",
                         "when": int(when)})
    rows.sort(key=lambda r: -r["when"])
    return rows[:n]


def _back_on_list(d, link, name, line=""):
    """The song on the to-get list again (its old line when kept), unless it's there, got, or never to get."""
    if not link or link in _to_get(d) or _got(d, link) or _gone(d, link) or ignore.Ignored(d).has(link, name):
        return False
    if not line or line.split("\t")[1:2] != [link]:
        secs = soulseek.lengths(d).get(link)
        line = f"{name}\t{link}\t\t{round(secs) if secs else ''}"
    _write(d, "to-buy.tsv", _lines(d, "to-buy.tsv") + [line])
    return True


def _put_back(trash, was, out):
    """The file from the Trash to where it was; False when it's gone from the Trash or its place is taken."""
    root = os.path.realpath(out) + os.sep
    if not (trash and was and os.path.isfile(trash)) or os.path.lexists(was) or not os.path.realpath(was).startswith(root):
        return False
    try:
        os.makedirs(os.path.dirname(was), exist_ok=True)
        shutil.move(trash, was)
        return True
    except OSError:
        return False


def unignore(d, out, k):
    """Undo of "Don't get this song" (k: ignore.ident). (error or None, how, the file put back or "")."""
    row = next((r for r in ignore.load(d) if ignore.ident(r) == k), None)
    if not row or not ignore.remove(d, k):
        return "That's already undone.", "", ""
    link, name = row.get("link", ""), row.get("name", "")
    with soulseek.locked(d):
        was = os.path.join(out, row["file"]) if row.get("file") else ""
        if was and os.path.lexists(was):  # put back from the Trash by hand, or a copy came meanwhile: it's here
            return None, "done", ""
        if not _got(d, link) and _put_back(row.get("trash", ""), was, out):
            try:
                size = os.path.getsize(was)
            except OSError:
                size = -1
            _drop(d, soulseek.USB_THROWN, [f"{was}\t{size}"])  # its USB copy stays (or comes back at the next copy)
            return None, "back", was
        return None, "again" if _back_on_list(d, link, name, row.get("line", "")) or link in _to_get(d) else "done", ""


def unthrow(d, out, ident):
    """Undo of "Wrong or bad file" (ident: "tb:<when>:<bytes>"). (error or None, how)."""
    try:
        _, when, size = str(ident).split(":")
    except ValueError:
        return "Which song?", ""
    with soulseek.locked(d):
        raw = _lines(d, soulseek.WRONG)
        hit = next((l for l in raw if l.split("\t")[1:3] == [when, size] and l.split("\t")[5:6] == ["you"]), None)
        if hit is None:
            return "That's already undone.", ""
        link = hit.split("\t")[0]
        notes = soulseek.thrown(d)
        t = next((x for x in notes if [str(x.get("when")), str(x.get("size"))] == [when, size]), {})
        _drop(d, soulseek.WRONG, [hit])  # no ban: that file and that person may be taken again
        names, better, was = _to_get(d), _better(d), str(t.get("was", ""))
        wanted = not link or link in names or link in better  # off both lists: got since, or off the playlist
        how = "done"
        by_hand = bool(was) and os.path.isfile(was) and str(os.path.getsize(was)) == size  # Put Back in the Finder
        if wanted and not _got(d, link) and (by_hand or _put_back(t.get("trash", ""), was, out)):
            how = "back"
            if link:
                _write(d, "to-buy.tsv", [l for l in _lines(d, "to-buy.tsv") if l.split("\t")[1:2] != [link]])
                if link in better:
                    _write(d, soulseek.BETTER, [l for l in _lines(d, soulseek.BETTER) if l.split("\t")[1:2] != [link]])
            if t.get("got"):
                soulseek.save_got(d, soulseek.load_got(d) + [[str(x) for x in t["got"]]])
            if t.get("free"):
                _write(d, "free.tsv", _lines(d, "free.tsv") + ["\t".join(str(x) for x in t["free"])])
            if t.get("tried"):
                _drop(d, "free-tried.txt", t["tried"])
            if t.get("blocked"):
                _drop(d, "blocked-originals.txt", t["blocked"])
            _drop(d, soulseek.USB_THROWN, [f"{was}\t{size}"])
        elif link and wanted:
            how = "again"  # still on the to-get list (or better.tsv): looked for again, that file now allowed
        if t:
            soulseek.dump(d, soulseek.THROWN, [x for x in notes if x is not t])
        return None, how
