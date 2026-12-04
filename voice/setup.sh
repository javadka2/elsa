#!/bin/bash
# One-time setup for ELSA voice:  bash voice/setup.sh
set -e
cd "$(dirname "$0")"
[ -d venv ] || python3 -m venv venv
./venv/bin/python3 -m pip install --quiet --upgrade pip
./venv/bin/python3 -m pip install -r requirements.txt
[ -f .env ] || { cp .env.example .env; echo "Created voice/.env - put your FISH_API_KEY in it."; }
echo "Voice is ready. Test:  cd .. && voice/venv/bin/python3 -m voice.cli say \"Hello\""
