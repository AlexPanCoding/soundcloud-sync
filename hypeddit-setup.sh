#!/bin/zsh
# Optional local runtime for the Hypeddit helper. Uses the installed Google Chrome browser.
set -e
runtime="$HOME/.local/share/crate-hypeddit"
python3 -m venv "$runtime"
"$runtime/bin/python" -m pip install --disable-pip-version-check 'playwright==1.61.0'
"$runtime/bin/python" -c 'from playwright.sync_api import sync_playwright'
