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
Kept in rekordbox-waiting.json. Standard library only."""
import json, os, subprocess, time

FILE = "rekordbox-waiting.json"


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


def told(dir, rb_open, plugged=True, say=notify):
    """The notice for this run, if one is due: what was said ("" when nothing). The USB taken out: nothing waits
    on it any more, and nothing is said."""
    data = load(dir)
    if "now" in data:  # (a part this run didn't reach waits on nothing now)
        ran = data.pop("now")
        data["parts"] = {p: n for p, n in (data.get("parts") or {}).items() if p in ran}
        save(dir, data)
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
    """{"songs": n, "open": bool} for the page's banner, or {} when nothing waits or "Later" was pressed for it."""
    data = load(dir)
    n = total(data)
    if not n or (rb_open and data.get("later", 0) >= n):
        return {}
    return {"songs": n, "open": rb_open, "text": words(n)}


def later(dir):
    data = load(dir)
    data["later"] = total(data)
    save(dir, data)
