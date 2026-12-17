#!/usr/bin/env python3
"""Rebuild this USB: for a stick that keeps getting damaged songs (selfcheck.wear), the first remedy. Only ever on
his press of the one confirm button on the page, never by itself.

  check   Everything on it is made safe first, and nothing is erased:
          - a fresh backup of its deck data (backup.run), which must check out (its "ok");
          - every file on it either is on this Mac already (a file of the very same sha256 in the music folder) or is
            copied to this Mac (HOLD/<USB>/files) and its sha256 read back: songs not from the library, rekordbox's
            PIONEER, Engine Library, _Serato_ and anything else of his. Only macOS's own indexes are left out.
          Anything that can't be made safe (a file that can't be read, no room on this Mac, a DJ app open, a format
          that isn't exFAT or FAT32) is refused, saying exactly what, and nothing is changed. Else the page shows the
          one confirm button, naming the USB and its songs.
  go      The check again (only what changed since is read again), then: erased by diskutil in the format it had
          (exFAT or FAT32) under the very same name, so every deck knows it again; every file put back, each one
          written through (F_FULLFSYNC) and its sha256 read back; then usb.sh, the plug-in copy and full check. While
          it runs, usb.sh leaves the USB alone (.rebuilding). A file that won't go back is said, and this Mac's copy
          of it is kept (HOLD) so nothing is lost.
  The state for the page: rebuild.json {"stage", "usb", "songs", "why"}.

  rebuild.py check DIR USB SRC
  rebuild.py go DIR USB SRC

Standard library only."""
import contextlib, hashlib, json, os, plistlib, shutil, subprocess, sys, time

import backup, decklock, selfcheck, usb_ask, usb_tidy

STATE = "rebuild.json"
MARK = ".rebuilding"
HOLD = "usb-rebuild"
DISKUTIL = "/usr/sbin/diskutil"
RUN = subprocess.run  # (tests put a stand-in here: diskutil is never run for real by them)
INDEXES = (".spotlight-v100", ".fseventsd", ".temporaryitems", ".documentrevisions-v100")  # macOS's own, made again
FORMATS = {"exfat": "ExFAT", "msdos": "MS-DOS FAT32"}
MOUNT_WAIT = 120


class Refused(Exception):
    pass


def say(dir, **state):
    tmp = os.path.join(dir, STATE + ".tmp")
    with open(tmp, "w") as f:
        json.dump(state | {"at": int(time.time())}, f)
    os.replace(tmp, os.path.join(dir, STATE))


