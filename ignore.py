#!/usr/bin/env python3
"""Songs never to get: "Don't get this song" on the ⋯ menu (both pages). Kept in ignored.json in the app's folder,
by the song's own link (SoundCloud, Spotify, Apple Music) and, for a file no link was found for, by its name.

Everything that fetches or lists a song asks here first: the sync's yt-dlp pass (a match filter, so the artist's
original is never downloaded), the to-get list (tobuy.py, playlists.py, liked.py add, soulseek.bad), Soulseek
(soulseek.to_get) and the free downloads (they read the to-get list, which prune() keeps clean), a friend's USB
(friend.copy); the same song under another link is caught by its "artist - title" name (sweep(), each sync). Undo is in
Options on /dj (remove()). Standard library only.

Usage: ignore.py ytfilter DIR          prints yt-dlp's --match-filters value (nothing when the list is empty)
       ignore.py prune DIR             takes ignored songs off to-buy.tsv and better.tsv
       ignore.py sweep DIR MUSIC       an ignored song that came in under another link: to the Trash
       ignore.py add DIR LINK [NAME]   ignores a song by its link
"""
import fcntl, json, os, re, sys, time, unicodedata, urllib.parse

FILE = "ignored.json"


def key(link):
    """One spelling per song: "soundcloud.com/artist/track", "open.spotify.com/track/<id>", "music.apple.com/...?i=<id>".
    No scheme, www. or m., query, #part or end slash; SoundCloud in lower case (its links are), Spotify's id as it is.
    "" for something that isn't a link."""
    s = str(link or "").strip()
    m = re.fullmatch(r"spotify:track:([A-Za-z0-9]+)", s)
    if m:
        return f"open.spotify.com/track/{m.group(1)}"
    u = urllib.parse.urlsplit(s if "://" in s else "https://" + s)
    host = (u.hostname or "").lower()
    host = re.sub(r"^(?:www|m)\.", "", host)
    if not host or "." not in host or u.scheme not in ("http", "https"):
        return ""
    path = re.sub(r"/+$", "", u.path)
    if host == "soundcloud.com":
        return f"{host}{path.lower()}"
    if host == "open.spotify.com":
        path = re.sub(r"^/intl-[a-z]{2}(?:-[a-z]{2})?(?=/)", "", path, flags=re.I)
        return f"{host}{path}"
    if host.endswith("music.apple.com"):  # a song on an album page is the album link plus ?i=<song id>
        i = urllib.parse.parse_qs(u.query).get("i")
        return f"music.apple.com{path}" + (f"?i={i[0]}" if i else "")
    return f"{host}{path}"


def fold(name):
    """A song's name for matching: no accents, case, punctuation or spaces (letters of every script kept)."""
    s = unicodedata.normalize("NFKD", str(name or "")).casefold()
    return re.sub(r"[\W_]+", "", s)


def load(d):
    """[{link, key, name, file, when}], oldest first."""
    try:
        with open(os.path.join(d, FILE)) as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and (r.get("key") or r.get("name"))] if isinstance(rows, list) else []


def save(d, rows):
    tmp = os.path.join(d, FILE + ".tmp")
    with open(tmp, "w") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(d, FILE))


class Ignored:
    """What's ignored, ready to ask: has(link, name)."""

    def __init__(self, d):
        rows = load(d)
        self.keys = {r["key"] for r in rows if r.get("key")}
        # by name too: the same song from another source (another upload, Spotify, Soulseek). A linked song only by
        # its "artist - title" (a bare title can be shared by two songs); a file no link was found for by its name.
        self.names = {fold(r["name"]) for r in rows if named(r)}

    def has(self, link="", name=""):
        k = key(link)
        return bool(k and k in self.keys) or bool(self.names and fold(name) and fold(name) in self.names)

    def __bool__(self):
        return bool(self.keys or self.names)


def named(r):
    """The name a row is known by beside its link: "artist - title" for a linked song, any name for one without."""
    name = str(r.get("name") or "")
    return bool(fold(name)) and (not r.get("key") or (" - " in name and all(fold(x) for x in name.split(" - ", 1))))


