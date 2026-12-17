"""The lock files The Crate's runs share (.dj.lock above all: the deck runs' lock), taken one way everywhere.

  again    a process that already holds a lock file and asks for it again (a step inside a step) gets the hold it
           has, never a second open of the file: flock counts each open file apart, even in one process, so a second
           open asking for it exclusive waits on the first one forever. That is what stuck a USB run for 24 hours
           (Dec 16-17): health.py held .dj.lock shared for a write step and usb_dedupe.merge, inside that step, asked
           for it exclusive on a second open; every deck run then queued behind it. Shared asked under exclusive:
           held as it is. Exclusive asked under shared: the same open file is raised to exclusive (only when it can
           be, so the shared hold is never let go meanwhile) and lowered back when that inner step ends.
  bounded  no wait is forever: it tries every fifth of a second for WAIT seconds (5 minutes; CRATE_LOCK_WAIT, in
           seconds, sets it), then the step gives up (Busy) with one plain line in dj.log, and the run goes on.

Per process: threads of one process share its holds, as they share its open files."""
import contextlib, errno, fcntl, os, threading, time

WAIT = float(os.environ.get("CRATE_LOCK_WAIT") or 300)
TRY = 0.2
LIBRARY = "another run held the library"
_mine = {}  # real path: {"file": the open file, "ex": held exclusive, "depth": holds open}
_guard = threading.Lock()


class Busy(Exception):
    """The lock stayed taken for the whole wait: this step gives up. why: what dj.log was told."""

    def __init__(self, why):
        super().__init__(why)
        self.why = why


def log(dir, text):
    try:
        with open(os.path.join(dir, "dj.log"), "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass


def _take(f, mode, wait):
    """flock without blocking, again and again until it's had or the wait is over. True when had."""
    end = time.monotonic() + max(0.0, wait)
    while True:
        try:
            fcntl.flock(f, mode | fcntl.LOCK_NB)
            return True
        except OSError as e:
            if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EINTR):
                raise
        left = end - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(TRY, left))


def _gave_up(path, wait, what, by):
    span = f"{round(wait / 60)} minutes" if wait >= 90 else f"{wait:g} seconds"
    why = f"{by} for {span}; it tries again next run"
    if what:
        log(os.path.dirname(os.path.abspath(path)), f"{what} couldn't start: {why}")
    return Busy(why)


def acquire(path, exclusive=False, wait=None, what="", by=LIBRARY):
    """Takes the lock file at path (shared, or exclusive). Returns what release() lets go of. Raises Busy when it
    stayed taken for `wait` seconds (WAIT if None; 0: one try), after logging "<what> couldn't start: ..." to dj.log
    beside the lock (nothing logged when what is empty)."""
    key = os.path.realpath(path)
    wait = WAIT if wait is None else wait
    with _guard:
        have = _mine.get(key)
        if have and (have["ex"] or not exclusive):
            have["depth"] += 1
            return key, False
    if have:  # held shared here, asked for exclusive: the same open file is raised
        if not _take(have["file"], fcntl.LOCK_EX, wait):
            raise _gave_up(path, wait, what, by)
        with _guard:
            have["ex"] = True
            have["depth"] += 1
        return key, True
    f = open(path, "a")
    try:
        if not _take(f, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH, wait):
            raise _gave_up(path, wait, what, by)
    except BaseException:
        f.close()
        raise
    with _guard:
        _mine[key] = {"file": f, "ex": exclusive, "depth": 1}
    return key, False


def release(token):
    key, raised = token
    with _guard:
        have = _mine.get(key)
        if not have:
            return
        have["depth"] -= 1
        if have["depth"] <= 0:
            del _mine[key]
            try:
                fcntl.flock(have["file"], fcntl.LOCK_UN)
            finally:
                have["file"].close()
        elif raised:  # back to the shared hold the outer step had (lowering never waits)
            try:
                fcntl.flock(have["file"], fcntl.LOCK_SH | fcntl.LOCK_NB)
                have["ex"] = False
            except OSError:
                pass


def holding(path):
    """"ex", "sh" or "" for this process's hold on the lock file at path."""
    with _guard:
        have = _mine.get(os.path.realpath(path))
    return "" if not have else "ex" if have["ex"] else "sh"


@contextlib.contextmanager
def held(path, exclusive=False, wait=None, what="", by=LIBRARY):
    """acquire() for a with block: raises Busy at its start when the lock stayed taken."""
    token = acquire(path, exclusive, wait, what, by)
    try:
        yield
    finally:
        release(token)


@contextlib.contextmanager
def step(path, exclusive=False, wait=None, what="", by=LIBRARY):
    """For one step that may simply be left out: yields True with the lock held, False (and holds nothing) when it
    stayed taken for the whole wait."""
    try:
        token = acquire(path, exclusive, wait, what, by)
    except Busy:
        yield False
        return
    try:
        yield True
    finally:
        release(token)
