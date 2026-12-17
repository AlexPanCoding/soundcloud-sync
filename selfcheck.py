#!/usr/bin/env python3
"""What the plug-in check proves by itself, and what it keeps count of (health.py calls it).

  same_recording(): a USB copy that doesn't play through and the Mac's copy that does are the same recording, so the
  Mac's goes in its place with no question asked (the Frostbite case: the same size and length, its first 384
  audio frames the very bytes of the Mac's, then a damaged stretch). Proven when both last the same within SLACK
  (50 ms) and their audio frames (ffmpeg's framemd5 of the packets as stored, nothing decoded) are identical from
  the start up to the damage itself (where the USB copy stops playing, within REACH), at least MATCH (10 s) of them.
  Two edits with the same intro part before the damage: not proven. Anything less is not proven: the health check
  keeps it as a plain item with its one button.

  wear(): newly damaged songs per USB (key(): the id The Crate left on that stick), per plug-in (.usb-in: this mount
  of it, mount_id(), written by usb.sh: `selfcheck.py plug DIR USB`). More than
  MANY at once, or new damage on two separate plug-ins within WINDOW: "This USB may be failing", with Rebuild this
  USB (rebuild.py). New damage within AFTER plug-ins of a rebuild: "This USB's memory is wearing out. Use a new USB."

Standard library only."""
import json, os, subprocess, time

SLACK = 0.05
MATCH = 10.0
REACH = 1.0
MANY = 3
AFTER = 3
WINDOW = 60 * 86400
WEAR = "usb-wear.json"
PLUG = ".usb-in"
FAILING = "This USB may be failing."
WORN = "This USB's memory is wearing out. Use a new USB."
WORN_OUT = "worn"  # (what wear() says once damage comes back after a rebuild)


