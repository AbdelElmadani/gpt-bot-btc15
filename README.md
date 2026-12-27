# GPT BTC15 · Five-check paper simulator

Measure the effect of the time score on BTC 15-minute paper entries. Python 3.9+
standard library, Linux. No account keys, order submission, Telegram or live mode.
The optional forward runner uses a trusted local market reader and public book
and settlement requests. Historical replay and tests work standalone.

The first report line after each run header summarizes v1 with route_calm_both.
It uses the route-specific Orange rule, both GREEN readings, full top depth
and the S5 veto. Other profiles remain independent research comparisons.
The summary excludes gapped observations and counts pending buys separately.
It does not select a winner among profiles.

## Study 01 · Time score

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
calm, signals, get and result. No private files belong in this repo.

    cd ~/gpt-bot-btc15
    bash install.sh --check-only

The check uses the service interpreter and reads the current local feeds and
public book. It does not install, enable, restart or write a study database.
Unknown V4 fails the check. RED is a valid reading and blocks the combined
plan. The V4 detail column is optional. A valid check cannot verify future
settlements or the timing of a live review. To install separately run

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

## Study 02 · Orange Zone

Keep the original `orange` plan and its Calm companion intact. Three extra
paper plans are compared with orange at the same final timestamp, book and S5
check for each score profile. None of the three adds a Calm requirement.
All windows are clipped to start at least 90 seconds after opening.

| Plan | Seconds before decision | Block condition |
| --- | --- | --- |
| orange | 420 | Any observed distance at or below $22 |
| edge_pair | 420 | Deep hit or confirmed edge |
| route_window | 420 for NORMAL, 360 otherwise | Any hit at or below $22 |
| route_pair | 420 for NORMAL, 360 otherwise | Deep hit or confirmed edge |

A single observation within $20 blocks. At distances above $20 through $22,
block on two consecutive readings 0.5–1.5 seconds apart. Also retain a block
if the window starts or ends inside the band, the tape crossed the target
and touched the band, or timing beside a hit was ambiguous. A gap over 2.01s
or boundary age over 1.5s invalidates that window. Missing reference data
disqualifies all comparisons. Route uses the final remaining time, with 145s
included in NORMAL. These variants can admit additional losses. A missing
tick or a small timestamp change can change the classification.

    python3 -B zone_replay.py /path/to/daily.json /path/to/loss.json
    nice -n 15 python3 -B zone_replay.py ~/btc15-smart-bot/data/btc15_bot.sqlite3
    python3 -B study.py report

Replay requires frozen pre-entry raw samples. It excludes entries outside
(10, 450] seconds, checks coverage for all tested windows, deduplicates markets,
and splits profiles. It also includes the recorded entry price as a current
observation. The sensitivity grid crosses 6/7/8 minutes with five band widths.
The output is conditional on the original paper trades. Avoid inferring
future safety from a zero loss count. Several hypotheses were tried on the
same markets. Evaluate on later unseen data before selecting a replacement.

The forward report compares the four zones on common markets within each
score profile. Extra wins/losses measure only new paper buys vs orange.
Delta is gross USD. Old study versions remain separate. Run the installer
again after updating code to start a new version. No migration is required.

## Study 03 · Incremental Market Calm V4 value

Start with a simulated route_pair buy after its time score, Orange, liquidity
and S5 checks. Compare three decisions at the same price and time per profile.

| Plan | Calm requirement |
| --- | --- |
| route_pair | Control without Calm |
| route_calm_final | GREEN at final check |
| route_calm_both | GREEN at first and final checks |

This study changes the timing of the checks only. It keeps the existing V4
publisher and the original orange_calm plan unchanged. A RED at the first
check followed by GREEN distinguishes final-only from both. Unknown readings
never count as evidence of a prevented loss. Use the dedicated Calm section
of the report, which excludes incomplete pairs, pending settlements and
feed gaps across all three modes for each profile. The generic plan summaries
use different denominators. Do not sum outcomes across profiles.

    python3 -B study.py report --detail

