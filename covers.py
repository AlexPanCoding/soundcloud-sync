#!/usr/bin/env python3
"""A song's cover, small, for the Cue Editor's playlist rows.

    python3 covers.py FILE            # writes its thumbnail, prints where

The picture is read from the file's own tags (MP3 and AIFF/WAV: ID3's APIC; FLAC: its PICTURE block; M4A: covr),
in plain Python, and made small (SIZE px, JPEG) by macOS's own sips. Each one is made once and kept in .covers in
The Crate's folder; a song with no picture is remembered too, so it isn't read again. Nothing is written to the song.
Standard library only."""
import hashlib, os, struct, subprocess, sys, tempfile

SIZE = 96          # px: sharp at a 32-point row on a Retina screen
KEEP = ".covers"
MOST = 24 << 20    # a tag bigger than this isn't read


def name(path):
    """The kept thumbnail's file name: another file (or the same one changed) gets another."""
    st = os.stat(path)
    return hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()


def _syncsafe(b):
    return (b[0] << 21) | (b[1] << 14) | (b[2] << 7) | b[3]


def _cut(b, enc):
    """b past its first null (the text before the picture): two zero bytes, on an even step, for UTF-16."""
    if enc in (1, 2):
        i = 0
        while i + 1 < len(b):
            if b[i] == 0 and b[i + 1] == 0:
                return b[i + 2:]
            i += 2
        return b""
    i = b.find(b"\0")
    return b[i + 1:] if i >= 0 else b""


def id3(tag):
    """The picture in an ID3v2 tag (bytes from "ID3"): the front cover, else the first. None when there is none."""
    if len(tag) < 10 or tag[:3] != b"ID3":
        return None
    ver, flags, size = tag[3], tag[5], _syncsafe(tag[6:10])
    body = tag[10:10 + size]
    if flags & 0x80 and ver < 4:  # the whole tag unsynchronised (2.2, 2.3)
        body = body.replace(b"\xff\x00", b"\xff")
    if flags & 0x40 and ver == 3 and len(body) >= 4:  # an extended header
        body = body[4 + struct.unpack(">I", body[:4])[0]:]
    elif flags & 0x40 and ver == 4 and len(body) >= 4:
        body = body[_syncsafe(body[:4]):]
    first, i, head = None, 0, 6 if ver == 2 else 10
    while i + head <= len(body):
        fid = body[i:i + (3 if ver == 2 else 4)]
        if not fid.isalnum():
            break
        if ver == 2:
            n = int.from_bytes(body[i + 3:i + 6], "big")
        elif ver == 4:
            n = _syncsafe(body[i + 4:i + 8])
        else:
            n = struct.unpack(">I", body[i + 4:i + 8])[0]
        fl = body[i + 9] if ver > 2 else 0
        data = body[i + head:i + head + n]
        i += head + n
        if fid not in (b"APIC", b"PIC") or len(data) < 4:
            continue
        if ver == 4 and fl & 0x02:  # this frame alone unsynchronised (2.4)
            data = data.replace(b"\xff\x00", b"\xff")
        if ver == 4 and fl & 0x01:  # its length written first (2.4's data length indicator)
            data = data[4:]
        if len(data) < (6 if fid == b"PIC" else 4):  # (too short to hold a picture: the next frame may)
            continue
        enc = data[0]
        if fid == b"PIC":
            kind, rest = data[4], data[5:]
        else:
            rest = data[1:]
            z = rest.find(b"\0")
            if z < 0 or z + 1 >= len(rest):
                continue
            kind, rest = rest[z + 1], rest[z + 2:]
        pic = _cut(rest, enc)
        if pic and kind == 3:
            return pic
        first = first or pic or None
    return first


def flac(f):
    """The picture in a FLAC file's PICTURE block (the front cover, else the first)."""
    f.seek(4)
    first = None
    while True:
        h = f.read(4)
        if len(h) < 4:
            return first
        last, kind, n = h[0] & 0x80, h[0] & 0x7F, int.from_bytes(h[1:], "big")
        if kind == 6 and n <= MOST:
            b = f.read(n)
            try:
                pt, ml = struct.unpack(">II", b[:8])
                dl = struct.unpack(">I", b[8 + ml:12 + ml])[0]
                at = 12 + ml + dl + 16
                size = struct.unpack(">I", b[at:at + 4])[0]
                pic = b[at + 4:at + 4 + size]
            except struct.error:
                pic, pt = b"", 0
            if pic and pt == 3:
                return pic
            first = first or pic or None
        else:
            f.seek(n, 1)
        if last:
            return first


