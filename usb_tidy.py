#!/usr/bin/env python3
"""Keeps the USB's copy of the music folder in step with the Mac's, so it holds each song once and the very file
the decks' libraries were made from (usb.sh itself only ever adds):

  a song you threw back on the page ("Wrong or bad file": usb-thrown.tsv) leaves the USB as well. Its copy there
    (the same place, the same size) goes to the USB's own Trash, never deleted;
  Soulseek files that moved out of their old "From Soulseek" folder (soulseek-moved.tsv) move the same way on the
    USB, so they are not copied onto it a second time;
  a USB that already had songs on it (filled by another Mac's Crate, or half-filled by hand): a file there with a
    song's name but not its size is another download of it, so it is swapped for the library's file (the tempo,
    beat grid and waveform in the decks' libraries were made from that one); and the same song as another kind of
    file (name.mp3 beside name.flac) that isn't in the library is a double, and goes. Both to the USB's Trash.
    Songs on the USB that aren't in this library at all are someone's own, and are left alone;
  a song whose cover or details were filled in on the Mac since it was copied (details-changed.tsv, kept by
    details.py): the USB's copy is the older file, so it is swapped for the library's the same way;
  a song whose file was swapped on the Mac since it was copied (a good copy for one that didn't play through, a
    better copy, the same name kept): the USB's copy is the older file even at the very same size (older()), so it is
    swapped too. Serato's cues and grid in the old copy's tag go into the new one (carry()); every other deck keeps
    them in its own library, by the file's place, which stays.

  usb_tidy.py DIR SRC DEST    DIR: the app folder; SRC: the music folder on the Mac; DEST: its copy on the USB

Only files inside DEST are ever touched; anything else on the USB is left alone. Run by usb.sh before it copies, and
by dj.py before it writes the decks' libraries. Standard library only."""
import filecmp, os, shutil, sys, time, unicodedata

import usbcopy  # which files on the USB The Crate put there itself: only those are ever swapped, moved or taken off

OLD, MOVED, THROWN = "From Soulseek", "soulseek-moved.tsv", "usb-thrown.tsv"  # as soulseek.py names them
FILLED = "details-changed.tsv"  # songs whose tags details.py changed: their copy on the USB is the older file
MOVES = "dj-moved.tsv"  # a song's file that moved inside the music folder (dj.py notes each): where it was, where it is
CHECKED = "safety-ok.tsv"  # the files that passed the safety check (safety.py): the only ones usb.sh copies
AUDIO = (".wav", ".flac", ".aif", ".aiff", ".mp3", ".m4a", ".ogg", ".opus", ".alac", ".aac")


def rows(d, name):
    try:
        with open(os.path.join(d, name), errors="replace") as f:
            return [p for p in (l.rstrip("\n").split("\t") for l in f) if len(p) == 2 and all(p)]
    except OSError:
        return []


def inside(folder, path):
    """path as it sits inside folder ("" when it isn't in there)."""
    rel = os.path.relpath(os.path.normpath(path), os.path.normpath(folder))
    return "" if rel == "." or rel.startswith("..") or os.path.isabs(rel) else rel


def size(p):
    try:
        return os.path.getsize(p) if os.path.isfile(p) else -1
    except OSError:
        return -1


def rename(a, b):
    """os.rename for a file on the USB. macOS's FAT32 and exFAT driver lists a name with an accent (INÉZ) in its
    decomposed spelling, then can't find it by that spelling when asked to move it: tried again by the composed
    spelling, which it can."""
    try:
        os.rename(a, b)
    except FileNotFoundError:
        c = unicodedata.normalize("NFC", a)
        if c == a or not os.path.lexists(c):
            raise
        os.rename(c, b)


def shadow(p):
    """The "._name" file macOS keeps beside a file on a USB that isn't Mac-formatted: it goes where its file goes."""
    return os.path.join(os.path.dirname(p), "._" + os.path.basename(p))