def state(dir):
    try:
        with open(os.path.join(dir, STATE)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def every(top, skip=()):
    """Every file under top: {rel: (size, mtime_ns)}; skip: top-level names left out (any case)."""
    out = {}
    for root, dirs, names in os.walk(top, onerror=lambda e: (_ for _ in ()).throw(e)):
        if root == top:
            dirs[:] = [d for d in dirs if d.lower() not in skip]
        for f in names:
            p = os.path.join(root, f)
            if root == top and f.lower() in skip or f.startswith("._"):  # (._: macOS's own sidecars, made again)
                continue
            st = os.lstat(p)
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            out[os.path.relpath(p, top).replace(os.sep, "/")] = (st.st_size, st.st_mtime_ns)
    return out


def info(usb):
    """diskutil's word on the volume: its format (a diskutil personality), name and device."""
    r = RUN([DISKUTIL, "info", "-plist", usb], capture_output=True, timeout=60)
    if r.returncode:
        raise Refused("macOS couldn't say how it is formatted")
    d = plistlib.loads(r.stdout)
    kind = FORMATS.get((d.get("FilesystemType") or "").lower())
    if kind == "MS-DOS FAT32" and "32" not in (d.get("FilesystemName") or "FAT32"):
        kind = None
    if not kind:
        raise Refused(f"it is formatted {d.get('FilesystemName') or 'in a way'} The Crate doesn't rebuild "
                      "(only exFAT and FAT32)")
    return {"format": kind, "name": d.get("VolumeName") or os.path.basename(usb), "device": d.get("DeviceIdentifier")}


def secure(dir, usb, src, prior=None):
    """The check (see the top). Returns the plan: {"usb", "name", "format", "device", "songs", "files": {rel: [size,
    mtime_ns, sha, mac path or ""]}}. Raises Refused saying what couldn't be made safe."""
    shown = os.path.basename(os.path.normpath(usb))
    if not os.path.isdir(usb):
        raise Refused(f'"{shown}" isn\'t plugged in')
    open_ = sorted(usb_tidy.decks_open())
    if open_:
        raise Refused(f"{' and '.join(open_)} is open: close it first")
    disk = info(usb)
    fail = []
    note = backup.run(dir, usb, src, fail=fail)
    if fail:
        raise Refused(f"its deck data couldn't be backed up ({fail[0]})")
    if note is not None and not note.get("ok"):
        raise Refused(f"the backup of its deck data didn't check out ({note.get('why') or 'damaged'})")
    try:
        here = every(usb, INDEXES)
    except OSError as e:
        raise Refused(f"a folder on it can't be read ({e.filename or e})")
    if note is None and any(r.lower().startswith(tuple(p + "/" for _, p in backup.LIBS)) for r in here):
        raise Refused("its deck data couldn't be backed up")
    name = backup.named(dir, usb)
    hold = os.path.join(dir, HOLD, backup.safe(name), "files")
    before = (prior or {}).get("files") or {}
    by_size = {}
    for rel, (size, _) in every(src).items() if os.path.isdir(src) else ():
        by_size.setdefault(size, []).append(os.path.join(src, rel))
    known, plan, keep = {}, {}, []

    def mac_sha(p):
        if p not in known:
            try:
                known[p] = sha(p)
            except OSError:
                known[p] = ""
        return known[p]
    for rel, (size, mtime) in sorted(here.items()):
        old = before.get(rel)
        if old and old[:2] == [size, mtime] and (old[3] and os.path.isfile(old[3]) or not old[3]):
            digest = old[2]  # (unchanged since the last check: not read again)
        else:
            try:
                digest = sha(os.path.join(usb, rel))
            except OSError as e:
                raise Refused(f"{rel} on it can't be read ({e.strerror or e})")
        mac = next((p for p in by_size.get(size, []) if mac_sha(p) == digest), "")
        plan[rel] = [size, mtime, digest, mac]
        if not mac:
            keep.append(rel)
    need = 0
    for rel in keep:
        to = os.path.join(hold, rel)
        if not (os.path.isfile(to) and os.path.getsize(to) == plan[rel][0]):
            need += plan[rel][0]
    free = shutil.disk_usage(dir).free
    if need and free - need < backup.RESERVE // 10:
        gb = (need + backup.RESERVE // 10 - free) / 1e9
        raise Refused(f"this Mac needs {gb:.1f} GB more free room to keep the {len(keep)} files only the USB has")
    for rel in keep:
        a, to = os.path.join(usb, rel), os.path.join(hold, rel)
        try:
            if not (os.path.isfile(to) and os.path.getsize(to) == plan[rel][0] and sha(to) == plan[rel][2]):
                os.makedirs(os.path.dirname(to), exist_ok=True)
                shutil.copy2(a, to)
            if sha(to) != plan[rel][2]:
                raise Refused(f"{rel} didn't copy to this Mac whole")
        except OSError as e:
            raise Refused(f"{rel} couldn't be copied to this Mac ({e.strerror or e})")
    songs = sum(1 for r in plan if r.lower().endswith(usb_tidy.AUDIO))
    out = {"usb": usb, "shown": shown, "name": name, "songs": songs, "files": plan} | disk
    with open(os.path.join(dir, HOLD, backup.safe(name), "plan.json"), "w") as f:
        json.dump(out, f)
    return out


def check(dir, usb, src):
    """Makes it all safe and readies the confirm button; nothing on the USB is changed."""
    shown = os.path.basename(os.path.normpath(usb))
    say(dir, stage="securing", usb=shown)
    try:
        plan = secure(dir, usb, src)
    except Refused as e:
        say(dir, stage="refused", usb=shown, why=str(e))
        return None
    say(dir, stage="ready", usb=shown, songs=plan["songs"], files=len(plan["files"]))
    return plan


def erase(plan):
    """diskutil erases it in the format and under the name it had; returns once it is mounted again where it was."""
    r = RUN([DISKUTIL, "eraseVolume", plan["format"], plan["name"], plan["device"]], capture_output=True, timeout=900)
    if r.returncode:
        raise OSError(f"diskutil couldn't erase it ({(r.stderr or b'').decode(errors='replace').strip()[-200:]})")
    for _ in range(MOUNT_WAIT):
        if os.path.isdir(plan["usb"]) and os.access(plan["usb"], os.W_OK):
            return
        RUN([DISKUTIL, "mount", plan["device"]], capture_output=True, timeout=60)
        time.sleep(1)
    raise OSError("it didn't come back after the erase")


def put_back(dir, plan):
    """Every file back on the USB, written through and its sha256 read back. Returns those that wouldn't go."""
    hold = os.path.join(dir, HOLD, backup.safe(plan["name"]), "files")
    bad = []
    for rel, (size, mtime, digest, mac) in sorted(plan["files"].items()):
        a, b = mac or os.path.join(hold, rel), os.path.join(plan["usb"], rel)
        for _ in range(2):
            try:
                os.makedirs(os.path.dirname(b), exist_ok=True)
                shutil.copyfile(a, b)
                usb_tidy.sync(b)
                os.utime(b, ns=(mtime, mtime))
                if sha(b) == digest:
                    break
            except OSError:
                pass
        else:
            bad.append(rel)
    return bad


def go(dir, usb, src, sh=None):
    """His confirm: the check again, the erase, everything back, then the plug-in copy and check (usb.sh)."""
    shown = os.path.basename(os.path.normpath(usb))
    with open(os.path.join(dir, MARK), "w") as f:
        f.write(str(os.getpid()))
    try:
        say(dir, stage="securing", usb=shown)
        name = backup.named(dir, usb) if os.path.isdir(usb) else ""
        try:
            with open(os.path.join(dir, HOLD, backup.safe(name), "plan.json")) as f:
                prior = json.load(f)
        except (OSError, ValueError):
            prior = None
        try:
            plan = secure(dir, usb, src, prior)
        except Refused as e:
            say(dir, stage="refused", usb=shown, why=str(e))
            return False
        hold = contextlib.ExitStack()
        try:
            hold.enter_context(decklock.held(os.path.join(dir, ".backup.lock"), exclusive=True, what="Rebuilding a USB",
                                             by="a USB backup was still going"))
            hold.enter_context(decklock.held(os.path.join(dir, ".dj.lock"), exclusive=True, what="Rebuilding a USB"))
        except decklock.Busy as e:
            hold.close()
            say(dir, stage="refused", usb=shown, why=e.why)
            return False
        with hold:
            open_ = sorted(usb_tidy.decks_open())
            if open_:
                say(dir, stage="refused", usb=shown, why=f"{' and '.join(open_)} is open: close it first")
                return False
            say(dir, stage="erasing", usb=shown, songs=plan["songs"])
            import usbroles  # (the erase gives it a new volume id: it stays your main USB)
            was = usbroles.info(usb)["id"]
            try:
                erase(plan)
            except OSError as e:
                say(dir, stage="failed", usb=shown, why=f"{e}. Everything on it is kept on this Mac: press Rebuild "
                                                         "this USB again, or use a new USB.")
                return False
            usbroles.rekey(dir, was, plan["usb"])
            say(dir, stage="restoring", usb=shown, songs=plan["songs"])
            bad = put_back(dir, plan)
        stamp = str(int(time.time()))
        with open(os.path.join(dir, selfcheck.PLUG), "w") as f:
            f.write(stamp)
        selfcheck.rebuilt(dir, plan["name"], stamp)
        if bad:
            say(dir, stage="failed", usb=shown, songs=plan["songs"],
                why=f"{len(bad)} files wouldn't go back on it ({', '.join(bad[:3])}{'…' if len(bad) > 3 else ''}): "
                    "they are kept on this Mac. Use a new USB.")
        else:
            shutil.rmtree(os.path.join(dir, HOLD, backup.safe(plan["name"])), ignore_errors=True)
            say(dir, stage="checking", usb=shown, songs=plan["songs"])
    finally:
        with contextlib.suppress(OSError):
            os.remove(os.path.join(dir, MARK))
    (sh or start_usb_sh)(dir)
    return not bad


def start_usb_sh(dir):
    subprocess.Popen([os.path.join(dir, "usb.sh")], start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    what, d, u, s = sys.argv[1:5]
    if what == "check":
        check(d, u, s.rstrip("/"))
    elif what == "go":
        go(d, u, s.rstrip("/"))
