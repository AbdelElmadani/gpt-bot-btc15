#!/bin/bash
set -euo pipefail
cd "$HOME/gpt-bot-btc15"
export CLEAN_QUOTE_CACHE="${XDG_RUNTIME_DIR:?}/btc15-kalshi-quotes/quote.json"
python3 -B -m unittest -q
python3 -B study.py doctor --reader "$HOME/btc15-clean-v1/sources.py"
unit=gpt-btc15-paper.service
install -Dm644 "$unit" "$HOME/.config/systemd/user/$unit"
systemctl --user daemon-reload
systemctl --user enable "$unit"
systemctl --user restart "$unit"
systemctl --user is-active "$unit"