def bins(dest):
    """The two places trash() puts things: the USB's own Trash, and a folder of its own on the USB."""
    root = os.path.abspath(dest)
    while not os.path.ismount(root) and os.path.dirname(root) != root:
        root = os.path.dirname(root)
    if root == os.path.dirname(root):  # (not on a drive of its own: a test, or a folder picked by hand)
        root = os.path.dirname(os.path.abspath(dest))
    return os.path.join(root, ".Trashes", str(os.getuid())), os.path.join(root, "Thrown back by The Crate")


def trash(dest, p, d=None):
    """Into the USB's own Trash (what Finder shows as the Trash while the USB is in), or a folder of its own on the
    USB when that can't be made. Returns where it went, or "" when it couldn't be moved. d: the app folder, where
    usbcopy.py notes that The Crate took it off (so a deck's row for it may go too)."""
    name, ext = os.path.splitext(os.path.basename(p))
    for folder in bins(dest):
        try:
            os.makedirs(folder, exist_ok=True)
            to = os.path.join(folder, os.path.basename(p))
            n = 1
            while os.path.exists(to):  # (never over one already there)
                to = os.path.join(folder, f"{name} {time.strftime('%Y-%m-%d %H%M%S')}{f' {n}' if n > 1 else ''}{ext}")
                n += 1
            shutil.move(p, to)
            if os.path.isfile(shadow(p)):
                shutil.move(shadow(p), shadow(to))
            usbcopy.trashed(d, dest, p)
            return to
        except OSError:
            continue
    return ""


def checked(d, src):
    """The songs usb.sh copies: each file in the music folder that passed the safety check, as it sits in there."""
    try:
        with open(os.path.join(d, CHECKED), errors="replace") as f:
            rels = [l.rstrip("\n").split("\t")[0] for l in f]
    except OSError:
        return []
    import swap  # (a copy waiting for his "Use it anyway" stays as it came, off the USB, until his word)
    held = swap.pending(d)
    return [r for r in dict.fromkeys(rels) if r and not os.path.isabs(r) and ".." not in r.split(os.sep)
            and r.lower().endswith(AUDIO) and r not in held and size(os.path.join(src, r)) > 0]


SIGNS = {"\\": "＼", ":": "：", "*": "＊", "?": "？", '"': "＂", "<": "＜", ">": "＞", "|": "｜"}
LOOK = str.maketrans(SIGNS)  # a sign a USB can't hold, and the look-alike usbsafe.py gives it: one name


def same(a, b):
    """Two names for one thing, however the drive spells its letters (accents, capitals, ":" or "：")."""
    return unicodedata.normalize("NFC", a).lower().translate(LOOK) == \
        unicodedata.normalize("NFC", b).lower().translate(LOOK)


def older(d, dest, mine, p, changed=False, data=None):
    """Is the USB's copy p an older file than the library's (mine), even at the very same size? By the copy record
    (usbcopy.py): the Mac's file changed since this copy was made from it. With no record of that (a copy from
    before it was kept): another size, or the Mac's file is the newer and its bytes differ (a copy whose Serato tag
    The Crate wrote keeps its size and is the newer: seratoswap.py). changed: its tags were filled in on the Mac."""
    (a, at), (b, bt) = usbcopy.stat(mine), usbcopy.stat(p)
    if a < 0 or b < 0:
        return False
    e = usbcopy.entry(data if data is not None else usbcopy.load(d), dest).get("files", {}).get(
        usbcopy.inside(dest, p)) if d else None
    was = e.get("mac") if e and usbcopy.matches(e, p) else None
    if was and not changed:
        if a == was[0] and abs(at - was[1]) <= usbcopy.SLACK:
            return False  # (the Mac's file is the one this was copied from)
        if a == b and alike(mine, p):  # (only its time moved on: the record catches up, nothing copied)
            usbcopy.put(d, dest, p, e["rel"], mac=mine)
            return False
        return True
    if a != b:
        return True
    return (changed or at > bt + usbcopy.SLACK) and not alike(mine, p)


