#!/usr/bin/env python3
"""Rebuild this USB: for a stick that keeps getting damaged songs (selfcheck.wear), the first remedy. Only ever on
his press of the one confirm button on the page, never by itself.

  check   Everything on it is made safe first, and nothing is erased:
          - a fresh backup of its deck data (backup.run), which must check out (its "ok");
          - every file on it is held on this Mac (HOLD/<its backups' name>/files) and its sha256 read back: a song
            this Mac's music folder has byte for byte as a clone of that file (APFS: no room taken, and a later change
            to the Mac's file doesn't touch it), anything else copied from the USB: songs not from the library,
            rekordbox's PIONEER, Engine Library, _Serato_ and anything else of his, its empty folders too. Only
            macOS's own indexes and its "._" sidecars are left out.
          Anything that can't be made safe (a file that can't be read, no room on this Mac, a DJ app open, a format
          that isn't exFAT or FAT32) is refused, saying exactly what, and nothing is changed. Else the page shows the
          one confirm button, naming the USB and its songs, and the disk it is (macOS's ids for it) is kept.
  go      Only from that confirm (the state "ready", or "starting" as the page leaves it, for that very disk), one
          at a time (.rebuild.lock), with the USB copy and the deck runs held off (.rebuilding, .backup.lock,
          .dj.lock): the check again, every file read afresh; the disk's ids read again right before the erase;
          erased in the format it had (exFAT or FAT32) under its own volume name, so every deck knows it again; the
          disk that comes back must be the same one; every file put back from what's held, each written through
          (F_FULLFSYNC) and its sha256 read back; then usb.sh, the plug-in copy and full check. A file that won't go
          back is said, and what's held is kept so nothing is lost.
          Cut short once the erase was due (a crash, the USB pulled, the Mac off): HOLD/going.json says so. The next
          check or go never makes the plan again and never lets go of what's held: its confirm only puts everything
          back, and only onto that same disk.
  The state for the page: rebuild.json {"stage", "usb", "songs", "why", "disk", "resume"}.

  rebuild.py check DIR USB SRC
  rebuild.py go DIR USB SRC

Standard library only."""
import contextlib, fcntl, hashlib, json, os, plistlib, shutil, subprocess, sys, time

import backup, decklock, selfcheck, usb_ask, usb_tidy, usbsafe

STATE = "rebuild.json"
MARK = ".rebuilding"
LOCK = ".rebuild.lock"
HOLD = "usb-rebuild"
GOING = "going.json"
DISKUTIL = "/usr/sbin/diskutil"
INDEXES = (".spotlight-v100", ".fseventsd", ".temporaryitems", ".documentrevisions-v100")  # macOS's own, made again
FORMATS = {"exfat": "ExFAT", "msdos": "MS-DOS FAT32"}
MOUNT_WAIT = 120
COPY_WAIT = 60
STALE = 120
DISK = ("DiskUUID", "TotalSize", "MediaName")  # the disk itself: the same after an erase and a plug-in
VOLUME = DISK + ("DeviceIdentifier", "VolumeUUID")  # and the volume on it as it is plugged in now: new after an erase
CUT = ("It was cut short. Everything on it is kept on this Mac: press Rebuild this USB again to put it all back, "
       "or use a new USB.")


def RUN(cmd, **kw):
    """subprocess.run for the disk tool. A test that left out its stand-in is stopped here, before anything runs."""
    if "unittest" in sys.modules:
        raise RuntimeError("never run for real under a test: put a stand-in in rebuild.RUN")
    return subprocess.run(cmd, **kw)


class Refused(Exception):
    pass


def say(dir, **state):
    tmp = os.path.join(dir, STATE + ".tmp")
    with open(tmp, "w") as f:
        json.dump(state | {"at": int(time.time())}, f)
    os.replace(tmp, os.path.join(dir, STATE))


def _state(dir):
    try:
        with open(os.path.join(dir, STATE)) as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def alive(dir):
    """A rebuild (go) running now: its pid in .rebuilding."""
    try:
        with open(os.path.join(dir, MARK)) as f:
            os.kill(int(f.read().strip()), 0)
        return True
    except (OSError, ValueError):
        return False


