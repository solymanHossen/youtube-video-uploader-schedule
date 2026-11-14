#!/usr/bin/env bash
# YouTube Automated Uploader & Scheduler Runner Script

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="$SCRIPT_DIR/.venv/bin/python3"

if [ ! -f "$VENV_PYTHON" ]; then
    echo "[*] Creating virtual environment..."
    python3 -m venv "$SCRIPT_DIR/.venv"
    "$SCRIPT_DIR/.venv/bin/pip" install --upgrade pip
    if [ -f "$SCRIPT_DIR/requirements.txt" ]; then
        "$SCRIPT_DIR/.venv/bin/pip" install -r "$SCRIPT_DIR/requirements.txt"
    else
        "$SCRIPT_DIR/.venv/bin/pip" install google-api-python-client google-auth-oauthlib google-auth-httplib2 gdown python-dateutil pytz
    fi
fi

"$VENV_PYTHON" "$SCRIPT_DIR/main.py" "$@"

