#!/usr/bin/env python3
"""Every SoundCloud track's own name, kept: the title and who uploaded it, exactly as SoundCloud shows them.

The playlist's details (.listing) are only read for the tracks still to get, so a track whose original is here, or
that left the playlist, would have no name on record. This keeps each one once seen (sc-names.json), and lists the
ones never seen, for the sync to ask SoundCloud once (.sc-more, the same JSON yt-dlp prints).

    python3 scnames.py DIR        merges .listing and .sc-more in, prints the links still without a name

Record in DIR: sc-names.json {link: {"id", "title", "uploader", "secs"}}; sc-asked.json {link: when asked}, so a
track SoundCloud no longer shows (taken down, made private) is asked again only after a week. Standard library only."""
import json, os, sys, time

FILE, MORE, ASKED, WEEK = "sc-names.json", ".sc-more", "sc-asked.json", 7 * 86400


def _read(d, name):
    try:
        with open(os.path.join(d, name), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def load(d):
    try:
        with open(os.path.join(d, FILE), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        got = {}
    return got if isinstance(got, dict) else {}


def save(d, rec):
    tmp = os.path.join(d, FILE + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=0, sort_keys=True)
    os.replace(tmp, os.path.join(d, FILE))


def rows(text):
    """yt-dlp's JSON lines: {link: {"id", "title", "uploader", "secs"}}."""
    out = {}
    for line in text.splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        url = r.get("webpage_url") or r.get("original_url")
        if url and r.get("title") is not None and r.get("uploader") is not None:
            out[url] = {"id": str(r.get("id") or ""), "title": str(r.get("title")), "uploader": str(r.get("uploader")),
                        "secs": r.get("duration") or 0}
    return out


def update(d):
    """The record with what this sync saw added (a name SoundCloud changed since is the new one)."""
    rec = load(d)
    new = {**rows(_read(d, MORE)), **rows(_read(d, ".listing")), **rows(_read(d, ".listing.part"))}
    if any(rec.get(k) != v for k, v in new.items()):
        rec.update(new)
        save(d, rec)
    return rec


def asked(d):
    try:
        with open(os.path.join(d, ASKED), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        got = {}
    return got if isinstance(got, dict) else {}


def missing(d, rec=None):
    """The links with no name on record: playlist tracks (.playlist: "id link") and the songs got for a link; one
    asked in the last week and still unnamed waits."""
    rec = load(d) if rec is None else rec
    ids = {v.get("id") for v in rec.values()}
    late = time.time() - WEEK
    skip, out = {k for k, t in asked(d).items() if t > late}, []
    for line in _read(d, ".playlist").splitlines():
        i, _, url = line.partition(" ")
        if i and url and i not in ids and url not in rec and url not in skip:
            out.append(url)
    for name in ("soulseek.tsv", "free.tsv"):
        for line in _read(d, name).splitlines():
            url = line.split("\t")[0]
            if "soundcloud.com/" in url and url not in rec and url not in out and url not in skip:
                out.append(url)
    return out


def names(d):
    """{link: (uploader, title)} as SoundCloud has them, raw."""
    return {k: (v.get("uploader") or "", v.get("title") or "") for k, v in load(d).items()}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    d = sys.argv[1]
    rec = update(d)
    ask, now = missing(d, rec), time.time()
    keep = {k: t for k, t in asked(d).items() if k not in rec and t > now - WEEK}
    keep.update({url: now for url in ask})
    tmp = os.path.join(d, ASKED + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(keep, f)
    os.replace(tmp, os.path.join(d, ASKED))
    for url in ask:
        print(url)
