#!/bin/bash
set -euo pipefail
cd "$HOME/gpt-bot-btc15"
export CLEAN_QUOTE_CACHE="${XDG_RUNTIME_DIR:?}/btc15-kalshi-quotes/quote.json"
systemctl --user is-active --quiet gpt-btc15-paper.service
/usr/bin/python3 -B -m unittest -q
/usr/bin/python3 -B recorder.py check
systemd-run --user --collect --unit=gpt-btc15-sample --property=Nice=15 \
    --setenv="CLEAN_QUOTE_CACHE=$CLEAN_QUOTE_CACHE" \
    /usr/bin/python3 -B -u "$PWD/recorder.py" run
