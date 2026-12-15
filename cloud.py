#!/usr/bin/env python3
"""The Crate cloud, the Mac's side: off unless connected. Connecting shows a code to type on the cloud's own page
(signed in there with Apple, Google or an email link); the Mac then keeps a token of its own (cloud-token, mode
600) and never a password. Each run takes the phone's edits made in the cloud through phone.sync (as if the phone
had sent them here), then sends what changed: each song's details, cues, grid, smart cues, waveform and a small
AAC copy (phone.aac). Only changed songs are sent; a song's audio only when its file changed. Standard library only.
"""
import hashlib
import json
import os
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

CONF = "cloud.json"   # {"on", "url", "email", "plan", "bytes", "quota", "seq", "sent": {rel: hash}, "media": {rel: {...}}}
TOKEN = "cloud-token"
URL = os.environ.get("CRATE_CLOUD", "http://localhost:8787")  # (the cloud's own address once it is live)
BATCH = 20
_lock = threading.Lock()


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
    tmp = _path(dir, CONF + ".tmp")
    with open(tmp, "w") as f:
        json.dump(c, f)
    os.replace(tmp, _path(dir, CONF))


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


def api(dir, method, path, body=None, raw=None, url=None, auth=True, timeout=60):
    """One call to the cloud; its JSON answer, or CloudError with what the cloud said."""
    c = load(dir)
    req = urllib.request.Request((url or c.get("url") or URL).rstrip("/") + path, method=method)
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    if data is not None:
        req.add_header("Content-Length", str(len(data)))
    if auth:
        req.add_header("Authorization", "Bearer " + token(dir))
    try:
        with urllib.request.urlopen(req, data=data, timeout=timeout) as r:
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
    url = (url or load(dir).get("url") or URL).rstrip("/")
    u = urllib.parse.urlparse(url)
    if not (u.scheme == "https" and u.hostname) and not (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1")):
        raise CloudError(400, "That isn't a cloud address.")
    got = api(dir, "POST", "/auth/device", {"label": label or os.uname().nodename[:60]}, url=url, auth=False)
    c = load(dir)
    c.update(url=url, pending={"device": got["device_code"], "code": got["user_code"], "until": time.time() + 600})
    save(dir, c)
    return {"code": got["user_code"], "link": f"{url}/link?code={got['user_code']}"}


def connect_wait(dir, every=5):
    """Collects the token once the code is typed in (up to its 10 minutes); True when connected."""
    while True:
        p = load(dir).get("pending") or {}
        if not p or time.time() > p.get("until", 0):
            return False
        try:
            got = api(dir, "POST", "/auth/device/token", {"device_code": p["device"]}, auth=False)
        except CloudError as e:
            if e.status == 400 and str(e) not in ("pending", "slow_down"):  # expired or used
                c = load(dir)
                c.pop("pending", None)
                save(dir, c)
                return False
            got = {"error": str(e)}
        if got.get("token"):
            _keep_token(dir, got["token"])
            c = load(dir)
            c.pop("pending", None)
            c.update(on=True, error="", sent={}, seq=0)
            save(dir, c)
            return True
        time.sleep(every * (2 if got.get("error") == "slow_down" else 1))


def disconnect(dir):
    """This Mac leaves the cloud: its token is ended there and forgotten here. The songs in the cloud stay."""
    try:
        api(dir, "POST", "/api/mac/signout", {})
    except CloudError:
        pass
    _drop_token(dir)
    c = load(dir)
    for k in ("on", "pending", "email", "sent", "media", "seq"):
        c.pop(k, None)
    save(dir, c)


def status(dir):
    c = load(dir)
    p = c.get("pending") or {}
    return {"connected": bool(token(dir)), "on": bool(c.get("on")) and bool(token(dir)), "url": c.get("url") or URL,
            "email": c.get("email", ""), "plan": c.get("planName", ""), "bytes": c.get("bytes", 0),
            "quota": c.get("quota", 0), "songs": len(c.get("sent") or {}), "error": c.get("error", ""),
            "last": c.get("last", 0), "busy": _lock.locked(),
            "code": p.get("code") if p and time.time() < p.get("until", 0) else ""}


# ---- a run -------------------------------------------------------------------------------------------------------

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


def _upload(dir, have, data, kind):
    s = _sha(data)
    if s not in have:
        api(dir, "PUT", f"/api/mac/blob?sha={s}&kind={kind}", raw=data, timeout=600)
        have.add(s)
    return s


def run(dir, songs, current, keyed, extra):
    """One run when on: the phone's cloud edits in, then what changed out. songs(): the phone's song list
    ({songs, liked}); current/keyed: phone.sync's; extra(rel): {path, shift, grid, smart, wave()} (wave only called
    when the file changed). True when a song's cues changed here."""
    if not _lock.acquire(blocking=False):
        return False
    try:
        c = load(dir)
        if not c.get("on") or not token(dir):
            return False
        try:
            changed = _run(dir, songs, current, keyed, extra)
            c = load(dir)
            c.update(error="", last=time.time())
            save(dir, c)
            return changed
        except CloudError as e:
            c = load(dir)
            c["error"] = "This Mac was signed out of the cloud. Connect it again." if e.status == 401 else str(e)
            save(dir, c)
            return False
    finally:
        _lock.release()


def _log(dir, line):
    try:
        with open(os.path.join(dir, "cloud.log"), "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
    except OSError:
        pass


def _run(dir, songs, current, keyed, extra):
    st = api(dir, "GET", "/api/mac/state")
    c = load(dir)
    c.update(email=st.get("email", ""), plan=st.get("plan", ""), planName=st.get("planName", ""),
             bytes=st.get("bytes", 0), quota=st.get("quota", 0))
    save(dir, c)

    # 1. the phone's edits made in the cloud, merged here as phone.sync does for the phone itself
    seq, changed = int(c.get("seq") or 0), False
    while True:
        got = api(dir, "GET", f"/api/mac/edits?since={seq}")
        edits = got.get("edits") or []
        if edits:
            batch = [{k: e.get(k) for k in ("id", "f", "t", "base", "pads", "mem")} for e in edits]
            try:
                res = phone.sync(dir, batch, current, keyed)
            except Exception:  # one odd edit never holds up the rest: each on its own, a bad one logged and passed
                res = {"files": []}
                for e in batch:
                    try:
                        res["files"] += phone.sync(dir, [e], current, keyed).get("files") or []
                    except Exception as err:
                        _log(dir, f"CLOUD PROBLEM: a phone edit to {e.get('f')!r} could not be read ({err!r}); passed over")
            changed = changed or bool(res.get("files"))
            seq = max(e["seq"] for e in edits)
            c = load(dir)
            c["seq"] = seq
            save(dir, c)
        seen = phone.reviewed(dir)
        for rel, t in (got.get("reviews") or {}).items():
            if t and not seen.get(rel):
                phone.review(dir, rel, True, t)
        if len(edits) < 500:
            break

    # 2. what changed here goes up, a few songs at a time
    have, server = set(st.get("blobs") or []), st.get("songs") or {}
    listing = songs()
    rows = listing.get("songs") or []
    sent, media = dict(c.get("sent") or {}), dict(c.get("media") or {})
    full, todo = False, []
    for row in rows:
        rel = row["f"]
        x = extra(rel)
        if not x:
            continue
        meta = {k: v for k, v in row.items() if k not in ("f", "ok")}
        body = {"f": rel, "meta": meta, "cues": current(rel) or {}, "shift": x.get("shift") or 0,
                "grid": x.get("grid"), "smart": x.get("smart") or [], "ok": row.get("ok") or 0}
        m = media.get(rel) or {}
        try:
            sig = _sig(x["path"])
        except OSError:
            continue
        h = _sha(json.dumps([body, sig], sort_keys=True).encode())
        if sent.get(rel) == h and server.get(rel) == h and all(v in have for k, v in m.items() if k in ("aac", "wave", "cover")):
            continue
        todo.append((rel, x, body, sig, h))

    for i in range(0, len(todo), BATCH):
        batch = []
        for rel, x, body, sig, h in todo[i:i + BATCH]:
            m = dict(media.get(rel) or {})
            if m.get("sig") != sig or m.get("aac") not in have:
                m = {"sig": sig}
                try:
                    w = x["wave"]() if callable(x.get("wave")) else None
                    if w is not None:
                        m["wave"] = _upload(dir, have, json.dumps(w).encode(), "wave")
                    pic = _cover(x["path"])
                    if pic and len(pic) < 4 << 20:
                        m["cover"] = _upload(dir, have, pic, "cover")
                    if not full:
                        got = phone.aac(x["path"])
                        if got:
                            tmp, out = got
                            try:
                                with open(out, "rb") as f:
                                    m["aac"] = _upload(dir, have, f.read(), "aac")
                            finally:
                                shutil.rmtree(tmp, ignore_errors=True)
                except CloudError as e:
                    if e.status != 413:
                        raise
                    full = True  # (the songs' details still go up: only their audio waits for room)
                media[rel] = m
            batch.append({**body, "hash": h, "aac": m.get("aac"), "wave": m.get("wave"), "cover": m.get("cover")})
        res = api(dir, "POST", "/api/mac/songs", {"songs": batch, "ack": load(dir).get("seq", 0),
                                                   "liked": str(listing.get("liked") or "")[:200]})
        bad = {b.get("f") for b in res.get("bad") or []}
        for s in batch:
            if s["f"] not in bad and (s.get("aac") or not full):
                sent[s["f"]] = s["hash"]
        c = load(dir)
        c.update(sent=sent, media=media)
        save(dir, c)

    gone = [rel for rel in server if rel not in {r["f"] for r in rows}]
    if gone:
        api(dir, "POST", "/api/mac/remove", {"files": gone})
        for rel in gone:
            sent.pop(rel, None)
            media.pop(rel, None)
    api(dir, "POST", "/api/mac/gc", {})
    st = api(dir, "GET", "/api/mac/state")
    c = load(dir)
    c.update(sent=sent, media=media, bytes=st.get("bytes", 0), quota=st.get("quota", 0),
             error="Your cloud space is full: songs without room go up without their sound." if full else "")
    save(dir, c)
    return changed


if __name__ == "__main__":
    print(json.dumps(status(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))), indent=1))
