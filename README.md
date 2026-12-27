# GPT BTC15 · Paper study 01

Measure the effect of the time score on BTC 15-minute paper entries. Python 3.9+
standard library, Linux. No account keys, order submission, Telegram or live mode.
The optional forward runner uses a trusted local market reader and public book
and settlement requests. Historical replay and tests work standalone.

## Question

Does smoothing abrupt changes in required distance keep more profitable trades
without admitting more losses? No variant has been promoted. Each profile has
its own first signal, five-second wait, recheck, direction, ask and outcome.
A stricter profile can enter later even after another profile has finished.

Score = absolute BTC distance in USD / square root of remaining seconds.
The baseline floors are 5 through 145 seconds, 8 through 200, 11 through 210
and 12 through 450. Start only with more than 15 seconds left. Recheck with
more than 10 seconds left. One review per profile per market.

| Profile | Change from v1 |
| --- | --- |
| v1 | Reference |
| smooth | Linear interpolation between KNOTS in score.py |
| normal55 | NORMAL minimum 5.5 |
| normal6 | NORMAL minimum 6 |
| early75 | EARLY minimum 7.5 outside confirmation |
| very13 | VERY_EARLY minimum 13 |

The smooth curve changes both timing and selectivity. Its threshold is continuous
at route boundaries. For example, the baseline minimum BTC distance drops from
96.66 to 60.21 USD between 146 and 145 seconds. Smooth changes it from
about 76 to 75 USD. This is a hypothesis for prospective testing.

All profiles check price freshness, top-level size for a hypothetical 100 USD,
same direction, score and five seconds of warning signals. Compare three plans
on each review. The score_only control keeps those shared checks. Orange also
rejects any observation within 22 USD of target in the preceding 420 seconds,
ignoring the first 90 seconds of the market. Orange_calm additionally requires
two green observations. Signals are checked through the final snapshot.
No later retries after a rejected review. Profiles share a book read when due
together. Gross paper results omit fees, spread changes, slippage and fill risk.

## Offline

    python3 -B -m unittest -v
    python3 -B replay.py /path/to/export.json /path/to/trades.zip
    nice -n 15 python3 -B replay.py ~/btc15-smart-bot/data/btc15_bot.sqlite3

Supply local TIME_SCORE_V1 paper exports, a ZIP containing trades.csv or a
read-only SQLite trades table with data_json. Only settled 100 USD paper trades
are included. Conflicting tickers are removed. Fixed-entry comparisons apply
only the final time and score checks to recorded buys. They cannot simulate
new opportunities, five-second checks or replacement orders. Loss files also
show a separate price-only scan from the original entry onward. That scan
starts a fresh review on the first qualifying sample and checks once after
five seconds. It does not reconstruct the original decision or fills.

## Optional forward collection

Use an existing host with a trusted Clean V1 sources.py, active BRTI and signal
feeds, Market Calm and the shared local quote cache. The reader is executed
as Python code. Its required functions are cache_path, market, quote, prices,
calm, signals, get, best and result. No private files belong in this repo.

    cd ~/gpt-bot-btc15
    python3 -B study.py doctor --reader ~/btc15-clean-v1/sources.py
    bash install.sh
    journalctl --user -u gpt-btc15-paper.service -n 10 --no-pager
    python3 -B study.py report
    python3 -B study.py report --detail

The installer tests first, checks the existing feeds and starts only
gpt-btc15-paper.service. See the unit for the default cache path. A price
window check can fail early in a market. Review the feed before retrying.
Stop with systemctl --user disable --now gpt-btc15-paper.service.

SQLite state lives in ~/.gpt-btc15-paper/runs.sqlite3. A single writer lock
and unique ticker protect against repeat paper entries. Startup skips the
current partial market. Unfinished decisions are interrupted on restart.
Settlement polling is deferred outside the decision window. Reports group
by code and reader fingerprint. Within each plan every profile must have
a complete decision. Inspect exclusions including late checks, gaps and pending
results. Added and removed counts describe changes in participation only.
Dollar deltas also include changed prices and sides. Compare plans on matching
tickers using detail if exclusions differ. Keep new evaluation days separate
from calibration data and inspect losses, foregone wins and coverage together.