The local reader's decisions table supplies the latest V4 row as of each
check, subject to market, target and freshness checks. Selected diagnostic
fields include age, flags, reversal count, efficiency and recovery when
available. An alternative reader with only calm() supplies status only.

For a separate read-only audit of existing Clean V1 paper controls:

    nice -n 15 python3 -B calm_replay.py ~/btc15-clean-state/study.sqlite3 \
      --history ~/btc15-market-calm-shadow/market-calm.sqlite3

The audit requires an actual no_orange paper buy and reuses the two recorded
colors. It never derives a color from the outcome or a later snapshot.
If necessary the optional raw price history fills only the missing prefix
before the saved price tape. These cases are reported separately because
historical timestamps do not establish availability at decision time.
Incomplete reference windows are excluded. Keep results separate by original
experiment and version. This audit cannot recover missing offers or trades
rejected before a control review. Only forward runs test new score clocks.

## Study 04 · Order book depth

All existing plans still require the full 100 USD at the best ask. The new
comparison runs separately on a single public snapshot per review group.
UP uses 1 minus the NO bid, DOWN uses 1 minus the YES bid. Quantities are
contracts. The reader requests up to 20 levels per side. The study records
the relevant sorted ladder, request and receipt times, latency and capacity.
Receipt time cannot establish exchange freshness.

After route_pair, two GREEN observations, the score recheck and S5 pass,
compare top with plus_1, plus_2 and plus_5. Their maximum increases over
the best ask are 0.001, 0.002 and 0.005 USD per contract respectively.
Each cap applies to the worst price paid. These are independent cumulative
scenarios. Never sum their outcomes. A partial budget counts as no trade.
The model uses continuous quantities, ignores fees and assumes displayed
size stays available. It does not establish executable fills.

    python3 -B study.py report

For each version and score profile, inspect extra wins and losses, gross
delta versus top and mean extra price per added trade. Pending outcomes
are excluded until settlement. No result is requested solely for a failed
gate. EMPTY_BOOK, UNKNOWN_BOOK, ASK_GUARD and DEPTH separate empty ladders,
invalid data, a low ask and insufficient top size. A thin control stays
DEPTH even when the separate comparison finds sufficient capacity.

    python3 -B depth_replay.py ~/btc15-clean-state/study.sqlite3
    python3 -B depth_replay.py /path/to/btc15-daily-*.json

The read-only Clean audit groups stored SKIP_NO_DEPTH ladders by experiment
and version. It measures capacity and initial direction only. Other checks
may have blocked entry. Daily JSON reports deduplicate by ticker and exclude
conflicts. Their original-ask returns cannot price the later review.

## Study 05 · PREVENT S5

Start the five-second clock at the first qualifying signal. Keep all published
samples from that instant through the review snapshot, including the book
request. The final decision checks the entire interval. An UP candidate is
blocked by any DOWN_WARNING with move <= -5 and lead <= -10. Reverse both
signs and label for DOWN. Later neutral samples never erase an alert.
Require 5 to 6.25 seconds, at least 8 samples per elapsed second, increasing
timestamps, gaps up to 350 ms including both edges and valid source ages.
Missing or invalid coverage excludes both arms. Each review records quality,
count, duration, and, when available, maximum gap, adverse sample count and
first hit offset, move and lead.

    python3 -B s5_history.py /path/to/btc15-daily-*.json
    python3 -B study.py report

Historical SKIP_WARNING and SKIP_RECHECK count distinct primary reasons.
Their initial asks are hypothetical and an early veto can hide later failures.
Compare actual paper asks against initial asks separately on settled buys.
Legacy policies differ. The totals cannot isolate the causal effect of S5.

The forward warning_delta compares keeping vs ignoring just the adverse
warning at the same post-wait ask. Both arms require the same score, side,
route_pair, two green Calm checks, full top capacity, timing and data quality.
Only settled pairs contribute. Positive delta means the veto helped.
Saved losses and missed wins refer to simulated settlement without fees.
The warning-free arm is diagnostic only. It never changes plan decisions.

