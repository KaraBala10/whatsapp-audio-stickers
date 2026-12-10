#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
SERVICE="waas-youtube.service"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg is missing. Install it first (for example: sudo apt install ffmpeg)." >&2
  exit 1
fi
if ! command -v node >/dev/null 2>&1 && ! command -v deno >/dev/null 2>&1 && ! ls "$HOME"/.nvm/versions/node/*/bin/node >/dev/null 2>&1; then
  echo "Warning: neither node nor deno was found. yt-dlp needs one of them to read YouTube." >&2
fi

python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/pip" install --quiet --upgrade pip "yt-dlp[default]"

if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
  UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  mkdir -p "$UNIT_DIR"
  cat > "$UNIT_DIR/$SERVICE" <<EOF
[Unit]
Description=YouTube helper for Audio Stickers for WhatsApp

[Service]
ExecStart=$DIR/.venv/bin/python $DIR/youtube_helper.py
Restart=on-failure

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now "$SERVICE"
  systemctl --user restart "$SERVICE"
  echo "Done. The helper runs in the background and starts with your session."
  echo "Logs: journalctl --user -u $SERVICE"
else
  echo "Done. Start the helper with:"
  echo "  $DIR/.venv/bin/python $DIR/youtube_helper.py"
fi