def state(dir):
    """rebuild.json as the page reads it: a rebuild that stopped mid-way with nothing running says so."""
    st = _state(dir)
    if st.get("stage") in ("erasing", "restoring") and not alive(dir):
        return st | {"stage": "failed", "why": CUT}
    if st.get("stage") == "starting" and not alive(dir) and time.time() - (st.get("at") or 0) > STALE:
        return st | {"stage": "refused", "why": "it didn't start"}
    return st


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def every(top, skip=(), dirs=None):
    """Every file under top: {rel: (size, mtime_ns)}; skip: top-level names left out (any case); dirs: a list the
    folders under it are added to (empty ones too)."""
    out = {}
    for root, ds, names in os.walk(top, onerror=lambda e: (_ for _ in ()).throw(e)):
        if root == top:
            ds[:] = [d for d in ds if d.lower() not in skip]
        elif dirs is not None:
            dirs.append(os.path.relpath(root, top).replace(os.sep, "/"))
        for f in names:
            p = os.path.join(root, f)
            if root == top and f.lower() in skip or f.startswith("._") and usbsafe.junk(p):  # (macOS's sidecars)
                continue
            st = os.lstat(p)
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            out[os.path.relpath(p, top).replace(os.sep, "/")] = (st.st_size, st.st_mtime_ns)
    return out


def info(usb):
    """The disk tool's word on the volume: its format (a personality), volume name, device, and the ids it is known
    by (VOLUME)."""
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
    return {"format": kind, "volume": d.get("VolumeName") or os.path.basename(os.path.normpath(usb)),
            "device": d.get("DeviceIdentifier"), "disk": {k: d.get(k) for k in VOLUME}}


def same(a, b, keys):
    """The same disk by these ids (a disk macOS gives no size or device for is never the same)."""
    a, b = a or {}, b or {}
    return bool(a.get("TotalSize") and a.get("DeviceIdentifier")) and all(a.get(k) == b.get(k) for k in keys)


def held_at(dir, plan):
    return os.path.join(dir, HOLD, plan["held"])


