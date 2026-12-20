"""Run one Hypeddit gate in an isolated Chrome window."""
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlsplit

HOSTS = {"hypeddit.com", "www.hypeddit.com", "gate.hypeddit.com"}
STEPS = "#step_email, #step_sc, #step_ig, #gateDownloadButton"
ACTIVE = """selectors => [...document.querySelectorAll(selectors)].some(element => {
  if (!element.getClientRects().length) return false;
  for (let parent = element; parent; parent = parent.parentElement) {
    const style = getComputedStyle(parent);
    if (Number(style.opacity) < 0.95 || style.visibility !== 'visible') return false;
  }
  return true;
})"""
AUDIO = {".wav", ".flac", ".aif", ".aiff", ".mp3", ".m4a", ".ogg", ".opus"}
MESSAGES = {
    "opening": "Opening Hypeddit in a separate Chrome window.",
    "terms": "Download unlocked. Review Hypeddit’s terms in Chrome, then click Download.",
    "email": "Complete the email step in Chrome. The helper will resume when the social prompts appear.",
    "manual": "The gate needs your attention in Chrome. The helper will save the file if you finish the download there.",
    "saving": "Download started. Saving the audio to Downloads.",
    "saved": "Saved to Downloads. The Crate will check it for import.",
    "closed": "The Hypeddit window closed or timed out before a file was saved.",
    "failed": "Hypeddit automation could not save a file. You can still use the regular Free Download link.",
}


def gate_url(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme == "https" and parts.netloc.lower() in HOSTS
                and len(parts.path.strip("/")) > 0)
    except ValueError:
        return False


SOCIAL_OR_DOWNLOAD = "#step_sc, #step_ig, #gateDownloadButton"
PROMPT_LABEL = re.compile(
    r"^\s*(?:Follow\b.*|Like My Track|Comment On My Track|Repost My Track)\s*$", re.I)


def close_prompt(page, prompt):
    """Close the popup from this click. A prompt may register without opening one."""
    from playwright.sync_api import TimeoutError

    clicked = False
    try:
        with page.expect_popup(timeout=3500) as popup:
            prompt.click(timeout=4000)
            clicked = True
        popup.value.close()
    except TimeoutError:
        if not clicked:
            raise


def advance(page, name, email):
    """Use the gate's visible controls and keep going after a user-completed email step."""
    page.locator("#downloadProcess").click(timeout=8000)
    page.wait_for_function(ACTIVE, arg=STEPS, timeout=8000)
    if page.evaluate(ACTIVE, "#step_email"):
        if not gate_url(page.url):
            return
        if name and email:
            page.locator("#email_name:visible").fill(name)
            page.locator("#email_address:visible").fill(email)
            page.locator("#email_to_downloads_next:visible").click()
        else:
            print("email", flush=True)
        page.wait_for_function(ACTIVE, arg=SOCIAL_OR_DOWNLOAD, timeout=19 * 60 * 1000)
    for panel, group, next_button in (
        ("#step_sc", "#soundcloud_status", "#skipper_sc_next:visible, #skipper_sc_channel:visible"),
        ("#step_ig", "#instagram_status", "#skipper_ig_next:visible, #skipper_ig_channel:visible"),
    ):
        if not gate_url(page.url):
            return
        if not page.evaluate(ACTIVE, panel):
            continue
        controls = page.locator(f"{group} a, {group} button, {group} [role=button], {group} [role=link]")
        prompts = controls.filter(has_text=PROMPT_LABEL).or_(controls.and_(
            page.locator("[aria-label^=Follow i]")))
        for prompt in prompts.all():
            if prompt.is_visible():
                close_prompt(page, prompt)
                if not gate_url(page.url):
                    return
        button = page.locator(next_button).first
        if button.is_visible():
            button.click(timeout=5000)
            after = "#step_ig, " if panel == "#step_sc" else ""
            page.wait_for_function(ACTIVE, arg=after + "#gateDownloadButton", timeout=6000)


def save_download(download, folder):
    if not folder.is_dir():
        raise OSError("Downloads folder unavailable")
    name = Path(download.suggested_filename)
    if name.suffix.lower() not in AUDIO:
        raise ValueError("Unexpected download type")
    with tempfile.TemporaryDirectory(prefix=".crate-hypeddit-", dir=folder) as staging:
        path = Path(staging) / "download"
        download.save_as(path)
        for n in range(1, 101):
            target = folder / (name.name if n == 1 else f"{name.stem} ({n}){name.suffix}")
            try:
                os.link(path, target)
                return target
            except FileExistsError:
                continue
    raise OSError("No available download filename")


def run(url, name, email):
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=False)
        page = browser.new_context(accept_downloads=True).new_page()
        try:
            with page.expect_download(timeout=20 * 60 * 1000) as incoming:
                page.goto(url, wait_until="domcontentloaded", timeout=20000)
                if not gate_url(page.url):
                    raise ValueError("Unexpected gate destination")
                try:
                    advance(page, name, email)
                except Error:
                    pass  # Leave unexpected gates visible for the user.
                print("terms" if page.evaluate(ACTIVE, "#gateDownloadButton") else "manual", flush=True)
            print("saving", flush=True)
            save_download(incoming.value, Path.home() / "Downloads")
            print("saved", flush=True)
        except Error:
            print("closed", flush=True)
        finally:
            browser.close()


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin)
        if not gate_url(data["url"]):
            raise ValueError("Unsupported gate")
        print("opening", flush=True)
        run(data["url"], data["name"], data["email"])
    except Exception:
        print("failed", flush=True)  # Do not expose form values, signed URLs or browser diagnostics.