def before(d, dest, p, mine, data=None):
    """Is the file at p, at the place The Crate copies the Mac's song mine and with no record there, The Crate's own
    copy from before the record was kept, left behind when the Mac's file was swapped (the same name kept)? The very
    size of the Mac's file, which is the newer. One he put there by hand is another size; a place the record says is
    another file stays his."""
    (a, at), (b, bt) = usbcopy.stat(mine), usbcopy.stat(p)
    return a >= 0 and a == b and at > bt + usbcopy.SLACK and not usbcopy.known(d, dest, p, data)


def alike(a, b):
    try:
        return filecmp.cmp(a, b, shallow=False)
    except OSError:
        return True  # (unreadable now: nothing swapped, looked at again next run)


SERATO = b"Serato "  # (Serato's own frames in a song's tag: "Serato Markers2", "Serato BeatGrid", ...)


def serato_in(p):
    """Does the file hold anything of Serato's (cues, loops, grid, overview)? Its tag is at the start of an MP3, and
    may be at the end of an AIFF or WAV."""
    try:
        with open(p, "rb") as f:
            head = f.read(1 << 21)
            f.seek(max(0, os.path.getsize(p) - (1 << 21)))
            return SERATO in head or SERATO in f.read()
    except OSError:
        return False


def analyser():
    """The analyser's Python (it has mutagen), or "" when this Mac hasn't it."""
    return next((p for p in map(os.path.expanduser, ("~/.local/share/crate-dj/python/bin/python3",
                                                     "~/.local/share/crate-dj/venv/bin/python")) if os.path.exists(p)), "")


def carry(old, new):
    """Serato's cues, loops and grid from the old copy's tag into the new one (serato.carry; it needs mutagen: in
    the analyser's Python when this one hasn't it). None: there was nothing; True: carried; False: they couldn't."""
    if not serato_in(old):
        return None
    try:
        import serato
        try:
            serato.carry(old, new)
            return True
        except ImportError:
            pass
    except Exception:
        return False
    py = analyser()
    if not py:
        return False
    import subprocess
    try:
        return subprocess.run([py, os.path.join(os.path.dirname(os.path.abspath(__file__)), "serato.py"), "carry",
                               old, new], capture_output=True, timeout=120).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def swap(dest, src_file, p, d=None, rel=None, keep=True):
    """The library's file in place of the one at p (which goes to the USB's Trash). Copied beside it first, so a
    copy that fails (a full USB) leaves what was there. Serato's cues and grid in the old copy's tag go along
    (carry()); keep: when they can't, the old copy stays (tried again next run)."""
    tmp = os.path.join(os.path.dirname(p), ".crate-" + os.path.basename(p))
    try:
        shutil.copy2(src_file, tmp)
        if size(tmp) != size(src_file) or carry(p, tmp) is False and keep or not trash(dest, p):
            raise OSError("not swapped")
        os.rename(tmp, p)
        if rel:
            usbcopy.put(d, dest, p, rel, mac=src_file)
        return True
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def doubles(src, dest, rels, changed=(), d=None):
    """rels: the library's songs (checked()); changed: the ones whose tags changed since they were copied (their
    copy can be the same size and still the older file). Returns (files swapped for the library's own, doubles taken
    off, ones that couldn't be). d: the app folder: then only a file The Crate put there itself (usbcopy.py) is
    swapped or taken off; a file of his own under a song's name, or a song he keeps as another kind of file, stays."""
    import layout  # (it uses this module too)
    swapped = off = stuck = 0
    spots = layout.where(dest)  # where each song sits when the USB is laid out in folders (layout.py)
    names, stems = {layout.cf(os.path.basename(r)) for r in rels}, {}
    for found in spots.values():
        for at, f in found:
            if at:
                stems.setdefault(layout.cf(os.path.splitext(f)[0]), []).append((at, f))
    folders = {}  # each folder on the USB, listed once
    def listed(folder):
        if folder not in folders:
            try:
                found = os.listdir(os.path.join(dest, folder))
            except OSError:
                found = []
            for f in found:
                if f.startswith(".crate-"):  # a swap that was cut short left its half-made copy
                    try:
                        os.remove(os.path.join(dest, folder, f))
                    except OSError:
                        pass
            folders[folder] = [f for f in found if not f.startswith(".")]
        return folders[folder]
    data = usbcopy.load(d) if d else None
    ours = lambda p: usbcopy.mine(d, dest, p, data)
    for rel in rels:
        mine, p = os.path.join(src, rel), os.path.join(dest, layout.spot(spots, rel))
        if size(p) >= 0 and size(mine) >= 0 and (ours(p) or before(d, dest, p, mine, data)) and \
                older(d, dest, mine, p, rel in changed, data):
            if swap(dest, mine, p, d, rel):
                swapped += 1
            else:
                stuck += 1
        folder, name = os.path.split(rel)
        stem = os.path.splitext(name)[0]
        for at in dict.fromkeys((folder, OLD)):
            for f in list(listed(at)):
                other, ext = os.path.splitext(f)
                if ext.lower() in AUDIO and same(other, stem) and not same(f, name) and \
                        size(os.path.join(src, at, f)) < 0 and size(os.path.join(dest, at, f)) >= 0 and \
                        ours(os.path.join(dest, at, f)):
                    if trash(dest, os.path.join(dest, at, f), d):
                        off += 1
                    else:
                        stuck += 1
                    listed(at).remove(f)
        for at, f in list(stems.get(layout.cf(stem), [])):  # the same, in the layout's folders
            if not same(f, name) and layout.cf(f) not in names and size(os.path.join(dest, at, f)) >= 0 and \
                    ours(os.path.join(dest, at, f)):
                if trash(dest, os.path.join(dest, at, f), d):
                    off += 1
                else:
                    stuck += 1
                stems[layout.cf(stem)].remove((at, f))
    return swapped, off, stuck