def _write(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(p + ".tmp", p)


def going(dir):
    """The plan of a rebuild cut short once its erase was due (HOLD/going.json), or None."""
    try:
        with open(os.path.join(dir, HOLD, GOING)) as f:
            held = json.load(f)["held"]
        with open(os.path.join(dir, HOLD, backup.safe(held), "plan.json")) as f:
            return json.load(f)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def clone(a, b):
    """b becomes an APFS clone of a (cp -c: no room taken, and a later change to a leaves it be). False when this
    Mac's disk can't clone it."""
    os.makedirs(os.path.dirname(b), exist_ok=True)
    tmp = b + ".crate-part"
    with contextlib.suppress(OSError):
        os.remove(tmp)
    try:
        r = subprocess.run(["/bin/cp", "-c", a, tmp], capture_output=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if r.returncode:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        return False
    os.replace(tmp, b)
    return True


def secure(dir, usb, src):
    """The check (see the top), every file read afresh. Returns the plan: {"usb", "shown", "held", "volume",
    "format", "device", "disk", "key", "songs", "files": {rel: [size, mtime_ns, sha, mac path or ""]}, "dirs"}
    (held: the name its backups and what's held are kept under; volume: its own name, the one it is erased under).
    Raises Refused saying what couldn't be made safe."""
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
    dirs = []
    try:
        here = every(usb, INDEXES, dirs)
    except OSError as e:
        raise Refused(f"a folder on it can't be read ({e.filename or e})")
    if note is None and any(r.lower().startswith(tuple(p + "/" for _, p in backup.LIBS)) for r in here):
        raise Refused("its deck data couldn't be backed up")
    held = backup.safe(backup.named(dir, usb))
    hold = os.path.join(dir, HOLD, held, "files")
    by_size = {}
    for rel, (size, _) in every(src).items() if os.path.isdir(src) else ():
        by_size.setdefault(size, []).append(os.path.join(src, rel))
    known, plan = {}, {}

    def mac_sha(p):
        if p not in known:
            try:
                known[p] = sha(p)
            except OSError:
                known[p] = ""
        return known[p]

    def whole(to, size, digest):
        try:
            return os.path.isfile(to) and os.path.getsize(to) == size and sha(to) == digest
        except OSError:
            return False
    for rel, (size, mtime) in sorted(here.items()):
        try:
            digest = sha(os.path.join(usb, rel))
        except OSError as e:
            raise Refused(f"{rel} on it can't be read ({e.strerror or e})")
        plan[rel] = [size, mtime, digest, next((p for p in by_size.get(size, []) if mac_sha(p) == digest), "")]
    keep = []
    for rel, (size, _, digest, mac) in plan.items():
        to = os.path.join(hold, rel)
        if whole(to, size, digest) or mac and clone(mac, to) and whole(to, size, digest):
            continue
        keep.append(rel)  # (only the USB has it, or this Mac's disk can't clone: copied from the USB)
    need = sum(plan[rel][0] for rel in keep)
    free = shutil.disk_usage(dir).free
    if need and free - need < backup.RESERVE // 10:
        gb = (need + backup.RESERVE // 10 - free) / 1e9
        raise Refused(f"this Mac needs {gb:.1f} GB more free room to keep the {len(keep)} files only the USB has")
    for rel in keep:
        a, to = os.path.join(usb, rel), os.path.join(hold, rel)
        try:
            os.makedirs(os.path.dirname(to), exist_ok=True)
            shutil.copy2(a, to)
            if sha(to) != plan[rel][2]:
                raise Refused(f"{rel} didn't copy to this Mac whole")
        except OSError as e:
            raise Refused(f"{rel} couldn't be copied to this Mac ({e.strerror or e})")
    songs = sum(1 for r in plan if r.lower().endswith(usb_tidy.AUDIO))
    out = {"usb": usb, "shown": shown, "held": held, "key": selfcheck.key(dir, usb), "songs": songs, "files": plan,
           "dirs": dirs} | disk
    _write(os.path.join(dir, HOLD, held, "plan.json"), out)
    return out


@contextlib.contextmanager
def alone(dir):
    """True while this is the only check or rebuild running (.rebuild.lock, never waited on); else False."""
    with open(os.path.join(dir, LOCK), "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def check(dir, usb, src):
    """Makes it all safe and readies the confirm button; nothing on the USB is changed. After a rebuild cut short,
    readies the confirm that only puts everything back (resume), onto that same disk."""
    shown = os.path.basename(os.path.normpath(usb))
    with alone(dir) as got:
        if not got:
            return None
        cut = going(dir)
        if cut:
            try:
                d = info(usb) if os.path.isdir(usb) else None
            except Refused:
                d = None
            if not d or not same(d["disk"], cut["disk"], DISK):
                say(dir, stage="refused", usb=shown, why=f'the rebuild of "{cut["shown"]}" was cut short and '
                    "everything on it is kept on this Mac: plug that USB in to put it all back")
                return None
            say(dir, stage="ready", usb=shown, songs=cut["songs"], files=len(cut["files"]), disk=d["disk"], resume=True)
            return cut
        say(dir, stage="securing", usb=shown)
        try:
            plan = secure(dir, usb, src)
        except Refused as e:
            say(dir, stage="refused", usb=shown, why=str(e))
            return None
        say(dir, stage="ready", usb=shown, songs=plan["songs"], files=len(plan["files"]), disk=plan["disk"])
        return plan


def erase(plan):
    """Erased in the format and under the volume name it had; returns once that same disk is mounted again where it
    was. Raises OSError otherwise."""
    r = RUN([DISKUTIL, "eraseVolume", plan["format"], plan["volume"], plan["device"]], capture_output=True, timeout=900)
    if r.returncode:
        raise OSError(f"macOS couldn't erase it ({(r.stderr or b'').decode(errors='replace').strip()[-200:]})")
    for _ in range(MOUNT_WAIT):
        if os.path.isdir(plan["usb"]) and os.access(plan["usb"], os.W_OK):
            break
        RUN([DISKUTIL, "mount", plan["device"]], capture_output=True, timeout=60)
        time.sleep(1)
    else:
        raise OSError("it didn't come back after the erase")
    try:
        back = info(plan["usb"])
    except Refused as e:
        raise OSError(f"what came back after the erase can't be read ({e})")
    if not same(back["disk"], plan["disk"], DISK + ("DeviceIdentifier",)):
        raise OSError(f'another disk came up as "{plan["shown"]}" after the erase: nothing was put on it')


def put_back(dir, plan):
    """Every file back on the USB from what's held, written through and its sha256 read back; its folders too.
    Returns those that wouldn't go."""
    hold = os.path.join(held_at(dir, plan), "files")
    for rel in plan.get("dirs") or ():
        with contextlib.suppress(OSError):
            os.makedirs(os.path.join(plan["usb"], rel), exist_ok=True)
    bad = []
    for rel, (size, mtime, digest, _) in sorted(plan["files"].items()):
        a, b = os.path.join(hold, rel), os.path.join(plan["usb"], rel)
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


def copying(dir, wait=COPY_WAIT):
    """True while the plug-in copy (usb.sh: its pid in .usb-copy) still runs after waiting up to `wait` s."""
    end = time.time() + wait
    while True:
        try:
            with open(os.path.join(dir, ".usb-copy")) as f:
                os.kill(int(f.read().split()[0]), 0)
        except (OSError, ValueError, IndexError):
            return False
        if time.time() >= end:
            return True
        time.sleep(1)


def go(dir, usb, src, sh=None):
    """His confirm: the check again, the erase, everything back, then the plug-in copy and check (usb.sh). One at a
    time: a second press while one runs does nothing. True when everything is back."""
    shown = os.path.basename(os.path.normpath(usb))
    with alone(dir) as got:
        if not got:
            return False
        st = _state(dir)
        if st.get("stage") not in ("ready", "starting") or st.get("usb") != shown:
            say(dir, stage="refused", usb=shown, why="check it again first: it isn't the USB that was made safe")
            return False
        with open(os.path.join(dir, MARK), "w") as f:
            f.write(str(os.getpid()))
        try:
            ok, after = _go(dir, usb, src, shown, st)
        finally:
            with contextlib.suppress(OSError):
                os.remove(os.path.join(dir, MARK))
    if after:
        (sh or start_usb_sh)(dir)
    return ok


def _go(dir, usb, src, shown, st):
    """go() under its lock: (everything back, start usb.sh)."""
    def refused(why):
        say(dir, stage="refused", usb=shown, why=why)
        return False, False
    cut = going(dir)
    with contextlib.ExitStack() as hold:
        try:
            hold.enter_context(decklock.held(os.path.join(dir, ".backup.lock"), exclusive=True, what="Rebuilding a USB",
                                             by="a USB backup was still going"))
            hold.enter_context(decklock.held(os.path.join(dir, ".dj.lock"), exclusive=True, what="Rebuilding a USB"))
        except decklock.Busy as e:
            return refused(e.why)
        if copying(dir):
            return refused("a copy to the USB is still going: try again once it's done")
        open_ = sorted(usb_tidy.decks_open())
        if open_:
            return refused(f"{' and '.join(open_)} is open: close it first")
        try:
            if not os.path.isdir(usb):
                raise Refused(f'"{shown}" isn\'t plugged in')
            now = info(usb)
        except Refused as e:
            return refused(str(e))
        if not same(now["disk"], st.get("disk"), DISK if cut else VOLUME):
            return refused("check it again first: it isn't the disk that was made safe")
        if cut:
            plan = cut | {"usb": usb}
        else:
            if not usb_ask.ready(dir, usb):
                return refused("The Crate isn't allowed to change this USB")
            say(dir, stage="securing", usb=shown)
            try:
                plan = secure(dir, usb, src)
            except Refused as e:
                return refused(str(e))
            _write(os.path.join(dir, HOLD, GOING), {"held": plan["held"]})  # (from here a cut short only puts back)
            try:
                last = info(usb)  # (the last word before the erase: still that very disk)
            except Refused as e:
                last = {"disk": {}, "why": str(e)}
            if not same(last["disk"], plan["disk"], VOLUME):
                with contextlib.suppress(OSError):
                    os.remove(os.path.join(dir, HOLD, GOING))
                return refused(last.get("why") or "another disk is plugged in now: check it again first")
            say(dir, stage="erasing", usb=shown, songs=plan["songs"])
            try:
                erase(plan)
            except OSError as e:
                say(dir, stage="failed", usb=shown, why=f"{e}. {CUT}")
                return False, False
        say(dir, stage="restoring", usb=shown, songs=plan["songs"])
        bad = put_back(dir, plan)
    stamp = selfcheck.mount_id(usb) or str(int(time.time()))
    with open(os.path.join(dir, selfcheck.PLUG), "w") as f:
        f.write(stamp)
    selfcheck.rebuilt(dir, plan.get("key") or plan["held"], stamp)
    if bad:
        say(dir, stage="failed", usb=shown, songs=plan["songs"],
            why=f"{len(bad)} files wouldn't go back on it ({', '.join(bad[:3])}{'…' if len(bad) > 3 else ''}): "
                "they are kept on this Mac: press Rebuild this USB to put them back again, or use a new USB.")
        return False, True
    with contextlib.suppress(OSError):
        os.remove(os.path.join(dir, HOLD, GOING))
    shutil.rmtree(held_at(dir, plan), ignore_errors=True)
    say(dir, stage="checking", usb=shown, songs=plan["songs"])
    return True, True


def start_usb_sh(dir):
    subprocess.Popen([os.path.join(dir, "usb.sh")], start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    what, d, u, s = sys.argv[1:5]
    if what == "check":
        check(d, u, s.rstrip("/"))
    elif what == "go":
        go(d, u, s.rstrip("/"))