## Optional Telegram alerts

Run `bash install-alerts.sh` after starting the paper collector. Only the
separate user service gpt-btc15-alerts.service is restarted. The notifier
reads the paper bot's TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from
~/btc15-smart-bot/.env. Keep that file private. The old bot can stay off.
Check locally without sending via `python3 -B alerts.py check`.

Alerts cover v1 route_calm_both only. Expect a one-time startup notice,
new paper buys, settled gross results and no-trade reasons after close.
Alerts show the recorded decision and flag any earlier feed misses. Previously closed
markets and expired entry notices are skipped. The collector database is
opened read-only. The separate telegram.sqlite3 records attempts by market
and stage. HTTP 429 retries after backoff. Ambiguous failures and crashes
during delivery may lose an alert because automatic repeats are suppressed.
Inspect with `journalctl --user -u gpt-btc15-alerts.service -n 20`.
Stop alerts alone with `systemctl --user disable --now gpt-btc15-alerts.service`.

## Fixed one-day research sample

Run `bash record-day.sh` once on the paper host during an active market.
This checks source schemas and freshness, then starts a transient user job.
The paper worker and Telegram service are untouched. The next UTC quarter
hour starts 96 consecutive 900-second slots. Finalization runs 30 seconds
after the last close. There is no recurring timer. No upload or deletion.

    journalctl --user -u gpt-btc15-sample.service -n 12 --no-pager
    python3 -B recorder.py status

The private directory ~/.gpt-btc15-paper/sample-v1 holds sample.json with
column names, one gzip JSON per open epoch and a SHA-256 manifest.
All times are Unix seconds, except explicit millisecond ages. Rows cover
[open, close). The status command verifies sealed hashes. A sealed sample
is never replaced. Rerunning after interruption keeps the original boundaries
and skips finished files. In-memory quotes during downtime cannot be recovered.
Writing stops at a 500 MiB sample budget or 1.5 GiB free-space reserve.

* prices contains the local raw_prices observations. signals stores published
  S5 features, source prices and ages. calm records V4 labels for the ticker.
* quotes samples the shared ask cache every 250 ms, retaining distinct receipt
  times and observation times. Intermediate changes can be missed.
* events holds original per-profile decisions, versioned separately. Book
  ladders exist only on recorded review snapshots for the side checked.
  A new decision time without matching depth has unknown execution.
* result is the recorded paper settlement or one public finalized market
  lookup when needed. Missing outcomes remain pending. No private API calls.
* issues and coverage flag gaps. A sealed file need not be usable. Validate
  each test window independently. Database timestamps do not prove when data
  became readable. Never expose future events or results to decision logic.
  This captures inputs for later replay, not a simulation of exchange fills.

## Feed interruptions before a signal

Four consecutive failed pre-signal polls stop a waiting profile for that market.
A valid quote, fresh BRTI observation and successful score calculation reset the
streak even without a candidate. Each failure logs its stage and poll timestamp.
Total misses remain recorded. A later candidate needs a new full review with
the original freshness, timing and S5 limits. Failed reviews never restart.
The reference report lists gapped decisions separately because an earlier
eligible instant may have gone unobserved. Strict paired comparisons still
exclude them. Older rows have no stage information. The code fingerprint
separates forward runs. Restarting skips the currently open paper market.

The initial paper scan accepts a BRTI age from 0 to 3 seconds inclusive,
matching the local Clean reader. Each candidate records initial_price_age.
The five-second review still requires a new price aged at most 1.5 seconds.
Orange coverage, quote freshness, S5 and the recorder are unchanged.
Failed polls are counted individually and grouped into consecutive runs.
A run can include several causes and cannot establish an upstream outage.
The standalone timing and feed diagnostics still measure the strict 1.5s
threshold, so their counts can exceed initial scan failures.