def another(src, rel, at, base):
    """Is the USB's place `at` (looked at for the thrown-back song rel) another library song's own copy? A place is
    looked at by the song's file name too (where it was copied flat, or filed into a layout folder), and the same
    song twice (twins.py) leaves a twin of that very name and size elsewhere on the Mac: the twin that stays keeps
    its copy. Only a top-level song is copied flat or filed by its name (layout.spot)."""
    if at == rel:
        return False
    mac = at if os.path.dirname(at) == OLD else base
    return mac != rel and size(os.path.join(src, mac)) >= 0


def tidy(d, src, dest):
    """Returns (thrown-back songs taken off the USB, songs moved in with the rest, ones that couldn't be moved,
    files swapped for the library's own, doubles taken off)."""
    import layout  # (it uses this module too)
    off = moved = stuck = 0
    if not os.path.isdir(dest):
        return 0, 0, 0, 0, 0
    spots = layout.where(dest)
    for was, now in rows(d, MOVED):
        a, b = inside(src, was), inside(src, now)
        if not a or not b or size(os.path.join(dest, a)) < 0:
            continue
        pa, pb = os.path.join(dest, a), os.path.join(dest, b)
        try:
            if not os.path.exists(pb):
                os.makedirs(os.path.dirname(pb), exist_ok=True)
                rename(pa, pb)
                if os.path.isfile(shadow(pa)):
                    rename(shadow(pa), shadow(pb))
                usbcopy.moved(d, dest, pa, pb, b)
                moved += 1
            elif size(pb) == size(pa) and not trash(dest, pa, d):  # there twice: one is enough
                stuck += 1
        except OSError:
            stuck += 1
    for a, b in rows(d, MOVES):  # moved inside the music folder on the Mac: the same move here, not a second copy
        if os.path.isabs(a) or os.path.isabs(b) or ".." in (a + os.sep + b).split(os.sep) or \
                os.path.lexists(os.path.join(src, a)):
            continue
        if size(os.path.join(src, b)) < 0:  # converted since (its FLAC an AIFF now): the move goes to that one
            stem = os.path.splitext(b)[0]
            b = next((stem + e for e in AUDIO if size(os.path.join(src, stem + e)) >= 0), "")
            if not b:
                continue
        pa = os.path.join(dest, layout.spot(spots, a))
        if size(pa) < 0:  # converted before it moved (the USB still has its FLAC): the move takes that one
            stem = os.path.splitext(a)[0]
            pa = next((p for p in (os.path.join(dest, layout.spot(spots, stem + e)) for e in AUDIO) if size(p) >= 0), pa)
        pb = os.path.join(dest, os.path.splitext(b)[0] + os.path.splitext(pa)[1])  # (the USB's file keeps its own kind)
        if size(pa) < 0 or os.path.lexists(pb):
            continue
        try:
            os.makedirs(os.path.dirname(pb), exist_ok=True)
            rename(pa, pb)
            if os.path.isfile(shadow(pa)):
                rename(shadow(pa), shadow(pb))
            usbcopy.moved(d, dest, pa, pb, b)
            moved += 1
        except OSError:
            stuck += 1
    for path, n in rows(d, THROWN):
        rel = inside(src, path)
        if not rel or not n.isdigit() or size(path) == int(n):  # (back on the Mac: you brought that file back)
            continue
        base = os.path.basename(rel)
        filed = [os.path.join(f, n) for f, n in spots.get(layout.cf(base), []) if f]  # in one of the layout's folders
        for at in dict.fromkeys((rel, base, os.path.join(OLD, base), *filed)):  # where it was, or where it moved to
            p = os.path.join(dest, at)
            if size(p) == int(n) and not another(src, rel, at, base):
                if trash(dest, p, d):
                    off += 1
                else:
                    stuck += 1
    import removed  # a song you took off the USB on the page (Remove from USB): its copy goes, the Mac keeps it
    for r in removed.load(d):
        if r["where"] != "usb" or not str(r.get("size", "")).isdigit():
            continue
        rel = inside(src, os.path.join(src, r["rel"]))
        if not rel:
            continue
        base = os.path.basename(rel)
        filed = [os.path.join(f, n) for f, n in spots.get(layout.cf(base), []) if f]
        for at in dict.fromkeys((rel, base, *filed)):
            p = os.path.join(dest, at)
            if size(p) == int(r["size"]) and not another(src, rel, at, base):
                if trash(dest, p, d):
                    off += 1
                else:
                    stuck += 1
    changed = {rel for rel, _ in rows(d, FILLED)}
    rels = checked(d, src)
    spots = layout.where(dest)
    usbcopy.seed(d, dest, src, {r: layout.spot(spots, r) for r in rels if r not in changed})  # (copies from before
    # the record was kept: only a file with the Mac file's very size and time, where The Crate put it)
    swapped, twice, more = doubles(src, dest, rels, changed, d)
    if changed and not more:  # every copy on this USB is the library's file now: only newer notes stay
        keep = [r for r in rows(d, FILLED) if r[0] not in changed]
        try:
            with open(os.path.join(d, FILLED), "w") as f:
                f.writelines("\t".join(r) + "\n" for r in keep)
        except OSError:
            pass
    old = os.path.join(dest, OLD)
    try:  # the old folder goes once nothing of anyone's is left in it
        left = os.listdir(old)
        if all(f in (".DS_Store", "._.DS_Store") for f in left):
            for f in left:
                os.remove(os.path.join(old, f))
            os.rmdir(old)
    except OSError:
        pass
    return off, moved, stuck + more, swapped, twice


def say(off, moved, stuck, swapped=0, twice=0):
    s = lambda n: "" if n == 1 else "s"
    parts = ([f"{off} song{s(off)} you threw back or removed taken off it (in the USB's Trash)"] if off else []) + \
            ([f"{moved} song{s(moved)} moved or renamed to match the Mac"] if moved else []) + \
            ([f"{swapped} file{s(swapped)} that {'was' if swapped == 1 else 'were'} another download of a song "
              "swapped for your library's (the old one is in the USB's Trash)"] if swapped else []) + \
            ([f"{twice} double{s(twice)} taken off it (a song that was on it twice; in the USB's Trash)"]
             if twice else []) + \
            ([f"PROBLEM: {stuck} file{s(stuck)} couldn't be moved (is the USB locked or full?)"] if stuck else [])
    return "; ".join(parts)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    said = say(*tidy(*sys.argv[1:4]))
    if said:
        print(f"{time.strftime('%F %R')}  USB: {said}")
