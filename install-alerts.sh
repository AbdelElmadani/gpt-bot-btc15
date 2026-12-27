#!/bin/bash
set -euo pipefail
cd "$HOME/gpt-bot-btc15"
systemctl --user is-active --quiet gpt-btc15-paper.service
/usr/bin/python3 -B -m unittest -q
/usr/bin/python3 -B alerts.py check
unit=gpt-btc15-alerts.service
install -Dm644 "$unit" "$HOME/.config/systemd/user/$unit"
systemctl --user daemon-reload
systemctl --user enable "$unit"
systemctl --user restart "$unit"
sleep 4
systemctl --user is-active "$unit"
journalctl --user -u "$unit" -n 5 --no-pager -o cat