def sweep(d, out):
    """A song on the list that came in anyway under another link (a re-upload in a synced playlist, a friend's USB):
    its file goes to the Trash, if it arrived after the song went on the list. By its "artist - title" name only,
    the whole name. Returns the files moved."""
    import soulseek  # (it imports this file)
    when = {}
    for r in load(d):
        if named(r):
            try:
                t = time.mktime(time.strptime(r.get("when", ""), "%Y-%m-%d %H:%M"))
            except (ValueError, OverflowError):
                continue
            when[fold(r["name"])] = min(t, when.get(fold(r["name"]), t))
    moved = []
    if not when:
        return moved
    for top, dirs, files in os.walk(out):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x != "Quarantine"]
        for f in files:
            stem, ext = os.path.splitext(f)
            t = when.get(fold(stem))
            if t is None or f.startswith(".") or ext.lower() in (".part", ".ytdl", ".tmp"):
                continue
            p = os.path.join(top, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            if getattr(st, "st_birthtime", st.st_ctime) >= t and soulseek.trash(d, p, "ignored"):
                moved.append(p)
    return moved


def add(d, link="", name="", file="", trash=""):
    """Ignores a song. True when it is on the list now. Its line on the to-get list, and where its file went in the
    Trash, are kept for the Undo (skipped.py)."""
    k = key(link)
    if not k and not fold(name):
        return False
    with lock(d):
        rows = load(d)
        if any((k and r.get("key") == k) or (not k and not r.get("key") and fold(r.get("name")) == fold(name))
               for r in rows):
            return True
        row = {"link": str(link or "").strip(), "key": k, "name": str(name or "").strip(),
               "file": str(file or ""), "when": time.strftime("%F %R")}
        try:
            with open(os.path.join(d, "to-buy.tsv")) as f:
                cut = [(l.rstrip("\n").split("\t") + [""])[:2] + [l.rstrip("\n")] for l in f]
            line = [l for n, ln, l in cut if (key(ln) == k if k else fold(n) == fold(name))]
        except OSError:
            line = []
        if line:
            row["line"] = line[0]
        if trash:
            row["trash"] = str(trash)
        rows.append(row)
        save(d, rows)
    prune(d)
    return True


def remove(d, k):
    """Undo: the song (by its key, or its name when it had no link) may be fetched again from the next sync on."""
    with lock(d):
        rows = load(d)
        left = [r for r in rows if (r.get("key") or "name:" + fold(r.get("name"))) != k]
        if len(left) != len(rows):
            save(d, left)
        return len(left) != len(rows)


def ident(r):
    """The id the page's Undo sends back."""
    return r.get("key") or "name:" + fold(r.get("name"))


class lock:
    """The to-get list's own lock (soulseek.locked): one writer at a time."""

    def __init__(self, d):
        self.path = os.path.join(d, ".to-buy.lock")

    def __enter__(self):
        self.f = open(self.path, "a")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *a):
        self.f.close()


def prune(d, locked=False):
    """Takes ignored songs off the to-get list (to-buy.tsv) and the better-copy list (better.tsv). How many went."""
    ig = Ignored(d)
    if not ig:
        return 0
    gone = 0
    if not locked:
        with lock(d):
            return prune(d, True)
    for name in ("to-buy.tsv", "better.tsv"):
        p = os.path.join(d, name)
        try:
            with open(p) as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        row = lambda l: (l.split("\t") + ["", ""])[:2]  # name, link
        keep = [l for l in lines if not ig.has(row(l)[1], row(l)[0])]
        if len(keep) != len(lines):
            gone += len(lines) - len(keep)
            with open(p + ".tmp", "w") as f:
                f.write("".join(l + "\n" for l in keep))
            os.replace(p + ".tmp", p)
    return gone


def ytfilter(d):
    """yt-dlp's --match-filters value that skips every ignored SoundCloud track ("" when there's none)."""
    paths = sorted({k[len("soundcloud.com"):] for k in Ignored(d).keys if k.startswith("soundcloud.com/")})
    paths = [p for p in paths if p and not re.search(r"['\"\\\s&]", p)]
    if not paths:
        return ""
    alt = "|".join(re.escape(p) for p in paths)
    return f"webpage_url !~= '(?i)^https?://(?:www\\.|m\\.)?soundcloud\\.com(?:{alt})/?(?:[?#].*)?$'"


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["ytfilter"] and len(a) == 2:
        print(ytfilter(a[1]))
    elif a[:1] == ["prune"] and len(a) == 2:
        n = prune(a[1])
        if n:
            print(f"{n} ignored song(s) taken off the to-get list")
    elif a[:1] == ["sweep"] and len(a) == 3:
        for p in sweep(a[1], a[2]):
            print(f"not kept, you deleted it everywhere: {os.path.basename(p)}")
    elif a[:1] == ["add"] and len(a) in (3, 4):
        sys.exit(0 if add(a[1], a[2], a[3] if len(a) == 4 else "") else 1)
    else:
        sys.exit(__doc__)
