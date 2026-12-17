"""What waits for rekordbox to close: the songs whose USB library rows (rekordbox_usb.py) or cues (cues.py) can't be
written while it's open. Everything that is safe is done first; this only says what's left, once.

  - begin(dir, stick): at the start of each dj.py run. Counts belong to one stick: another stick (or none, or one
    held at the ask gate) starts from nothing, and a part whose step didn't run this time counts as 0.
  - put(dir, part, songs): each run says how many songs its part leaves waiting ("usb", "cues"); 0 when none.
  - told(dir, open): at the end of a dj.py run. rekordbox open and songs waiting: one Mac notice ("Close rekordbox
    to finish your USB"), again only when more songs wait than when it last said so. rekordbox closed and nothing
    waiting after a notice: "USB ready".
  - view(dir): what the page's banner shows ({} when nothing waits). later(dir): "Later" on the banner, which
    stays hidden until more songs wait.
  - swapped(dir, n): analysis files of n songs were mended on the USB while rekordbox was open (rekordbox_usb.mend).
    rekordbox read the old ones when it showed those songs and keeps showing them (blank waveform, no cues) until it
    is restarted; it has no way to be told to read them again. So: one Mac notice, and the banner offers "Restart
    rekordbox": asked to quit as Cmd+Q would (it saves first), the USB finished at once (app.rekordbox_closes), and
    rekordbox opened again by told() at the end of that run (again(dir), only within AGAIN of the press, never
    once it was seen still open QUIT seconds after: still()). Closed
    since, it reads the new files when it opens: the count goes.
Kept in rekordbox-waiting.json. Standard library only."""
import json, os, subprocess, time

FILE = "rekordbox-waiting.json"
AGAIN = 60 * 60  # (seconds: "Restart rekordbox" opens it again only after a run finishing within this of the press)
RB = "com.pioneerdj.rekordboxdj"


def load(dir):
    try:
        with open(os.path.join(dir, FILE)) as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def save(dir, data):
    path = os.path.join(dir, FILE)
    with open(path + ".tmp", "w") as f:
        json.dump(data, f, indent=0, sort_keys=True)
    os.replace(path + ".tmp", path)


def begin(dir, stick):
    data = load(dir)
    if data.get("stick", "") != stick:
        data["parts"], data["stick"] = {}, stick
    data["now"] = []
    save(dir, data)


def put(dir, part, songs):
    if os.environ.get("CRATE_USB_ROLE") == "keep":  # (a USB you keep up to date's run: these counts are Main's)
        return
    data = load(dir)
    parts = data.setdefault("parts", {})
    if "now" in data and part not in data["now"]:
        data["now"].append(part)
    elif parts.get(part, 0) == songs:
        return
    parts[part] = songs
    if songs and not data.get("since"):
        data["since"] = int(time.time())
    save(dir, data)


def total(data):
    return max((data.get("parts") or {}).values() or [0])  # (the same songs wait in both parts, mostly)


def notify(title, text):
    try:
        subprocess.run(["/usr/bin/osascript", "-e", f"display notification {json.dumps(text)} with title "
                        f"{json.dumps(title)}"], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        pass


def words(n):
    return f"{n} song{'s' * (n != 1)} waiting for waveforms and cues."


def reopen():
    try:
        subprocess.run(["/usr/bin/open", "-b", RB], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


def told(dir, rb_open, plugged=True, say=notify, open_rb=reopen):
    """The notice for this run, if one is due: what was said ("" when nothing). The USB taken out: nothing waits
    on it any more, and nothing is said. rekordbox closed: what it showed stale is gone, and after "Restart
    rekordbox" it is opened again here, once The Crate's run is done."""
    data = load(dir)
    if "now" in data:  # (a part this run didn't reach waits on nothing now)
        ran = data.pop("now")
        data["parts"] = {p: n for p, n in (data.get("parts") or {}).items() if p in ran}
        save(dir, data)
    if not rb_open and (data.get("stale") or data.get("again")):  # (closed: it reads the mended files when it opens)
        if data.get("again") and time.time() - data["again"] < AGAIN:
            open_rb()
        for k in ("stale", "staleLater", "again"):
            data.pop(k, None)
        save(dir, data)
    elif rb_open:
        still(dir, data)
    if not plugged:
        if data.get("parts") or data.get("since"):
            save(dir, {"stick": data.get("stick", "")})
        return ""
    n = total(data)
    if rb_open and n > data.get("told", 0):
        say("Close rekordbox to finish your USB", words(n))
        data["told"] = n
        save(dir, data)
        return "close"
    if not n and (data.get("told") or data.get("since")):
        if data.get("told"):
            say("USB ready", "Waveforms, grids and cues are all on your USB.")
        save(dir, {"parts": data.get("parts") or {}, "stick": data.get("stick", "")})
        return "ready" if data.get("told") else ""
    return ""


def view(dir, rb_open):
    """{"songs": n, "open": bool} for the page's banner, or {} when nothing waits or "Later" was pressed for it.
    With "stale": songs rekordbox shows from before a mend until it is restarted (swapped())."""
    data = load(dir)
    n, old = total(data), (data.get("stale", 0) if rb_open else 0)
    if old and old <= data.get("staleLater", 0):
        old = 0
    if n and rb_open and data.get("later", 0) >= n:
        n = 0
    if not (n or old):
        return {}
    out = {"songs": n or old, "open": rb_open, "text": words(n) if n else ""}
    if not n:
        out["restart"] = True  # (only the stale view: the banner says Restart rekordbox)
    if old:
        out["stale"] = old
        out["text"] = (out["text"] + " " if out["text"] else "") + stale_words(old)
    return out


def stale_words(n):
    return (f"{n} song{'s’' if n != 1 else '’s'} waveform and cues were mended on your USB while rekordbox was open: "
            f"rekordbox shows the old {'ones' if n != 1 else 'one'} until it's restarted.")


def swapped(dir, n, say=notify):
    """n songs' analysis files mended on the USB while rekordbox was open. One Mac notice per rekordbox session."""
    if not n or not dir:
        return
    data = load(dir)
    if not data.get("stale"):
        say("Restart rekordbox to see the mended waveforms", stale_words(n))
    data["stale"] = data.get("stale", 0) + n
    save(dir, data)


def still(dir, data=None):
    """rekordbox still open QUIT seconds after Restart was pressed (its quit cancelled, or opened again by him): it
    is not opened again later by itself. app.rekordbox_closes asks this every 30 s while it's open."""
    data = load(dir) if data is None else data
    if data.get("again") and time.time() - data["again"] > QUIT:
        data.pop("again")
        save(dir, data)


QUIT = 120  # (seconds rekordbox gets to quit after Restart rekordbox)


def again(dir):
    """The banner's Restart rekordbox: open it again after the run its closing starts (told())."""
    data = load(dir)
    data["again"] = int(time.time())
    save(dir, data)


def later(dir):
    data = load(dir)
    data["later"] = total(data)
    data["staleLater"] = data.get("stale", 0)
    save(dir, data)
