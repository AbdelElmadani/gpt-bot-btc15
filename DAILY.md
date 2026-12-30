# Daily BTC15 archives

Run `bash install-daily.sh` from ~/gpt-bot-btc15 on the paper host. This enables
one user recorder, gpt-btc15-daily.service. It does not restart the trading
worker, change its fingerprint or write to the databases. It uses the shared
quote cache, existing local feeds and the original recorder's public settlement
lookup when the study has no outcome. No order endpoints are used.

## Find a day

Run `python3 -B daily.py status` for the active UTC interval, saved slot count,
file sizes and seal-time SHA-256 hashes. Run
`journalctl --user -u gpt-btc15-daily.service -n 20 --no-pager` for errors.

Files live in ~/.gpt-btc15-paper/daily-v1. Each filename describes the UTC
opening time, for example BTC15-2026-12-30_0230Z.zip. The initial boundary
is the next quarter-hour after initialization. Each 24-hour interval contains
96 consecutive markets. Slots are written to the .open folder about 30 seconds
after close. The last write triggers verification and publication. The ZIP
contains sample.json, manifest.json and 96 compressed JSON members.
The manifest lists issues by slot. A missing market or missing feed can
produce incomplete data. A verified ZIP does not guarantee market coverage.
Quotes are sampled in memory. Restarting within a slot can lose its earlier
quotes. The recorder resumes at the first unwritten slot and reports gaps.

## Retrieve a copy

Copy the ZIP before it rotates. To inspect a local copy on the server,
substitute its actual filename in these commands.

    cd ~/gpt-bot-btc15
    file="$HOME/.gpt-btc15-paper/daily-v1/BTC15-2026-12-30_0230Z.zip"
    sha256sum "$file"
    dest=$(mktemp -d)
    python3 -B -m zipfile -e "$file" "$dest"
    python3 -B -c 'import recorder,sys,pathlib; recorder.index(pathlib.Path(sys.argv[1]))' "$dest"

Compare the hash to the saved value in daily.py status. Extract only into
a new directory. Never unpack over the benchmark or an active recording.

## Retention

The newest seven completed daily archives plus the current day remain on
the host. Only registered archives created by this recorder can expire.
After a new archive verifies, the oldest registered ZIP is removed if its
hash is unchanged. Keep independent copies of days you want to retain.
Neither sample-v1 nor benchmark-96-original is rotated. A 1.5 GiB free-space
reserve and the original recorder's 500 MiB staging cap apply. If recording
fails, systemd retries after 60 seconds. Check the logs if slots stop advancing.
To stop just this recorder use
`systemctl --user disable --now gpt-btc15-daily.service`.
