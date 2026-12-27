#!/bin/bash
set -euo pipefail
cd "$HOME/gpt-bot-btc15"
if (( $# > 1 )) || [[ $# == 1 && $1 != --check-only ]]; then
    echo "Usage: bash install.sh [--check-only]" >&2
    exit 2
fi
export CLEAN_QUOTE_CACHE="${XDG_RUNTIME_DIR:?}/btc15-kalshi-quotes/quote.json"
unit=gpt-btc15-paper.service
test -r "$unit"
test -r "$HOME/btc15-clean-v1/sources.py"
# Match the systemd interpreter even when a virtual environment is active.
/usr/bin/python3 -B -m unittest -q
/usr/bin/python3 -B study.py doctor --reader "$HOME/btc15-clean-v1/sources.py"
if [[ ${1:-} == --check-only ]]; then
    echo "Check only. No service changes."
    exit 0
fi
install -Dm644 "$unit" "$HOME/.config/systemd/user/$unit"
systemctl --user daemon-reload
systemctl --user enable "$unit"
systemctl --user restart "$unit"
systemctl --user is-active "$unit"
