"""Which USBs The Crate may write to, known by the stick itself (its volume id), never by its name.

Main: gets everything, by itself (copies, deck updates, Serato, Engine, backups put back). Kept ("Also keep up to
date"): the same, after Main. Any other USB is never written unless you choose it on the page: two sticks both
called "Lexar" are two sticks here, and only the one you picked is touched.

usb-roles.json, in The Crate's folder: {"sticks": {id: {"name", "role": "main"|"keep"|"off", "size", "seen"}}}.
usb.txt still holds the name Main is plugged in under now (much of The Crate reads it); this keeps it in step.

Every writer asks guard(dir, path, what) before it writes to a USB, and refuses one that isn't Main or kept.
CLI: `usbroles.py main DIR` (Main's name now, else usb.txt's), `kept DIR` (kept sticks plugged in, a line each),
`ok DIR PATH` (exit 0 when The Crate may write there, else 3), `set DIR PATH ROLE`."""
import fcntl
import json
import os
import plistlib
import subprocess
import sys
import time

FILE = "usb-roles.json"
ROLES = ("main", "keep", "off")
SKIP = {"Macintosh HD", "Recovery", "Preboot", "VM", "Update", "Data"}


def base(vol=None):
    return vol or os.environ.get("VOLUMES") or "/Volumes"


def root(path, vol=None):
    """The volume a path is on: <Volumes>/<name>, or the path itself when it isn't under the volumes folder."""
    p, b = os.path.abspath(path or ""), os.path.abspath(base(vol))
    if p.startswith(b + os.sep):
        return os.path.join(b, p[len(b) + 1:].split(os.sep)[0])
    if p.startswith("/Volumes/"):
        return os.path.join("/Volumes", p[9:].split("/")[0])
    return p


def info(path, vol=None):
    """{"id", "size", "usb"} for the volume at PATH, asked fresh (never a stale answer). The id is the volume's
    own UUID (diskutil), which a rename never changes. Outside /Volumes (a test folder) it is the folder's path,
    or the id CRATE_UUIDS gives it."""
    p = root(path, vol)
    fake = os.environ.get("CRATE_UUIDS")
    if fake:
        try:
            got = json.loads(fake)
        except ValueError:
            got = {}
        for q in ups(p):  # (a test: the stick's folder, or the one it sits in)
            if got.get(q):
                return {"id": got[q], "size": size(q), "usb": True}
    if not p.startswith("/Volumes/"):
        return {"id": "path:" + os.path.realpath(p), "size": size(p), "usb": True}
    try:
        r = subprocess.run(["/usr/sbin/diskutil", "info", "-plist", p], capture_output=True, timeout=20)
        d = plistlib.loads(r.stdout) if r.returncode == 0 and r.stdout else {}
    except (OSError, subprocess.TimeoutExpired, ValueError):
        d = {}
    uid = d.get("VolumeUUID") or d.get("DiskUUID") or ""
    usb = not d.get("Internal", False) and d.get("BusProtocol") != "Disk Image"
    return {"id": uid, "size": int(d.get("TotalSize") or d.get("VolumeSize") or 0) or size(p), "usb": usb}


def ups(p):
    """The path and each folder it is in, nearest first (real paths)."""
    q, out = os.path.realpath(p), []
    while True:
        out.append(q)
        if os.path.dirname(q) == q:
            return out
        q = os.path.dirname(q)


def size(p):
    try:
        s = os.statvfs(p)
        return s.f_blocks * s.f_frsize
    except OSError:
        return 0


def gb(n):
    """128 GB, the way the box says it."""
    if not n:
        return ""
    g = n / 1e9
    for box in (1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1000, 2000, 4000):
        if g <= box * 1.02:
            return f"{box // 1000} TB" if box >= 1000 else f"{box} GB"
    return f"{round(g)} GB"


def read(dir, name):
    try:
        with open(os.path.join(dir, name)) as f:
            return f.read().strip()
    except OSError:
        return ""


def load(dir):
    try:
        with open(os.path.join(dir, FILE)) as f:
            rec = json.load(f)
        if isinstance(rec, dict) and isinstance(rec.get("sticks"), dict):
            return rec
    except (OSError, ValueError):
        pass
    return {"sticks": {}}