def frames(path, tool):
    """The audio packets as stored: (seconds per tick, [(pts, duration, md5)]), or None when ffmpeg can't list them."""
    try:
        r = subprocess.run([tool, "-v", "quiet", "-nostdin", "-i", path, "-map", "0:a:0", "-c", "copy", "-f",
                            "framemd5", "-"], capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return None
    tb, out = None, []
    for line in r.stdout.splitlines():
        if line.startswith("#tb 0:"):
            a, _, b = line.split(":", 1)[1].strip().partition("/")
            try:
                tb = int(a) / int(b)
            except (ValueError, ZeroDivisionError):
                return None
        elif line and not line.startswith("#"):
            x = [s.strip() for s in line.split(",")]
            if len(x) < 6 or x[0] != "0":
                continue
            try:
                out.append((int(x[2]), int(x[3]), x[5]))
            except ValueError:
                return None
    return (tb, out) if tb and out else None


def matched(a, b):
    """Seconds of identical audio frames from the start of both, up to the first that differs."""
    (ta, fa), (tb, fb) = a, b
    if ta != tb:
        return 0.0
    n = 0
    for x, y in zip(fa, fb):
        if x != y:
            break
        n += 1
    return sum(f[1] for f in fa[:n]) * ta


def same_recording(usb, mac, tool, secs):
    """The USB's copy and the Mac's are one recording (see the top). secs: the length as macOS reads it."""
    x, y = secs(usb), secs(mac)
    if x is None or y is None or abs(x - y) > SLACK:
        return False
    a, b = frames(usb, tool), frames(mac, tool)
    if not (a and b):
        return False
    same = matched(a, b)
    if same < MATCH:
        return False
    end = stops_at(usb, tool)  # (the frames must agree right up to the damage, not part before it)
    return end is not None and same >= end - REACH


def stops_at(path, tool):
    """Where a song stops playing: the end of the last frame decoded before ffmpeg's first complaint, in seconds;
    None when it can't be told."""
    try:
        r = subprocess.run([tool, "-nostdin", "-v", "error", "-i", path, "-map", "0:a:0", "-f", "framemd5", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=900)
    except (OSError, subprocess.TimeoutExpired):
        return None
    tb, end = None, 0.0
    for line in r.stdout.splitlines():
        if line.startswith("#tb 0:"):
            a, _, b = line.split(":", 1)[1].strip().partition("/")
            try:
                tb = int(a) / int(b)
            except (ValueError, ZeroDivisionError):
                return None
        elif line.startswith("#") or not line.strip():
            continue
        elif tb and line.startswith("0,"):
            x = [v.strip() for v in line.split(",")]
            try:
                end = (int(x[2]) + int(x[3])) * tb
            except (ValueError, IndexError):
                pass
        else:
            return end if tb else None
    return None


def clock(t):
    t = int(t)
    return f"{t // 60}:{t % 60:02d}"


def song_name(path):
    """Artist - title from its tags, else its file name."""
    try:
        import mutagen
        f = mutagen.File(path, easy=True)
        t = (f and f.tags) or {}
        artist, title = (t.get("artist") or [""])[0], (t.get("title") or [""])[0]
        if artist and title:
            return f"{artist} - {title}"
    except Exception:
        pass
    return os.path.splitext(os.path.basename(path))[0]


def prompt_once(dir, name):
    """True the first time it is asked on this plug-in of the USB called name: one prompt per plug-in at most."""
    stamp = plugged(dir)
    data = _read(dir)
    s = _stick(data, name)
    if not stamp or s.get("prompted") == stamp:
        return False
    s["prompted"] = stamp
    _write(dir, data)
    return True


def _read(dir):
    try:
        with open(os.path.join(dir, WEAR)) as f:
            out = json.load(f)
        return out if isinstance(out, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(dir, data):
    tmp = os.path.join(dir, WEAR + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(dir, WEAR))


def plugged(dir):
    """This plug-in's mark (usb.sh), "" when none."""
    try:
        with open(os.path.join(dir, PLUG)) as f:
            return f.read().strip()
    except OSError:
        return ""


def _stick(data, name):
    s = data.setdefault(name, {})
    s.setdefault("plug", 0), s.setdefault("stamp", ""), s.setdefault("known", []), s.setdefault("hits", {})
    s.setdefault("rebuilt", None)
    return s


def wear(dir, name, damaged, mended=(), now=None):
    """Notes this check's damaged songs on the USB called name (damaged: their places on it; mended: those put right
    this run). Returns "" , "failing" or "worn" (see the top)."""
    now = time.time() if now is None else now
    data = _read(dir)
    s = _stick(data, name)
    stamp = plugged(dir)
    if stamp and stamp != s["stamp"]:
        s["plug"], s["stamp"] = s["plug"] + 1, stamp
    new = set(damaged) - set(s["known"])
    s["known"] = sorted(set(damaged) - set(mended))  # (one put right that breaks again is new damage again)
    if new:
        h = s["hits"].setdefault(str(s["plug"]), [0, now])
        h[0] += len(new)
    s["hits"] = {p: h for p, h in s["hits"].items() if now - h[1] < WINDOW}
    since = s["rebuilt"]
    _write(dir, data)
    if since is not None and any(since <= int(p) <= since + AFTER for p in s["hits"]):
        return "worn"
    after = [p for p in s["hits"] if since is None or int(p) >= since]
    return "failing" if any(s["hits"][p][0] > MANY for p in after) or len(after) >= 2 else ""


def rebuilt(dir, name, stamp):
    """A rebuild just put everything back on the USB (rebuild.py): a fresh start for its count, and the plug-ins
    after it are watched (wear's "worn"). The damage it already had stays known: put back byte for byte, a song
    that was damaged before is not new damage."""
    data = _read(dir)
    s = _stick(data, name)
    s["plug"], s["stamp"], s["rebuilt"] = s["plug"] + 1, stamp, s["plug"] + 1
    s["hits"] = {}
    _write(dir, data)


def key(dir, usb):
    """The stick its wear is kept under: the id The Crate left on it (usb_ask.py), so a new stick that carries on an
    old one's backups (backup.named) starts afresh; its backups' name for one with no id yet."""
    import usb_ask
    i = usb_ask.mark(usb)
    if i:
        return "id:" + i
    import backup
    return backup.named(dir, usb)


def mount_id(usb):
    """This mount of the USB: the number of its mount point's own folder in /Volumes (macOS makes that folder anew
    on every mount, so plugged out and in again between two looks is a new one). "" when it isn't there."""
    parent, name = os.path.split(os.path.normpath(usb))
    try:
        with os.scandir(parent) as it:
            for e in it:
                if e.name == name:
                    return str(e.inode())
    except OSError:
        pass
    return ""


def plug(dir, usb):
    """usb.sh's mark of this plug-in (.usb-in), the same for every run on one mount; True when it is a new one."""
    now = mount_id(usb)
    if not now or now == plugged(dir):
        return False
    tmp = os.path.join(dir, PLUG + ".tmp")
    with open(tmp, "w") as f:
        f.write(now)
    os.replace(tmp, os.path.join(dir, PLUG))
    return True


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["plug"]:
        plug(sys.argv[2], sys.argv[3])
