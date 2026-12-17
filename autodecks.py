"""Update decks by itself. Every change the decks carry (a cue, a beat grid, smart cues, a genre, a playlist) is
noted here; the page then runs the deck update about a minute after the last one, so a burst of edits is one run.
With your main USB plugged in it all goes on right then. Without it the Mac's DJ apps still update, and the USB
part waits: noted as pending until your main USB is next plugged in (usb.sh runs the update after its backup and
says done() here). One run at a time is dj.py's own lock (.dj.lock, .dj-again).

decks-pending.json: {"n": changes waiting for the USB, "last": when the last one came, "running": {"at"},
"fail": {"at", "why"}, "done": when the USB last got everything, "rb": rekordbox was open on the last run}.
CLI: `autodecks.py run DIR OUT` (one update, then what it left), `done DIR` (usb.sh: the USB has it all),
`mark DIR KIND`."""
import fcntl
import json
import os
import subprocess
import sys
import time

FILE = "decks-pending.json"
QUIET = 60  # seconds after the last change before the update runs
# dj.log lines that mean the USB's part didn't go through (each writer says so there; dj.py never stops for one)
BAD = ("USB PROBLEM", "ENGINE PROBLEM", "SERATO PROBLEM", "REKORDBOX USB PROBLEM", "CUES PROBLEM")
HERE = os.path.dirname(os.path.abspath(__file__))


def load(dir):
    try:
        with open(os.path.join(dir, FILE)) as f:
            rec = json.load(f)
        if isinstance(rec, dict):
            return rec
    except (OSError, ValueError):
        pass
    return {}


def change(dir, fn):
    """Read, change and write the record under a lock (the page and a run may both write it)."""
    path = os.path.join(dir, FILE)
    with open(path + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        rec = load(dir)
        fn(rec)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(rec, f)
        os.replace(tmp, path)
        return rec


def mark(dir, kind="edit", now=None):
    """A change the decks carry has been made."""
    def fn(rec):
        rec["n"] = int(rec.get("n") or 0) + 1
        rec["last"] = now or time.time()
        kinds = rec.setdefault("kinds", {})
        kinds[kind] = kinds.get(kind, 0) + 1
    return change(dir, fn)


def due(dir, now=None, quiet=QUIET):
    """True once a minute has gone by since the last change (the update can run)."""
    rec = load(dir)
    return bool(rec.get("n")) and (now or time.time()) - float(rec.get("last") or 0) >= quiet


def done(dir, upto=None):
    """The main USB has every change made up to the run's start (upto: the count then; changes made during the run
    stay pending for the next one)."""
    def fn(rec):
        left = int(rec.get("n") or 0) - (int(upto) if upto is not None else int(rec.get("n") or 0))
        rec["n"] = max(left, 0)
        if not rec["n"]:
            rec.pop("kinds", None)
        rec["done"] = time.time()
        rec.pop("fail", None)
    return change(dir, fn)


def problems(text):
    """The first line that says the USB's part didn't go through, in plain words ("" when none)."""
    for line in text.splitlines():
        for b in BAD:
            if b in line:
                why = line.split(b, 1)[1].lstrip(" :")
                return why.split(": ", 1)[-1].strip() if why.startswith("on ") else why.strip()
    return ""


def finish(dir, upto, rc, new_log, main_in, rb_open):
    """What a run left: done (main USB in, nothing went wrong), pending (USB out), or one failure to show."""
    why = problems(new_log) if rc in (0, None) else (problems(new_log) or "the update stopped before it finished")
    if rc == 75:  # (it waited its whole time for another run: that run carries these changes)
        why = ""

    def fn(rec):
        rec.pop("running", None)
        rec["rb"] = bool(rb_open)
        if why:
            rec["fail"] = {"at": time.time(), "why": why[:200]}
        else:
            rec.pop("fail", None)
    rec = change(dir, fn)
    if not why and main_in and rc == 0:
        rec = done(dir, upto)
    return rec


def run(dir, out, py=None):
    """One deck update (dj.py), then the record says how it went."""
    upto = int(load(dir).get("n") or 0)
    change(dir, lambda r: r.update(running={"at": time.time()}))
    logf = os.path.join(dir, "dj.log")
    start = os.path.getsize(logf) if os.path.isfile(logf) else 0
    rc = None
    try:
        rc = subprocess.run([py or sys.executable, os.path.join(HERE, "dj.py"), dir, out],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL).returncode
    finally:
        try:
            with open(logf, errors="replace") as f:
                f.seek(start)
                new = f.read()
        except OSError:
            new = ""
        import usbroles
        try:
            here = bool(usbroles.main_in(dir))
        except Exception:
            here = False
        finish(dir, upto, rc if rc is not None else 1, new, here, rb())
    return rc


def rb():
    try:
        return subprocess.run(["/usr/bin/pgrep", "-x", "rekordbox"], capture_output=True).returncode == 0
    except OSError:
        return False


def status(dir, main_in, main="", new_songs=0):
    """The page's one line, and the alert when an update failed: {"say", "busy", "fail"}."""
    rec = load(dir)
    n = int(rec.get("n") or 0)
    if rec.get("running") and time.time() - float(rec["running"].get("at") or 0) < 3600:
        return {"say": "Updating your decks…", "busy": True, "fail": ""}
    fail = (rec.get("fail") or {}).get("why", "")
    if fail:
        return {"say": "", "busy": False, "fail": "Couldn't update your decks: " + fail.rstrip(".") + "."}
    if n and not main_in:
        what = f"{n} change{'s' if n != 1 else ''}"
        if new_songs:
            what += f" and {new_songs} new song{'s' if new_songs != 1 else ''}"
        return {"say": f"{what} go on {('“' + main + '”') if main else 'your USB'} next time you plug it in",
                "busy": False, "fail": ""}
    if n:
        return {"say": "Updating your decks in a moment", "busy": False, "fail": ""}
    if rec.get("rb"):
        return {"say": "Decks up to date. rekordbox catches up when you close it", "busy": False, "fail": ""}
    return {"say": "Decks up to date", "busy": False, "fail": ""}


if __name__ == "__main__":
    cmd, d = sys.argv[1], sys.argv[2]
    if cmd == "run":
        rc = run(d, sys.argv[3])
        sys.exit(0 if rc in (0, 75) else 1)
    elif cmd == "done":
        done(d)
    elif cmd == "mark":
        mark(d, sys.argv[3] if len(sys.argv) > 3 else "edit")
