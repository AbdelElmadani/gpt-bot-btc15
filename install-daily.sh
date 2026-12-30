#!/bin/bash
set -euo pipefail
cd "$HOME/gpt-bot-btc15"
export CLEAN_QUOTE_CACHE="${XDG_RUNTIME_DIR:?}/btc15-kalshi-quotes/quote.json"
unit=gpt-btc15-daily.service
systemctl --user is-active --quiet gpt-btc15-paper.service
/usr/bin/python3 -B -m unittest -q test_daily test_recorder
/usr/bin/python3 -B daily.py check
install -Dm644 "$unit" "$HOME/.config/systemd/user/$unit"
systemctl --user daemon-reload
systemctl --user enable --now "$unit"
sleep 2
systemctl --user is-active "$unit"
/usr/bin/python3 -B daily.py status
journalctl --user -u "$unit" -n 4 --no-pager -o cat
