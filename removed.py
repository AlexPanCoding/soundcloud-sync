"""Remove from USB, Remove from Mac and Delete everywhere: the Library Manager's ⋯ menu and its ticked-songs bar.

removed.json, one row per song taken off somewhere: {"id": the press it came from (one Undo each), "rel": its place
in the music folder, "where": "usb" | "mac" | "all", "trash": where its Mac file went in the Trash, "size", "link",
"name", "when"}.
- usb: the Mac keeps it. usb.sh never copies it again (filter), and usb_tidy takes the USB's copy to the USB's own Trash
  (off_usb). Undo: the next copy puts it back.
- mac: its file goes to the Trash and on the never-get list (ignore.py), and out of rekordbox on this Mac (dj.forget,
  once rekordbox is closed); the USB keeps its copy and its decks' rows, untouched. On a song already off the USB it
  is "all". Undo: back from the Trash, and into rekordbox on this Mac again at the next run.
- all: both, and out of rekordbox on this Mac too (dj.forget, once rekordbox is closed). Undo: back from the Trash;
  the USB gets it again at the next copy.
Standard library only. The moving itself is app.py's (remove()); this file keeps the record."""
import json, os, sys, time, unicodedata

FILE = "removed.json"
WHERE = ("usb", "mac", "all")


def load(d):
    try:
        with open(os.path.join(d, FILE)) as f:
            rows = json.load(f)
        return [r for r in rows if isinstance(r, dict) and r.get("rel") and r.get("where") in ("usb", "mac", "all")]
    except (OSError, ValueError):
        return []


def save(d, rows):
    p = os.path.join(d, FILE)
    with open(p + ".tmp", "w") as f:
        json.dump(rows, f, indent=1, ensure_ascii=False)
    os.replace(p + ".tmp", p)


def nfc(s):
    return unicodedata.normalize("NFC", s)


def batch():
    """A new press's id: one Undo takes back everything it did."""
    return time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"


def add(d, rows):
    """New rows in; an older row for the same song gives way (the newest press says where it is)."""
    new = {nfc(r["rel"]) for r in rows}
    save(d, [r for r in load(d) if nfc(r["rel"]) not in new] + rows)


def off_usb(d):
    """The songs kept off the USB: Remove from USB."""
    return {nfc(r["rel"]) for r in load(d) if r["where"] == "usb"}


def usb_only(d):
    """Songs taken off the Mac but left on the USB: Remove from Mac."""
    return [r for r in load(d) if r["where"] == "mac"]


def kept(d):
    """The decks on the USB keep listing a song removed from the Mac only (Remove from Mac): its details as the
    library had them when it left, marked kept."""
    out = []
    for r in usb_only(d):
        s = r.get("song")
        if isinstance(s, dict) and s.get("rel") == r["rel"]:
            out.append({**s, "kept": True})
    return out


def take(d, ident):
    """The rows of one press (its id), or one song's row ("rel:" + its place), out of the record; returns them."""
    rows = load(d)
    hit = [r for r in rows if r.get("id") == ident or "rel:" + nfc(r["rel"]) == nfc(ident)]
    if hit:
        save(d, [r for r in rows if r not in hit])
    return hit


def follow(d, src):
    """A song kept off the USB whose file was renamed or converted since (aiff.py and mp3.py note it in
    dj-converted.tsv, a move or a USB-safe name in dj-moved.tsv): its record follows it, so the new file stays off."""
    step = {}
    for name in ("dj-converted.tsv", "dj-moved.tsv"):
        try:
            with open(os.path.join(d, name), errors="replace") as f:
                for line in f:
                    p = line.rstrip("\n").split("\t")
                    if len(p) >= 2 and p[0] and p[1]:
                        step[nfc(p[0])] = nfc(p[1])
        except OSError:
            pass
    rows, changed = load(d), False
    for r in rows:
        if r["where"] != "usb" or os.path.lexists(os.path.join(src, r["rel"])):
            continue
        at, seen = nfc(r["rel"]), set()
        while at in step and at not in seen:
            seen.add(at)
            at = step[at]
            if os.path.isfile(os.path.join(src, at)):
                r["rel"], changed = at, True
                break
    if changed:
        save(d, rows)


def filter_list(d, lines, src=""):
    """usb.sh's copy list ("./rel" lines) without the songs kept off the USB."""
    if src:
        follow(d, src)
    import swap  # (and a copy waiting for his "Use it anyway": not on the USB beside the song it would replace)
    off = off_usb(d) | {nfc(r) for r in swap.pending(d)}
    return [l for l in lines if nfc(l.rstrip("\n")[2:] if l.startswith("./") else l.rstrip("\n")) not in off]


if __name__ == "__main__":
    if sys.argv[1:2] == ["filter"]:
        sys.stdout.writelines(filter_list(sys.argv[2], sys.stdin.readlines(), (sys.argv[3:4] or [""])[0]))
    else:
        sys.exit("removed.py filter DIR [MUSIC] <list")