def save(dir, rec):
    path = os.path.join(dir, FILE)
    with open(path + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(rec, f, indent=1)
        os.replace(tmp, path)


def plugged(vol=None):
    """The USBs plugged in now: [(name, path)]."""
    try:
        names = sorted(v for v in os.listdir(base(vol)) if not v.startswith(".") and v not in SKIP)
    except OSError:
        return []
    return [(v, os.path.join(base(vol), v)) for v in names if os.path.isdir(os.path.join(base(vol), v))]


def main_id(rec):
    return next((i for i, s in rec["sticks"].items() if s.get("role") == "main"), "")


def migrate(dir, vol=None):
    """First run: the USB chosen by name (usb.txt) becomes Main, by its id, as soon as it's plugged in. Until then
    nothing else changes. Returns the record."""
    rec = load(dir)
    if main_id(rec):
        return rec
    name = read(dir, "usb.txt")
    at = os.path.join(base(vol), name) if name else ""
    if name and os.path.isdir(at):
        i = info(at, vol)
        if i["id"]:
            s = rec["sticks"].setdefault(i["id"], {})
            s.update(name=name, role="main", size=i["size"], seen=time.time())
            save(dir, rec)
    return rec


def known(dir, path):
    """(id, its record or None) for the USB at PATH."""
    rec, i = migrate(dir), info(path)
    return i["id"], rec["sticks"].get(i["id"]) if i["id"] else None


def allowed(dir, path, vol=None):
    """True when The Crate may write on the USB at PATH: Main or kept. With no roles yet and no USB chosen, only a
    folder off the volumes (a test, a local folder) is allowed."""
    if not path:
        return False
    rec = migrate(dir, vol)
    if not rec["sticks"]:
        name = read(dir, "usb.txt")
        r = root(path, vol)
        if name:  # chosen by name, its id not taken yet (it wasn't plugged in at first run): that name only
            return any(os.path.basename(q) == name for q in ups(r))
        return not (r.startswith("/Volumes/") or r.startswith(os.path.abspath(base(vol)) + os.sep))
    i = info(path, vol)
    s = rec["sticks"].get(i["id"]) if i["id"] else None
    if not s and i["id"].startswith("path:"):  # (off the volumes: a folder inside a known one is that one)
        s = next((rec["sticks"][k] for k in ("path:" + q for q in ups(i["id"][5:])) if k in rec["sticks"]), None)
    return bool(s and s.get("role") in ("main", "keep"))


def guard(dir, path, what, vol=None):
    """allowed(), and a line in dj.log when it isn't: nothing is written there."""
    if allowed(dir, path, vol):
        return True
    try:
        with open(os.path.join(dir, "dj.log"), "a") as f:
            f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")}  USB GUARD: {what} left "{os.path.basename(root(path))}" '
                    "alone: it isn't your main USB or one you keep up to date\n")
    except OSError:
        pass
    return False


def touch(dir, path, vol=None):
    """Notes a USB's name and when it was last used (each write run), for the page."""
    rec, i = load(dir), info(path, vol)
    s = rec["sticks"].get(i["id"])
    if s:
        s.update(name=os.path.basename(root(path, vol)), seen=time.time(), size=i["size"] or s.get("size", 0))
        save(dir, rec)


def main_name(dir, vol=None):
    """The name Main is plugged in under now (a second stick with its name makes it "Lexar 1"): usb.txt follows
    it. Main not plugged in: usb.txt's name, for the page and the log. No usb.txt: no main USB chosen."""
    rec, name = migrate(dir, vol), read(dir, "usb.txt")
    m = main_id(rec)
    if not m or not name:
        return name
    for v, p in plugged(vol):
        if info(p, vol)["id"] == m:
            if v != name:
                with open(os.path.join(dir, "usb.txt"), "w") as f:
                    f.write(v)
                rec["sticks"][m]["name"] = v
                save(dir, rec)
            return v
    return rec["sticks"][m].get("name") or name


def main_in(dir, vol=None):
    """Main's path when it's plugged in, else "" (and "" with no usb.txt: no main USB chosen)."""
    m = main_id(migrate(dir, vol))
    if not read(dir, "usb.txt"):
        return ""
    if not m:
        name = read(dir, "usb.txt")
        at = os.path.join(base(vol), name) if name else ""
        return at if at and os.path.isdir(at) else ""
    return next((p for _, p in plugged(vol) if info(p, vol)["id"] == m), "")


def target(dir, vol=None):
    """The USB this run writes to: CRATE_USB (one usb.sh was started for), else Main's name now."""
    return os.environ.get("CRATE_USB") or main_name(dir, vol)


def kept(dir, vol=None):
    """The kept USBs plugged in now: [(name, path)]."""
    rec = migrate(dir, vol)
    ids = {i for i, s in rec["sticks"].items() if s.get("role") == "keep"}
    if not ids:
        return []
    return [(v, p) for v, p in plugged(vol) if info(p, vol)["id"] in ids]


def set_role(dir, path, role, vol=None):
    """Your press: Use as main (the old Main is then left alone until you choose it again in Options), Also keep up
    to date, or Ignore."""
    if role not in ROLES:
        raise ValueError(role)
    rec, i = migrate(dir, vol), info(path, vol)
    if not i["id"]:
        raise ValueError("no id")
    name = os.path.basename(root(path, vol))
    if role == "main":
        for s in rec["sticks"].values():
            if s.get("role") == "main":
                s["role"] = "off"
        with open(os.path.join(dir, "usb.txt"), "w") as f:
            f.write(name)
    s = rec["sticks"].setdefault(i["id"], {})
    s.update(name=name, role=role, size=i["size"] or s.get("size", 0), seen=time.time())
    save(dir, rec)
    return i["id"]


