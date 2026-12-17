#!/usr/bin/env python3
"""The Crate cloud, the Mac's side: off unless connected. Connecting shows a code to type on the cloud's own page
(signed in there with Apple, Google or an email link); the Mac then keeps a token of its own (cloud-token, mode
600) and never a password. Each run takes the phone's edits made in the cloud through phone.sync (as if the phone
had sent them here), then sends what changed: each song's details, cues, grid, smart cues, waveform and a small
AAC copy (phone.aac). Only changed songs are sent; a song's audio only when its file changed. Standard library only.
"""
import hashlib
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import phone

CONF = "cloud.json"   # {"on", "url", "email", "bytes", "quota", "seq", "sent": {rel: hash}, "media": {rel: {...}}}
TOKEN = "cloud-token"
def _default_url():
    """The cloud's address: CRATE_CLOUD, else cloud-url.txt beside this file (cloud/deploy.sh writes it), else the
    local test one."""
    if os.environ.get("CRATE_CLOUD"):
        return os.environ["CRATE_CLOUD"]
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "cloud-url.txt")) as f:
            got = f.read().strip()
        if got.startswith("https://"):
            return got
    except OSError:
        pass
    return "http://localhost:8787"


URL = _default_url()
# A git install has no cloud-url.txt (it is never in git: the address would be public there). It looks the address up
# once where Michael publishes it after a deploy, beside the app's releases:
#   gh release create cloud ../cloud-url.txt --repo MichaelTranB/soundcloud-sync --title "The Crate cloud" --notes ""
# and keeps it in its own folder. (The Mac app has it inside: mac/build-app.sh copies it in.)
RELEASE = "https://github.com/MichaelTranB/soundcloud-sync/releases/download/cloud/cloud-url.txt"
KEPT = "cloud-url.txt"


def _kept(dir):
    try:
        with open(os.path.join(dir, KEPT)) as f:
            got = f.read(300).strip().rstrip("/")
        return got if _published(got) else None
    except OSError:
        return None


def _published(url):
    return bool(re.fullmatch(r"https://[a-z0-9-]+(\.[a-z0-9-]+)+", url or ""))


def find(dir, timeout=10):
    """The cloud's address with nothing to paste: the one that came with the app, else the one looked up before, else
    the published one (kept). None when there is none yet or no connection."""
    if URL.startswith("https://"):
        return URL
    if token(dir):  # connected: its address stays the one its token came from (never one looked up since)
        return _base(dir)
    got = _kept(dir)
    if got:
        return got
    try:
        with urllib.request.urlopen(RELEASE, timeout=timeout) as r:  # (no token, no account: a public file)
            got = r.read(300).decode("utf-8", "replace").strip().rstrip("/")
    except Exception:
        return None
    if not _published(got):
        return None
    tmp = os.path.join(dir, KEPT + ".tmp")
    with open(tmp, "w") as f:
        f.write(got + "\n")
    os.replace(tmp, os.path.join(dir, KEPT))
    return got


def _base(dir):
    return load(dir).get("url") or _kept(dir) or URL
BATCH = 20
_lock = threading.Lock()   # one run at a time
_conf = threading.RLock()  # cloud.json: every read-change-write under this (the run, the page and a connect)
SKIP_DAYS = 1              # a song the cloud refused (too large, the plan's song limit) is tried again after this
GONE_MAX, GONE_SHARE = 50, 0.2  # songs taken out of the cloud in one run: at most this many, and this share of them


class CloudError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status = status


def _path(dir, name):
    return os.path.join(dir, name)


def load(dir):
    try:
        with open(_path(dir, CONF)) as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def save(dir, c):
    with _conf:
        fd, tmp = tempfile.mkstemp(prefix=".cloud-", dir=dir)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(c, f)
            os.replace(tmp, _path(dir, CONF))
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(tmp)
            raise


