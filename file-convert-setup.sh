#!/bin/zsh
set -e
runtime="$HOME/.local/share/crate-ffmpeg"
if command -v ffmpeg >/dev/null || { [ -x "$runtime/bin/python" ] && "$runtime/bin/python" -c 'import imageio_ffmpeg; imageio_ffmpeg.get_ffmpeg_exe()' >/dev/null 2>&1; }; then
  exit 0
fi
python3 -m venv "$runtime"
"$runtime/bin/python" -m pip install --disable-pip-version-check 'imageio-ffmpeg==0.8.1'
"$runtime/bin/python" -c 'import imageio_ffmpeg; imageio_ffmpeg.get_ffmpeg_exe()'