def rekey(dir, old, path, vol=None):
    """The same stick with a new id (erased and rebuilt: a new volume id): its role carries over."""
    rec, i = load(dir), info(path, vol)
    if not old or not i["id"] or old == i["id"] or old not in rec["sticks"]:
        return
    rec["sticks"][i["id"]] = dict(rec["sticks"].pop(old), name=os.path.basename(root(path, vol)), size=i["size"])
    save(dir, rec)


def no_main(dir):
    """No USB chosen on the page any more: the one that was Main is left alone from now on."""
    rec = load(dir)
    for s in rec["sticks"].values():
        if s.get("role") == "main":
            s["role"] = "off"
    save(dir, rec)


def set_by_id(dir, uid, role):
    """Options: a USB's role changed (or forgotten: role None) by its id, plugged in or not."""
    rec = migrate(dir)
    if uid not in rec["sticks"]:
        return False
    if role is None:
        if rec["sticks"][uid].get("role") == "main":
            return False  # (Main is changed by making another USB Main)
        del rec["sticks"][uid]
    elif role == "main":
        for s in rec["sticks"].values():
            if s.get("role") == "main":
                s["role"] = "off"
        rec["sticks"][uid]["role"] = "main"
        with open(os.path.join(dir, "usb.txt"), "w") as f:
            f.write(rec["sticks"][uid].get("name") or "")
    elif role in ROLES:
        if rec["sticks"][uid].get("role") == "main":
            return False
        rec["sticks"][uid]["role"] = role
    else:
        return False
    save(dir, rec)
    return True


def when(t, now=None):
    """last used today / yesterday / on 3 Dec."""
    if not t:
        return ""
    now = now or time.time()
    a, b = time.localtime(t), time.localtime(now)
    days = (time.mktime(b[:3] + (0, 0, 0, 0, 0, -1)) - time.mktime(a[:3] + (0, 0, 0, 0, 0, -1))) // 86400
    if days <= 0:
        return "last used today"
    if days == 1:
        return "last used yesterday"
    return "last used " + time.strftime("%-d %b", a)


BADGE = {"main": "Main", "keep": "Backup"}


def label(name, s, clash):
    """How a USB is named on the page: Lexar · Main, and Lexar · 128 GB · Main when two share the name."""
    bits = [name]
    if clash and s and s.get("size"):
        bits.append(gb(s["size"]))
    if s and BADGE.get(s.get("role")):
        bits.append(BADGE[s["role"]])
    return " · ".join(bits)


def page(dir, vol=None):
    """For the page: {"sticks": [every USB known or plugged in], "new": [the plugged-in ones with no role yet]}.
    Each: id, name, role, badge, label, size, seen ("last used today"), in (plugged in), clash (another one has
    this name), other (a different USB from your main one with its name)."""
    rec = migrate(dir, vol)
    out, ids = [], set()
    for v, p in plugged(vol):
        i = info(p, vol)
        if not i["id"] or not i["usb"]:
            continue
        ids.add(i["id"])
        s = rec["sticks"].get(i["id"])
        out.append({"id": i["id"], "name": v, "role": (s or {}).get("role", ""), "size": i["size"],
                    "seenAt": (s or {}).get("seen", 0), "in": True})
    for uid, s in rec["sticks"].items():
        if uid not in ids:
            out.append({"id": uid, "name": s.get("name", ""), "role": s.get("role", ""), "size": s.get("size", 0),
                        "seenAt": s.get("seen", 0), "in": False})
    base_name = lambda n: n[:-2] if len(n) > 2 and n[-2] == " " and n[-1].isdigit() else n  # ("Lexar 1": Lexar)
    main = next((x for x in out if x["role"] == "main"), None)
    for x in out:
        x["clash"] = sum(1 for y in out if base_name(y["name"]) == base_name(x["name"])) > 1
        x["badge"] = BADGE.get(x["role"], "")
        x["label"] = label(base_name(x["name"]) if x["clash"] else x["name"], x, x["clash"])
        x["seen"] = when(x["seenAt"]) if x["clash"] else ""
        x["gb"] = gb(x["size"])
        x["other"] = bool(main and x is not main and not x["role"] and base_name(x["name"]) == base_name(main["name"]))
    new = [x for x in out if x["in"] and not x["role"]]
    return {"sticks": out, "new": new, "main": main["name"] if main else read(dir, "usb.txt")}


def new_line(x, main):
    """The one line for a USB with no role yet."""
    if x.get("other"):
        return f'This is a different USB from your main "{main}".'
    return f'New USB "{x["name"]}" plugged in.'


if __name__ == "__main__":
    cmd, d = sys.argv[1], sys.argv[2]
    if cmd == "main":
        print(main_name(d))
    elif cmd == "kept":
        for v, _ in kept(d):
            print(v)
    elif cmd == "ok":
        sys.exit(0 if guard(d, sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else "The copy") else 3)
    elif cmd == "touch":
        touch(d, sys.argv[3])
    elif cmd == "set":
        print(set_role(d, sys.argv[3], sys.argv[4]))