def _atoms(f, start, end):
    """(name, where its insides start, where it ends) of each box between start and end."""
    at = start
    while at + 8 <= end:
        f.seek(at)
        h = f.read(8)
        if len(h) < 8:
            return
        n, kind = struct.unpack(">I4s", h)
        inner = at + 8
        if n == 1:
            n = struct.unpack(">Q", f.read(8))[0]
            inner = at + 16
        elif n == 0:
            n = end - at
        if n < 8:
            return
        yield kind, inner, at + n
        at += n


def mp4(f):
    """The cover in an M4A: moov > udta > meta > ilst > covr > data."""
    f.seek(0, 2)
    lo, hi = 0, f.tell()
    for step in (b"moov", b"udta", b"meta", b"ilst", b"covr", b"data"):
        for kind, inner, stop in _atoms(f, lo, hi):
            if kind == step:
                lo, hi = inner + (4 if step == b"meta" else 0), stop  # (meta has a version and flags first)
                break
        else:
            return None
    if hi - lo <= 8 or hi - lo - 8 > MOST:
        return None
    f.seek(lo + 8)  # data: its type and locale, then the picture
    return f.read(hi - lo - 8) or None


def chunk(f, form):
    """The ID3 tag inside an AIFF (FORM, big-endian) or WAV (RIFF, little-endian) file."""
    f.seek(12)
    order = ">I" if form == b"FORM" else "<I"
    while True:
        h = f.read(8)
        if len(h) < 8:
            return None
        cid, n = h[:4], struct.unpack(order, h[4:])[0]
        if cid.lower() == b"id3 " and n <= MOST:
            return id3(f.read(n))
        f.seek(n + (n & 1), 1)


def picture(path):
    """The picture's bytes in the song's tags, or None."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:3] == b"ID3" and len(head) >= 10:
                n = _syncsafe(head[6:10]) + 10
                return id3(head + f.read(max(0, n - 12))) if n <= MOST else None
            if head[:4] == b"fLaC":
                return flac(f)
            if head[:4] in (b"FORM", b"RIFF"):
                return chunk(f, head[:4])
            if head[4:8] == b"ftyp":
                return mp4(f)
    except (OSError, ValueError, IndexError, struct.error):
        return None
    return None


def thumb(dir, path):
    """The kept thumbnail's path (made now if it isn't there yet), or None for a song without a picture."""
    try:
        base = os.path.join(dir, KEEP, name(path))
    except OSError:
        return None
    if os.path.isfile(base + ".jpg"):
        return base + ".jpg"
    if os.path.isfile(base + ".none"):
        return None
    try:  # (a full disk: no picture now, asked again next time)
        os.makedirs(os.path.dirname(base), exist_ok=True)
    except OSError:
        return None
    pic, out = picture(path), None
    if pic and not pic.startswith((b"\xff\xd8\xff", b"\x89PNG")):  # only JPEG and PNG go on to sips: the picture
        pic = None                                                      # comes from the file, which may be anyone's
    if pic:
        try:
            tmp = tempfile.mkdtemp(prefix="crate-cover-")
        except OSError:
            return None
        src, made = os.path.join(tmp, "in"), os.path.join(tmp, "out.jpg")
        try:
            with open(src, "wb") as f:
                f.write(pic)
            r = subprocess.run(["/usr/bin/sips", "-s", "format", "jpeg", "-s", "formatOptions", "80", "-Z", str(SIZE),
                                src, "--out", made], capture_output=True, timeout=30)
            if not r.returncode and os.path.isfile(made) and os.path.getsize(made) > 0:
                os.replace(made, base + ".jpg")
                out = base + ".jpg"
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            for p in (src, made):
                try:
                    os.remove(p)
                except OSError:
                    pass
            try:
                os.rmdir(tmp)
            except OSError:
                pass
    if not out:
        try:
            open(base + ".none", "w").close()
        except OSError:
            pass
    return out


if __name__ == "__main__":
    print(thumb(os.path.dirname(os.path.abspath(__file__)), sys.argv[1]) or "no picture")
