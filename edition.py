"""Which version of The Crate this copy is: the personal one (a git install, no edition.json) or the Mac app
(mac/build-app.sh writes edition.json into the app's copy).

  {"app": true, "downloads": true}    the Mac app as it ships now (friends', CRATE_EDITION=friends, the default):
                                      everything a git install has (SoundCloud sign-in, Sync Now, Left to find,
                                      free links, Liked Songs, Auto sync, Soulseek); updates come through the app
                                      (Sparkle), not git
  {"app": true, "downloads": false}   a paid edition, for later (CRATE_EDITION=paid): the hiding switched on, so it
                                      never downloads from SoundCloud or Soulseek and the page hides all of it
                                      (Michael, Dec 15: hidden again only once billing and payments are added)

A file that is there but can't be read counts as downloads off: it fails closed. The shell scripts
(sync.sh, soulseek.sh, soulseek-now.sh, sockseek.sh) ask the same with one grep line each: a file that doesn't say
"downloads": true means off. update.sh leaves any app copy to the app's own updater."""
import json, os, sys


def load(d):
    """{"app": bool, "downloads": bool} for the copy in folder d."""
    p = os.path.join(d, "edition.json")
    if not os.path.exists(p):
        return {"app": False, "downloads": True}
    try:
        with open(p) as f:
            j = json.load(f)
    except (OSError, ValueError):
        return {"app": True, "downloads": False}
    if not isinstance(j, dict):
        return {"app": True, "downloads": False}
    return {"app": j.get("app") is not False, "downloads": j.get("downloads") is True}


if __name__ == "__main__":  # edition.py downloads DIR: exit 0 when downloads are on
    if len(sys.argv) == 3 and sys.argv[1] in ("downloads", "app"):
        sys.exit(0 if load(sys.argv[2])[sys.argv[1]] else 1)
    sys.exit("usage: edition.py downloads|app DIR")