@contextlib.contextmanager
def change(dir):
    """cloud.json read, changed in the with-block and written back, with no other thread in between."""
    with _conf:
        c = load(dir)
        yield c
        save(dir, c)


def token(dir):
    try:
        with open(_path(dir, TOKEN)) as f:
            return f.read().strip()
    except OSError:
        return ""


def _keep_token(dir, tok):
    p = _path(dir, TOKEN)
    fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok)
    os.replace(p + ".tmp", p)


def _drop_token(dir):
    try:
        os.remove(_path(dir, TOKEN))
    except OSError:
        pass


def _address_ok(url):
    u = urllib.parse.urlparse(url)
    return (u.scheme == "https" and bool(u.hostname)) or (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # a redirect is an error: the token never follows one to another address
        return None


_open = urllib.request.build_opener(_NoRedirect).open


def api(dir, method, path, body=None, raw=None, url=None, auth=True, timeout=60):
    """One call to the cloud; its JSON answer, or CloudError with what the cloud said."""
    base = (url or _base(dir)).rstrip("/")
    if not _address_ok(base):
        raise CloudError(400, "That isn't a cloud address.")
    req = urllib.request.Request(base + path, method=method)
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    if data is not None:
        req.add_header("Content-Length", str(len(data)))
    if auth:
        tok = token(dir)
        if not tok:
            raise CloudError(401, "This Mac isn't connected.")
        req.add_unredirected_header("Authorization", "Bearer " + tok)
    try:
        with _open(req, data=data, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error") or e.reason
        except ValueError:
            msg = e.reason
        raise CloudError(e.code, str(msg))
    except (urllib.error.URLError, OSError) as e:
        raise CloudError(0, "The cloud can't be reached right now.") from e


# ---- connecting --------------------------------------------------------------------------------------------------

def connect_start(dir, url=None, label=None):
    """A code to type on the cloud's page: {code, link}. The Mac then collects its token (connect_wait)."""
    url = (url or load(dir).get("url") or find(dir) or URL).strip()
    u = urllib.parse.urlparse(url)
    url = f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else url.rstrip("/")  # (an invite link pasted whole: its site)
    if not _address_ok(url):
        raise CloudError(400, "That isn't a cloud address.")
    got = api(dir, "POST", "/auth/device", {"label": label or os.uname().nodename[:60]}, url=url, auth=False)
    with change(dir) as c:
        # (the address is kept only with the code: this Mac's token never goes to a new address before its own token does)
        c["pending"] = {"device": got["device_code"], "code": got["user_code"], "until": time.time() + 600, "url": url}
    return {"code": got["user_code"], "link": f"{url}/link"}  # (the code is typed there, never carried in the link)


def waiting(dir):
    """True while a connect's code is still good (app.py picks the wait up again after a restart)."""
    p = load(dir).get("pending") or {}
    return bool(p) and time.time() < p.get("until", 0) and not token(dir)


def connect_wait(dir, every=5):
    """Collects the token once the code is typed in (up to its 10 minutes); True when connected."""
    while True:
        p = load(dir).get("pending") or {}
        if not p or time.time() > p.get("until", 0):
            return False
        try:
            got = api(dir, "POST", "/auth/device/token", {"device_code": p["device"]}, url=p.get("url"), auth=False)
        except CloudError as e:
            if e.status == 400 and str(e) not in ("pending", "slow_down"):  # expired or used
                with change(dir) as c:
                    c.pop("pending", None)
                return False
            got = {"error": str(e)}
        if got.get("token"):
            if p.get("url") and p["url"] != _base(dir):  # another address: the old token never goes there
                _drop_token(dir)
            with change(dir) as c:  # (the token is kept with the address it came from: nothing found later moves it)
                c["url"] = p.get("url") or _base(dir)
            _keep_token(dir, got["token"])
            try:
                who = api(dir, "GET", "/api/mac/state").get("email", "")
            except CloudError:
                who = None
            with change(dir) as c:
                c.pop("pending", None)
                c.update(on=True, error="")
                # the same account again keeps where it was in the phone's edits (none taken twice); another starts over
                if who is None or who != c.get("account"):
                    if c.get("held"):  # (another account's, or one that can't be told: never put in this one)
                        _log(dir, f"cloud: {len(c['held'])} phone edits kept for the account before let go")
                    c.update(sent={}, media={}, seq=0, skip={}, held=[])
                if who:
                    c["account"] = who
            return True
        time.sleep(every * (2 if got.get("error") == "slow_down" else 1))


def disconnect(dir):
    """This Mac leaves the cloud: its token is ended there and forgotten here. The songs in the cloud stay."""
    try:
        api(dir, "POST", "/api/mac/signout", {})
    except CloudError:
        pass
    _drop_token(dir)
    with change(dir) as c:  # (seq and account stay: connecting this account again takes no edit twice)
        for k in ("on", "pending", "email", "sent", "media", "skip", "wait", "full", "asks", "asks_seen"):
            c.pop(k, None)


def status(dir):
    c = load(dir)
    p = c.get("pending") or {}
    return {"connected": bool(token(dir)), "on": bool(c.get("on")) and bool(token(dir)), "url": c.get("url") or _kept(dir) or URL,
            "email": c.get("email", ""), "bytes": c.get("bytes", 0),
            "quota": c.get("quota", 0), "songs": len(c.get("sent") or {}), "error": c.get("error", ""),
            "note": "" if c.get("audio", True) else OFF,
            "cost": c.get("cost"),  # (this month's estimate against the account's limit: {usd, cap, warn, limited, asked})
            "asks": c.get("asks") or [],  # (the administrator only: who asked for more, each with Give $5 more)
            "last": c.get("last", 0), "busy": _lock.locked(),
            "code": p.get("code") if p and time.time() < p.get("until", 0) else ""}


# ---- a run -------------------------------------------------------------------------------------------------------

OFF = "Songs stay on your own Mac and iCloud; their cues, waveforms and playlists are in the cloud."


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _sig(path):
    st = os.stat(path)
    return f"{st.st_size}:{int(st.st_mtime)}"


def _cover(path):
    """The song's cover as a 300 px JPEG (ffmpeg, as for the AAC copy), or None."""
    exe = phone.ffmpeg()
    if not exe:
        return None
    tmp = tempfile.mkdtemp(prefix="crate-c-")
    out = os.path.join(tmp, "c.jpg")
    try:
        subprocess.run([exe, "-nostdin", "-v", "error", "-i", path, "-an", "-frames:v", "1", "-vf",
                        "scale=300:300:force_original_aspect_ratio=increase,crop=300:300", "-q:v", "4", out],
                       capture_output=True, timeout=60)
        with open(out, "rb") as f:
            return f.read() or None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def ask(dir):
    """Ask for more: one press keeps the request in the cloud for its administrator (one a day). Its words back."""
    r = api(dir, "POST", "/api/mac/ask", {})
    with change(dir) as c:
        if isinstance(c.get("cost"), dict):
            c["cost"] = {**c["cost"], "asked": True}
    return r.get("text") or ""


def give(dir, id, usd=5):
    """The administrator's Give $5 more: the account's monthly limit raised (as ./deploy.sh extend) and its request
    closed. The new limit back."""
    r = api(dir, "POST", "/api/mac/admin/give", {"id": id, "usd": usd})
    with change(dir) as c:
        c["asks"] = r.get("asks") or []
    return r.get("cap")


def _notify(dir, asks):
    """A macOS notification for each request for more not seen before (the administrator's Mac, on its 10-minute
    check). Shown once each; a notification that can't be shown is logged, never stops the run."""
    seen = list(load(dir).get("asks_seen") or [])
    new = [a for a in asks if isinstance(a, dict) and f"{a.get('id')}:{a.get('day')}" not in seen]
    for a in new:
        line = str(a.get("line") or "Someone asked for more")[:200]
        q = lambda t: '"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"'  # (an AppleScript string)
        try:
            subprocess.run(["osascript", "-e", f"display notification {q(line)} with title {q('The Crate')}"],
                           timeout=10, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            _log(dir, f"CLOUD PROBLEM: a notification could not be shown ({e!r})")
    if new:
        with change(dir) as c:
            c["asks_seen"] = (seen + [f"{a.get('id')}:{a.get('day')}" for a in new])[-200:]
    return len(new)


def _upload(dir, have, data, kind):
    s = _sha(data)
    if s not in have:
        api(dir, "PUT", f"/api/mac/blob?sha={s}&kind={kind}", raw=data, timeout=600)
        have.add(s)
    return s


def run(dir, songs, current, keyed, extra, lists=None):
    """One run when on: the phone's cloud edits in, then what changed out. songs(): the phone's song list
    ({songs, liked}); current/keyed: phone.sync's; extra(rel): {path, shift, grid, smart, wave()} (wave only called
    when the file changed); lists(): the decks' playlists for the phone's filter. True when a song's cues changed here."""
    if not _lock.acquire(blocking=False):
        return False
    try:
        c = load(dir)
        if not c.get("on") or not token(dir):
            return False
        try:
            changed = _run(dir, songs, current, keyed, extra, lists)
            with change(dir) as c:
                c["last"] = time.time()  # (the run's own end wrote its error, or none)
            return changed
        except CloudError as e:
            with change(dir) as c:
                c["error"] = "This Mac was signed out of the cloud. Connect it again." if e.status == 401 else str(e)
            return False
        except Exception as e:  # never silent: on the page and in cloud.log
            _log(dir, f"CLOUD PROBLEM: the run stopped ({e!r})")
            with change(dir) as c:
                c["error"] = "Something went wrong sending to the cloud. It's in cloud.log."
            return False
    finally:
        _lock.release()


def _gone(dir, server, here):
    """The cloud's songs no longer in this Mac's list, to take out of the cloud; none when that's too many at once.
    A list that comes back empty or mostly gone (the music drive unmounted, a library half read) would otherwise take
    every song out of the cloud, and every phone would then let its offline copies go. So none go, and it's logged,
    when the list is empty, or more than GONE_MAX songs or GONE_SHARE of the cloud's (beyond two) would go in one run;
    they go once the list has them back, or by hand."""
    gone = [rel for rel in server if rel not in here]
    if gone and (not here or len(gone) > GONE_MAX or (len(gone) > 2 and len(gone) > GONE_SHARE * len(server))):
        _log(dir, f"CLOUD PROBLEM: {len(gone)} of the cloud's {len(server)} songs are missing from this Mac's list "
                  f"({len(here)} songs); none taken out of the cloud (is the music drive there?)")
        return []
    return gone


def _log(dir, line):
    try:
        with open(os.path.join(dir, "cloud.log"), "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
    except OSError:
        pass


def _run(dir, songs, current, keyed, extra, lists=None):
    st = api(dir, "GET", "/api/mac/state")
    with change(dir) as c:
        if not token(dir):  # (Leave pressed while this ran: nothing more is written)
            return False
        c.update(email=st.get("email", ""), bytes=st.get("bytes", 0), quota=st.get("quota", 0), cost=st.get("cost"),
                 asks=st.get("asks") or [])
        if st.get("email"):
            c["account"] = st["email"]
    if st.get("asks"):
        _notify(dir, st["asks"])

    # 1. the phone's edits made in the cloud, merged here as phone.sync does for the phone itself. One for a song not
    # on this Mac now (deleted, or not back yet) is kept (held) and tried again each run: never dropped.
    seq, changed = int(load(dir).get("seq") or 0), False
    held = [e for e in load(dir).get("held") or [] if isinstance(e, dict)]
    while True:
        got = api(dir, "GET", f"/api/mac/edits?since={seq}")
        edits = got.get("edits") or []
        if edits or held:
            batch = held + [{k: e.get(k) for k in ("id", "f", "t", "base", "pads", "mem")} for e in edits]
            bad = set()
            try:
                res = phone.sync(dir, batch, current, keyed)
                bad = set(res.get("bad") or [])
            except Exception:  # one odd edit never holds up the rest: each on its own, a bad one logged and passed
                res = {"files": []}
                for e in batch:
                    try:
                        one = phone.sync(dir, [e], current, keyed)
                        res["files"] += one.get("files") or []
                        bad |= set(one.get("bad") or [])
                    except Exception as err:
                        _log(dir, f"CLOUD PROBLEM: a phone edit to {e.get('f')!r} could not be read ({err!r}); passed over")
            changed = changed or bool(res.get("files"))
            was = {e["id"] for e in held}
            held = [e for e in batch if e.get("id") in bad]
            for e in held:
                if e["id"] not in was:
                    _log(dir, f"cloud: a phone edit to {e.get('f')!r} is kept until that song is on this Mac again")
            if edits:
                seq = max(e["seq"] for e in edits)
            with change(dir) as c:
                if not token(dir):
                    return changed
                if len(held) > 2000:
                    _log(dir, f"CLOUD PROBLEM: {len(held) - 2000} held phone edits over 2000 let go (oldest first)")
                c["seq"], c["held"] = seq, held[-2000:]
        # reviews: the newer of the two wins (a taken-back review comes as minus its time)
        seen = phone.reviewed(dir)
        for rel, t in (got.get("reviews") or {}).items():
            if not isinstance(t, (int, float)) or not t:
                continue
            if t > 0 and t > (seen.get(rel) or 0):
                phone.review(dir, rel, True, t)
            elif t < 0 and seen.get(rel) and -t > seen[rel]:
                phone.review(dir, rel, False)
        if len(edits) < 500:
            break

    # The account at its limit, or the cloud resting or full for everyone: nothing is sent until that's over (no
    # uploads, no details: each would only be refused again, every 10 minutes, and counted). What only frees room
    # still goes (songs gone from this Mac, files no song needs: never counted, never refused), so a full cloud can
    # empty out and open again by itself.
    if st.get("hold"):
        try:
            gone = _gone(dir, st.get("songs") or {}, {r["f"] for r in (songs().get("songs") or [])})
            if gone:
                api(dir, "POST", "/api/mac/remove", {"files": gone})
                with change(dir) as c:
                    for k in ("sent", "media"):
                        c[k] = {rel: v for rel, v in (c.get(k) or {}).items() if rel not in gone}
            api(dir, "POST", "/api/mac/gc", {})
        except CloudError as e:
            if e.status == 401:
                raise
            _log(dir, f"cloud: freeing room waits ({e})")
        with change(dir) as c:
            if token(dir):
                c["error"] = st["hold"]
        return changed

    # 2. what changed here goes up, a few songs at a time
    have, server = set(st.get("blobs") or []), st.get("songs") or {}
    listing = songs()
    rows = listing.get("songs") or []
    c = load(dir)
    sent, media, skip = dict(c.get("sent") or {}), dict(c.get("media") or {}), dict(c.get("skip") or {})
    # songs whose details went up while their sound waited for room: not sent again until they change, but one a run
    # tries, to find out if there's room now
    wait, was_full, probe = dict(c.get("wait") or {}), bool(c.get("full")), False
    here = {r["f"] for r in rows}
    gone = _gone(dir, server, here)
    if gone:  # (first: their places count toward the account's songs)
        api(dir, "POST", "/api/mac/remove", {"files": gone})
        for rel in gone:
            sent.pop(rel, None)
            media.pop(rel, None)
            server.pop(rel, None)
    room = int(st["maxSongs"]) - len(server) if st.get("maxSongs") else None
    audio = st.get("audio") is not False  # (songs off: the sound and covers stay on the Mac, never sent)
    full, rest, todo, waits = False, "", [], 0
    for row in rows:
        rel = row["f"]
        try:
            x = extra(rel)
            if not x:
                continue
            meta = {k: v for k, v in row.items() if k not in ("f", "ok")}
            body = {"f": rel, "meta": meta, "cues": current(rel) or {}, "shift": x.get("shift") or 0,
                    "grid": x.get("grid"), "smart": x.get("smart") or [], "ok": row.get("ok") or 0}
            m = media.get(rel) or {}
            sig = _sig(x["path"])
            h = _sha(json.dumps([body, sig], sort_keys=True).encode())
        except Exception as e:  # one song that can't be read never stops the others
            _log(dir, f"CLOUD PROBLEM: {rel!r} could not be read ({e!r}); passed over")
            continue
        if sent.get(rel) == h and server.get(rel) == h and not m.get("stale") and not m.get("wave_due") \
                and all(v in have for k, v in m.items() if k in ("aac", "wave", "cover")) and (m.get("aac") or m.get("big") == sig or not audio):
            continue
        k = skip.get(rel) or []
        if len(k) == 2 and k[0] == h and time.time() < k[1]:
            continue  # refused for this very version a little while ago
        if was_full and wait.get(rel) == h and server.get(rel) == h:
            if probe:
                continue
            probe = True
        if rel not in server and room is not None:
            if room <= 0:
                waits += 1
                continue  # (over the account's songs: not even encoded)
            room -= 1
        todo.append((rel, x, body, sig, h))
    if waits:
        _log(dir, f"cloud: {waits} songs wait: an account holds {st.get('maxSongs')}")

    for i in range(0, len(todo), BATCH):
        batch = []
        for rel, x, body, sig, h in todo[i:i + BATCH]:
            try:
                m, prev = dict(media.get(rel) or {}), media.get(rel) or {}
                if m.get("wave_due") and m.get("sig") == sig and not m.get("stale") and not rest:
                    try:  # (its waveform refused for now last time: tried again on its own, the rest as it was)
                        w = x["wave"]() if callable(x.get("wave")) else None
                        if w is not None:
                            m["wave"] = _upload(dir, have, json.dumps(w).encode(), "wave")
                        m.pop("wave_due")
                    except CloudError as e:
                        if e.status in (429, 503):
                            full, rest = True, str(e)
                        elif e.status != 413:
                            raise
                        elif str(e) == "too large":
                            m.pop("wave_due")
                        else:
                            full = True
                    media[rel] = m
                if m.get("sig") != sig or m.get("stale") or (audio and m.get("aac") not in have and m.get("big") != sig):
                    m, wave_due = {"sig": sig}, callable(x.get("wave"))
                    try:
                        w = x["wave"]() if wave_due and not rest else None
                        if w is not None:
                            m["wave"] = _upload(dir, have, json.dumps(w).encode(), "wave")
                        wave_due = wave_due and bool(rest)  # (sent, or none to send; held back by a resting cloud: due)
                        pic = _cover(x["path"]) if audio and not full and not rest else None
                        if pic and len(pic) < 4 << 20:
                            m["cover"] = _upload(dir, have, pic, "cover")
                        if audio and not full and not rest and not (prev.get("big") == sig):
                            got = phone.aac(x["path"])
                            if got:
                                tmp, out = got
                                try:
                                    with open(out, "rb") as f:
                                        data = f.read()
                                    m["aac"], m["z"] = _upload(dir, have, data, "aac"), len(data)
                                finally:
                                    shutil.rmtree(tmp, ignore_errors=True)
                    except CloudError as e:
                        if e.status in (429, 503):  # (the cloud resting or full for now: details still go up)
                            full, rest = True, str(e)
                        elif e.status != 413:
                            raise
                        elif str(e) == "too large":
                            wave_due = False
                            m["big"] = sig  # (this one file is over the cloud's size: not tried again until it changes)
                            _log(dir, f"cloud: {rel!r} is too large for the cloud; it goes up without its sound")
                        else:
                            full = True  # (the songs' details still go up: only their audio waits for room)
                    if wave_due and "wave" not in m:
                        m["wave_due"] = True  # (refused for now: tried again next run, even with no sound to send)
                    if audio and "aac" not in m and prev.get("aac") in have and not m.get("big"):
                        m.update(aac=prev["aac"], z=prev.get("z"), stale=True)  # (the sound already up stays until there's room for the new)
                    media[rel] = m
                item = {**body, "hash": h, "aac": m.get("aac"), "wave": m.get("wave"), "cover": m.get("cover")}
                if m.get("aac") and m.get("z"):  # (the sound copy's size: the phone plans its saving by it)
                    item["meta"] = {**body["meta"], "z": m["z"]}
                try:
                    when = phone.mac_times(dir, rel)  # (when the Mac really changed each slot: the cloud dates them so)
                    item["times"] = {k: when(k) for k in body["cues"] if when(k)}
                except Exception as e:
                    _log(dir, f"CLOUD PROBLEM: {rel!r}: the Mac's cue times could not be read ({e!r})")
                    item["times"] = {}
                batch.append(item)
            except CloudError:
                raise
            except Exception as e:
                _log(dir, f"CLOUD PROBLEM: {rel!r} could not be sent ({e!r}); passed over")
        if not batch:
            continue
        res = api(dir, "POST", "/api/mac/songs", {"songs": batch, "ack": load(dir).get("seq", 0),
                                                   "liked": str(listing.get("liked") or "")[:200]})
        bad = {b.get("f"): b.get("error") for b in res.get("bad") or []}
        for s in batch:
            m = media.get(s["f"]) or {}
            if s["f"] in bad:
                skip[s["f"]] = [s["hash"], time.time() + SKIP_DAYS * 86400]
                _log(dir, f"cloud: {s['f']!r} refused ({bad[s['f']]})")
            elif not m.get("stale") and (s.get("aac") or not full or m.get("big") or not audio) and not rest:
                sent[s["f"]] = s["hash"]
                skip.pop(s["f"], None)
                wait.pop(s["f"], None)
            else:
                wait[s["f"]] = s["hash"]  # (its details are up; its sound waits)
        with change(dir) as c:
            if not token(dir):
                return changed
            c.update(sent=sent, media=media, skip=skip, wait=wait)

    # 3. the decks' playlists (the phone's filter), when they changed
    if lists and not rest:
        try:
            got = lists()
            h = _sha(json.dumps(got, sort_keys=True).encode())
            if h != st.get("lists"):
                api(dir, "POST", "/api/mac/lists", {"lists": got, "hash": h})
        except CloudError as e:
            if e.status not in (413, 429, 503):
                raise
            _log(dir, f"cloud: the playlists wait ({e})")
        except Exception as e:
            _log(dir, f"CLOUD PROBLEM: the playlists could not be sent ({e!r})")

    try:
        if not rest:
            api(dir, "POST", "/api/mac/gc", {})
    except CloudError as e:
        if e.status not in (429, 503):
            raise
        _log(dir, f"cloud: tidying waits ({e})")
    st = api(dir, "GET", "/api/mac/state")
    with change(dir) as c:
        if not token(dir):
            return changed
        c.update(sent=sent, media=media, wait={k: v for k, v in wait.items() if k in here}, full=full and not rest,
                 bytes=st.get("bytes", 0), quota=st.get("quota", 0), audio=audio, cost=st.get("cost"), asks=st.get("asks") or [],
                 error=rest or ("Your cloud space is full: songs without room go up without their sound." if full else ""))
    return changed


if __name__ == "__main__":
    print(json.dumps(status(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))), indent=1))
