# HKEX and KRX sentiment price prediction

[Reviewer guide](START_HERE.md) · [Results brief](output/pdf/Market-Lens-results.pdf) · [Model and sentiment validation](VALIDATION.md)

[Open the standalone visual report](reports/market_report.html) or read the [assessment audit](ASSESSMENT.md). The December 26 snapshot covers five stocks per market. All ten stocks have at least two social platforms and Exa news. The [selected models](reports/selected_summary.csv) matched 61.67% of directions, compared with 60.83% for the previous pre-open model on the same 600 stock-date pairs. The [Kia comparison](reports/automaker_metrics.csv) uses overnight Toyota and Honda price movements. Those market comparisons exclude sentiment. The separate historical reconstruction covers 404 matched forecasts. Adding sentiment helped direction and slightly increased absolute error. The December 28 forecasts add a provisional sentiment adjustment. All positions are withheld.

## Local setup on Windows

Use PowerShell from the project folder. For a new copy, complete [environment setup](#recreate-the-environment-in-a-fresh-copy) first. If the virtual environment is in place, run these checks without activating it or providing API keys.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.pipeline
.\.venv\Scripts\python.exe -m pytest -q
```

The first command validates the asset list and exchange calendars, creates local data folders and checks Parquet storage in memory. The tests also exercise both exchange views and check that credential values stay out of setup output.

To use the interactive dashboard, run the command below and visit http://127.0.0.1:8501 in a browser. Press Ctrl+C to stop the server. The standalone HTML report works directly from disk. Skip to Step 13 for offline automation and future refreshes.

```powershell
.\.venv\Scripts\python.exe -m streamlit run dashboard/app.py
```

### Recreate the environment in a fresh copy

Use Python 3.12 on Windows. The direct packages are listed in requirements.in and the tested versions are pinned in requirements.txt. The editable installation keeps the package linked to this folder. The local sentiment models are cached separately under data/models.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
.\.venv\Scripts\python.exe -m pip check
```

### Credentials for future live tests

No credentials are needed for this step. When a live test is ready, copy .env.example to .env if no .env exists, then fill only the required value locally. Process environment variables take precedence. Keep .env private and out of shared archives. Supplying a key alone does not enable live requests.

## Scope

Use Python to forecast the next trading session's closing price for each of the ten stocks in [the asset list](config/assets.csv). Use the latest completed regular session close as the reference price, labelled with currency and time. Show any newer quote separately. Evaluate each market on its own calendar. The dashboard covers the trailing 10 calendar days of discussion and relevant news for each stock.

Read codes as strings to preserve leading zeros. Search by ticker, cashtag, exchange-qualified symbol, asset name and local aliases. Include unpadded Hong Kong codes in stock-specific contexts. Require market context for ambiguous words or bare numbers. On boards with limited search, fetch by ticker and match the text locally. Store how each item matched.

## Data sources and limits

| Exchange | Primary discussion source | Second discussion source | Calendar / local time | Currency |
| --- | --- | --- | --- | --- |
| HKEX | [LIHKG](https://apify.com/claude_code_reviewer/lihkg-scraper-en) | [Moomoo Community](https://www.moomoo.com/community/feed/00700-tencent-firmly-holding-the-double-bottom-neckline-support-at-117708589170693) | XHKG / Asia/Hong_Kong | HKD |
| KRX | [Naver Finance](https://apify.com/hgservices/naver-stock-discussion-scraper) | [Daum Finance](https://board2.finance.daum.net/gaia/do/stock/list?bbsId=stock&objCate2=2-005930&pageIndex=4&viewObj=1%3A2%3A0) | XKRX / Asia/Seoul | KRW |

See the [actor IDs and limitations](ASSESSMENT.md). The LIHKG search actor failed during the pilot. The production sample uses the public LIHKG finance board via [Web Scraper](https://apify.com/apify/web-scraper). Public Telegram previews supply a second platform for Tencent, Xiaomi, Kia and NAVER, plus a third for the other six stocks. All Telegram channels count as one source.

The [Telegram collector](src/sentiment_agent/ingest/telegram.js) searches public previews of [Zaihua](https://t.me/s/zaihuapd), [FinanceNewsDaily](https://t.me/s/FinanceNewsDaily), [XimiTime](https://t.me/s/xiaomiui), [Shinhan Research](https://t.me/s/shinhanresearch), [Company Report](https://t.me/s/companyreport), [Meritz Research](https://t.me/s/meritz_research) and [Korean stock commentary](https://t.me/s/crioppstockfree). It retains matching posts, UTC timestamps and original links. No Telegram key or private group is used. Counts can be rounded. A thumbs-up reaction supplies likes only when shown. Subscriber counts and forwarded-message flags stay separate from individual followers and repost totals.

**Free tier only.** Check [Apify](https://apify.com/pricing) and [Exa](https://exa.ai/docs/admin/billing) balances, pricing and account limits before a live run. No paid upgrades, top-ups, paid proxies or automatic overages. Skip runs if cost cannot be bounded within remaining free credits. Cache by query and date range, cap pages, events, results, runtime and retries, and fetch only missing ranges. Keep tokens in local environment variables. Redact request credentials from logs and reports. Record actor IDs, versions, sanitized inputs, timestamps, cost and row counts for reproducibility.

The initial pilot verified the Apify plan and actor inputs before collection. The [sampling table](reports/social_coverage.csv) lists all 30 stock and platform combinations. All ten stocks were included in the Telegram searches. Keep partial and missing samples distinct from evidence of no discussion.

## Python project structure

| Path | Responsibility |
| --- | --- |
| config/assets.csv | Stock universe and search aliases |
| src/sentiment_agent/ingest/ | Apify, Exa and price adapters with caching and usage checks |
| src/sentiment_agent/prepare/ | pandas normalization, deduplication, exchange_calendars session alignment |
| src/sentiment_agent/features/ | Local multilingual sentiment, engagement, price and technical features |
| src/sentiment_agent/models/ | scikit-learn baselines, training, walk-forward evaluation and forecasts |
| src/sentiment_agent/pipeline.py | Run stages in order, checkpoint results and resume from cache |
| dashboard/app.py | Streamlit and Plotly views over saved results |
| data/ | Local raw snapshots, normalized Parquet tables and run manifests |
| reports/ | Dated forecasts, evaluation tables and visual exports |
| tests/ | Offline fixtures, schema, calendar, budget, leakage and end-to-end checks |

The dashboard reads saved results. Opening or filtering it never starts a paid service request.

## Data flow and quality checks

1. Save immutable source snapshots with retrieval times in UTC. Social records contain source, post ID or URL, ticker, publication time, text, likes, reposts, views and author follower count. News records contain URL, publisher, ticker, publication time, title and excerpt. Keep unsupported fields null and report completeness. Exclude undated records from time-based features.
2. Deduplicate posts by source and ID and syndicated news by canonical URL and normalized text. Count a post once per matching stock. Keep daily open, high, low, close, volume, currency and split events keyed by exchange, code and session. Flag stale bars, missing sessions and splits.
3. Use the exchange schedule including holidays and early closes. Assign information available after a close to the next session. Use only data available at forecast time. Keep retrospective publication-time estimates separate from observed live snapshots. Never apply today's reactions or follower counts to earlier cutoffs.
4. Score positive, neutral and negative probabilities with a locally run multilingual model. Check Cantonese, Chinese, Korean and English examples manually before selecting the model. Use positive minus negative probability as the signed score. Compare equal weighting with capped log engagement weights when point-in-time data exists. Report per-source scores and missingness alongside the combined score.
5. Compute daily mentions, changes in sentiment, news score, lagged returns, volatility and volume changes. Use the trailing 20 completed sessions' low and high as initial support and resistance. Preserve the distinction between unavailable sentiment and neutral sentiment.

## Forecast and evaluation

For session n, predict the next close-to-close return. Multiply the current close by one plus the forecast return to get the n+1 price. Save each prediction before its target is observed and match it to the next actual close. Flag corporate actions separately.

Start with a no-change forecast and a price-only ridge regression trained on up to two years of daily bars. Compare with ridge regression adding social and news features on identical eligible dates. Seek older timestamped sentiment only within free limits and accumulate daily snapshots. Ten calendar days alone provide too few independent sessions for a reliable sentiment performance claim. Show limited history explicitly. Never fill unavailable history with neutral scores or present price-only results as sentiment results.

Use expanding chronological folds grouped by session within each exchange. Include only labels known at the forecast cutoff. Fit transformations and choose settings inside training folds. Reserve the latest eligible block for final testing. Report price MAE by stock in local currency, return error, directional accuracy, test dates, sample counts and baseline differences. If folds are infeasible, show pending evaluation and track forward predictions.

## Acceptance checks

- Two exchange views each list all five assets. Display ticker, name, reference price, timestamp, coverage by source, mentions, sentiment, forecast direction, indicative long/short/flat position, support, resistance and next close forecast.
- Allow sorting by mentions, sentiment and direction. Show sentiment trends, predicted versus actual prices, validation results and data gaps. Withhold positions when coverage or validation is insufficient. No trades are executed.
- Verify one-command reproducibility from cached inputs, stable rankings, preservation of leading zeros, correct weekend/holiday cutoffs, no future data leakage, graceful handling of missing fields and enforcement of free usage limits.
- Document setup, actor IDs and how to supply private credentials locally. Repository creation, commits, pushes and external submission remain outside the authorized work.

## Step 3 - Apify setup and sample checks

Use a personal [Apify Free account](https://apify.com/pricing). In [Apify Console](https://console.apify.com/), go to Settings > API & Integrations > Personal API tokens > Create a new token. Set a name and expiry. Enable Limit token permissions and use Restricted access. The live workflow uses [Web Scraper](https://apify.com/apify/web-scraper) and [Naver](https://apify.com/hgservices/naver-stock-discussion-scraper). Use resource-specific Read and Run access. The original LIHKG search pilot actor is optional. Keep full-permission actors disabled. See [Apify token permissions](https://docs.apify.com/account/api-tokens/limited-permissions). If access is denied, check the specific missing permission before changing the scope.

Save the value once in the local .env after APIFY_TOKEN=. Preserve any previously configured EXA_API_KEY. Never paste credentials into chat, source files or command arguments. The file is plaintext. Keep it private.

Run these checks from the project folder. The first is offline. The second reads account and usage metadata without starting an actor.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.ingest.social
.\.venv\Scripts\python.exe -m sentiment_agent.ingest.social --check
```

The optional --pilot naver and --pilot lihkg modes each request one small sample, using free credits. Each requires a verified non-paying Free account, a usage ceiling within the included credits and pay-per-event pricing. Each sets a USD 0.05 actor charge limit, uses restricted permissions, disables automatic retries and records an attempt under data/raw/apify before launching. Inspect run history before retrying any interrupted attempt. The daily guard applies to this local workspace. The Naver pilot requests five Samsung posts. The LIHKG pilot requests one Tencent thread listing per keyword. Titles are marked separately from full text. The pilot does not establish complete ten-day coverage. The later Web Scraper jobs returned posts from Moomoo and Daum.

### Rebuilding the sample without spending credits

Run the following from the project directory to reproduce the saved window with no network requests. The cutoff is included in the coverage CSV. Omit --as-of to use the current UTC time.

```powershell
$cutoff = (Import-Csv reports/social_coverage.csv | Select-Object -First 1).window_end_utc
.\.venv\Scripts\python.exe -m sentiment_agent.ingest.export --as-of $cutoff
```

- data/raw/apify contains the dated request, run metadata and raw result snapshots. Diagnostic jobs are separate from the export. Store raw social content privately.
- data/processed/social_posts.parquet has one row per source, post ID and stock. UTC publication times must fall within the trailing 240 hours. The first observation is retained when a post repeats. Collection times use source scraping timestamps when present and otherwise the run completion time.
- reports/social_coverage.csv lists all 30 combinations. Read codes as strings. The days_sampled field counts distinct 24-hour buckets with observations. A partial sample cannot establish total mention volume. Zero usable rows can reflect access, filtering or sparse discussion.
- The matched_by field distinguishes literal company or ticker matches from Korean board membership alone. Board-only posts can be unrelated. Require relevance checks before sentiment scoring. Missing counts stay null. Reposts and follower counts are generally unavailable. Never backdate engagement values into historical training folds.

### Live jobs

Each invocation of the following command uses included credits. Substitute one job name from the table for JOB. Check the account before running. No schedules are active.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.ingest.collect JOB
```

| Jobs | Source and limits |
| --- | --- |
| naver-refresh | Up to 10 posts per Korean stock, with a combined USD 0.18 event cap. |
| telegram-public, telegram-extra | Public previews for four stocks. The first job requests eight search pages and the second requests four. Each uses one browser at a time and a three-minute limit. |
| telegram-hk, telegram-kr | Eight public queries per job. These add Telegram coverage for the remaining six stocks and broaden Kia discussion. |
| lihkg-listing-recovery | One explicit recovery attempt after a listing with only errors. |
| naver-sample | hgservices/naver-stock-discussion-scraper, up to 100 recent posts per stock with a combined USD 1.30 event cap. High-volume boards may reach the limit within hours. |
| daum-main, daum-history | apify/web-scraper, first page for all five boards and extra pages for Samsung and SK hynix. The date check stops processing old rows. |
| moomoo-main, moomoo-hk | apify/web-scraper, public English and Traditional Chinese stock feeds. The first visible links are sampled. Translations of the same post share a post ID. |
| lihkg-finance, then lihkg-threads | apify/web-scraper, public finance board followed by recent pages of selected investment threads. Match company names, symbols and local aliases within posts. Thread selection and pagination limit coverage. |
| lihkg-remaining, moomoo-remaining | Only for interrupted thread or Traditional Chinese runs on the same UTC date. Reuse the snapshot to skip URLs already returned. |

The original LIHKG search actor reported request failures. The public finance board uses the same social source through a different actor. AAStocks and ETNet were checked as alternatives. No editorial articles or quote pages are counted as social posts.

The web scraper is metered by platform usage. Jobs use the included datacenter proxy group, 1 GB of memory, a page limit and a timeout of at most five minutes. The balance reserve is a preflight check, not an actor charge cap. The account must be non-paying with its usage ceiling at or below the included credits. Duplicate job names are blocked each UTC day. Check Apify Console billing for settled usage.

## Step 4 - Exa news

In [Exa Billing](https://dashboard.exa.ai/billing), confirm Starter, available free credits and no automatic recharge. Create a regular project key in [API Keys](https://dashboard.exa.ai/api-keys) and store it only in the existing .env under EXA_API_KEY. Preserve APIFY_TOKEN. Do not paste keys into chat or terminal commands.

The default preview is offline. It prints key presence and the ten search queries.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.ingest.news
```

Live modes require a manually verified Starter balance via --confirmed-starter-credit. This flag records the operator's confirmation for that invocation. It does not query the team's billing settings. Use pilot first for Tencent and Samsung Electronics, then review the articles before using all. Each mode requests one Lite news search per uncached stock, up to ten results each, with highlights. Check [Exa pricing](https://exa.ai/docs/admin/pricing) before live use. Unexpected or missing costs and incomplete attempts stop the batch. No automatic retry is scheduled.

The replay mode processes existing snapshots for the current UTC date offline. News snapshots live in data/raw/exa by UTC date and ticker. The output includes a Parquet file under data/processed and a coverage CSV under reports. Pilot outputs have a separate suffix. The exporter filters on publication timestamps, strips tracking parameters and deduplicates URLs per stock. News relevance, syndicated duplicates and sentiment require further review.


### Verified news snapshot

The December 26, 2026 UTC batch has 100 stock-article matches from 98 distinct URLs across 40 publisher domains. Two shared articles relate to both Hyundai Motor and Kia. Each query covers the preceding ten days, with at most ten results. The matched_term field records the first company, alias or ticker found in the title or excerpt. Matching alone does not establish market impact or sentiment. Keep the retrieval timestamp separate from publication time for later validation.

To rebuild this batch from the local cache without using credits, run the command below. Replay uses each original query cutoff and regenerates the processed news and coverage files.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.ingest.news replay --date 2026-12-26
```

[News index](reports/news_index.html) groups titles and article links by stock. [News coverage](reports/news_coverage.csv) records each search's original cost, cutoff and counts. The original costs include the two pilot queries once. Replay does not incur additional search charges.

## Step 5 - Daily price history

From the project folder, rebuild the saved sample offline or fetch a fresh dated snapshot. Neither command needs credentials. The price module does not call Apify or Exa.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.ingest.prices replay --date 2026-12-26
.\.venv\Scripts\python.exe -m sentiment_agent.ingest.prices fetch
```

Run fetch after both markets close. The first run sets the UTC day's cutoff. Repeated fetches reuse that date's cache and stop if the completed session list changed. Replay without a date selects the newest snapshot. Both modes regenerate the processed files. The local input history under data/raw/prices contains source metadata, Yahoo bars and separate comparison bars.

- [Daily prices](reports/daily_prices.csv) contains the session, symbol, currency, OHLCV, closing time, source, dividends and splits. Import code as text to keep leading zeros. The private cache at `data/processed/prices.parquet` also retains vendor closes and UTC timestamps.
- [Stock coverage](reports/price_coverage.csv) gives the last completed close and next scheduled session. [Price audit](reports/price_audit.csv) lists replacement bars, differences between valid closes, and vendor corporate action flags. A row can have several flags.
- The December 26, 2026 snapshot has 492 HKEX sessions and 486 KRX sessions per asset. The latest completed session was December 24. Daily session labels refer to local exchange dates. The schedule uses exchange_calendars with the [KRX holiday notice](https://docs.publicnow.com/viewDoc?filename=37151%5CEXT%5CC324C1207E64FD91B987648534FF8545ABCD902C_BF3AB79ADDE83CEC7F9E6943AC7D9D2E9DBFEFDE.PDF) and [November 19 delayed session](https://www.yna.co.kr/view/AKR20261118119300008). The available_utc column models a 15-minute delay after the scheduled close for auctions and publication. It is an assumption, not a measured vendor delivery timestamp.
- The target price is the regular session close from Yahoo Finance via yfinance with auto_adjust disabled. Use close for the n+1 price target. Preserve the raw adjustment and action fields for review before calculating returns. The snapshot contains 40 dividend flags and no split flags. Corporate actions are vendor-reported and not independently reconciled.
- Replace invalid or zero-volume Yahoo rows only when an entire valid comparison bar exists. Tencent Finance supplied 29 Hong Kong half-day bars. The [December 24 HKEX report](https://www.hkex.com.hk/eng/stat/smstat/dayquot/d261224e.htm) confirmed high, low, close and volume on all five latest bars. Older half-day reports returned HTTP 404. The other 24 replacements lack this independent verification. Naver Finance supplied five missing Korean bars for September 19, 2025. For five June 10 KRX bars the feeds agreed on open, high, low and close but Yahoo volume was under 1% of Naver's. The audited reconciliation uses the full Naver bar when these conditions hold. A further 14 regular closes matched Naver and independent dated evidence. Those rows use the complete alternate bar only when both vendors already agree on open, high, low and volume. Leave adj_close missing for all 53 replacements. Never forward-fill prices.
- The Korean feeds disagreed on 338 valid closes. [Evidence for the 14 corrections](config/krx_confirmed.csv) records a source per date. The [KRX check](reports/krx_confirmation.csv) confirms the retained regular close on the other 324 disagreements. [Naver](https://www.naverfincorp.com/report/reportView?articleId=32325) also reports after-market data. Three of the five latest alternative prices matched the explicit after-market close. Keep the remaining differences visible. The hkex_verified flag applies only to Hong Kong stocks.

## Step 6 - Offline preprocessing

Run the following command from the project folder. It reads the three original Parquet datasets and rewrites derived files only. No network, account or API key is required.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.prepare.dataset
```

### Text and price checks

The processor normalizes Unicode and whitespace, removes common HTML markup and links, and retains multilingual text, emojis, ticker symbols, punctuation and signed numbers. Within a stock and source, keep the earliest observation of each post ID or canonical news URL. Suppress repeated normalized social text of at least 20 characters and repeated news excerpts. This heuristic can remove independent posts with identical wording. Near-duplicate stories with different wording can remain. A story shared by multiple stocks remains attached to each one.

The current social export has 1,041 rows. The cumulative observation history includes four more that have aged out of this window. After excluding 72 repeated texts, 488 have explicit matches and 485 remain for board review. The ten-day report contains 484 of these eligible matches. A link to a Naver domain alone does not qualify as a NAVER mention. Of the 100 retained news matches, 99 fall within the common cutoff. An explicit match does not guarantee investment relevance. Missing engagement counts remain unknown.

Price checks cover the stock universe, exchange, currency, session order, calendar gaps, timestamps, uniqueness, OHLC relationships and volume. The session table retains flags for corporate actions and closing-price disagreements. Comparison prices and adjusted closes stay in the source file. No sentiment scores or future target values are generated here.

### Files in data/processed/prepared

| File | Use |
| --- | --- |
| social.parquet and news.parquet | Cleaned source rows, input row references and eligibility. Filter eligible before scoring. |
| sessions.parquet | One row per stock and completed trading date. Counts use only items observed by that close. Missing counts indicate unavailable evidence. The bar itself becomes usable at available_utc. |
| observed_events.parquet | Eligible text available by the assigned close with a corresponding price bar. Use this timeline for point-in-time evaluation. |
| pending_events.parquet | Eligible text assigned to a session without a completed bar. Rebuild after refreshing prices. |
| publication_events.parquet | Retrospective reconstruction by publication time only. No engagement counts. Keep separate from live evaluation. |

Assign events to the first exchange session closing at or after their timestamp. Use exchange-local dates and UTC timestamps. The latest price session in this snapshot is December 24, 2026. The agent first collected the text on December 25 and 26. All 588 eligible matches therefore await the December 28 close. The empty observed-events table is intentional. By publication date alone, 316 social and 59 news matches line up with completed sessions. These are exploratory observations only. A valid sentiment backtest needs further dated snapshots and outcomes.

The [coverage report](reports/preprocessing_coverage.csv) summarizes eligibility by stock and source. The [exclusions report](reports/preprocessing_exclusions.csv) records zero-based source row positions and reasons. The [retrospective report](reports/retrospective_coverage.csv) shows publication-time counts and matched closing prices. Read stock codes as strings.

## Step 7 - Local sentiment analysis

After preparing the datasets, run the commands below from the project directory. Only the first command on a fresh installation needs network access. It retrieves two public, revision-pinned ONNX models and tokenizers. No credentials or cloud inference are needed.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.features.download
.\.venv\Scripts\python.exe -m sentiment_agent.features.sentiment --compare
.\.venv\Scripts\python.exe -m sentiment_agent.features.sentiment
```

The [XLM-R sentiment model](https://huggingface.co/onnx-community/twitter-xlm-roberta-base-sentiment-ONNX) matched 23 of 24 hand-written labels. The [multilingual DistilBERT model](https://huggingface.co/onnx-community/multilingual-sentiment-analysis-ONNX) matched 18 after combining the two positive and two negative classes. The [comparison](reports/sentiment_checks.csv) uses six examples each for English, Korean, Chinese and Cantonese. These simple examples guide model selection and cannot establish accuracy on market discussions. XLM-R misread the English example about buying undervalued shares.

The scorer runs one item at a time on the CPU to avoid batch-dependent quantization effects. It uses up to 256 tokens around the first matched term. The truncated flag identifies 153 social posts and 60 articles that used a shorter window. The label is the highest probability class. The continuous score is positive probability minus negative probability, ranging from -1 to 1. Tone can differ from the financial implications of a story. In particular, 97 of 100 news records were classified as neutral. Sarcasm, multiple companies in a story and comments about a company's products can mislead the classifier.

The close-time training baseline averages posts and articles separately, then averages the available channel scores equally. The both_present flag identifies two-channel coverage. Missing scores stay null. For comparison, each post's weight is one plus the mean of log(1 + count) divided by log(1 + cap) for each available metric, clipped to one per metric. Heuristic caps are 100 likes, 50 reposts, 10,000 views and 10,000 followers. The overall weight lies between 1 and 2. Missing all counts gives unit weight. News has unit weight. Treat the unweighted score as the baseline because engagement coverage varies by source.

- data/processed/sentiment/items.parquet contains all 588 eligible matches, model revision, probabilities, scores, observation times and engagement weights.
- [Source coverage](reports/sentiment_sources.csv) describes the captured sample and missing metrics. It spans multiple dates and must not be used as a historical feature.
- [Publication-time scores](reports/sentiment_publication.csv) cover 67 stock-session pairs for retrospective exploration only. They exclude engagement weights.
- [Pending scores](reports/sentiment_pending.csv) cover ten stocks assigned to December 28, 2026. This is the first observation of a backlog of posts and articles, not a normal day's volume.
- [Observed scores](reports/sentiment_observed.csv) are empty until price data includes the observation session. Only observed_daily.parquet may supply point-in-time sentiment features for a backtest. Refresh prices, then repeat preprocessing and scoring to incorporate completed sessions. Preserve each snapshot before replacing the input files.

## Step 8 - Daily features and next-session targets

Run offline after Steps 6 and 7 using the same snapshot.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.features.engineering
```

Each row in data/processed/features/sessions.parquet represents one stock at the end of a trading session. Use the row only from available_utc onward. The [feature builder](src/sentiment_agent/features/engineering.py) defines PRICE_INPUTS and TEXT_INPUTS as explicit model column lists. Preserve stock codes as text.

- Price inputs include fractional 1, 5 and 20-session close returns, the prior one-session return and the sample standard deviation of the last 5 and 20 daily returns. Volume changes use the previous session and the preceding 20-session average as denominators. A zero denominator leaves the value missing.
- Support and resistance are the lowest low and highest high of the last 20 completed sessions including the current one. The model inputs express each distance as a fraction of the current close. Split dates start new windows.
- Text inputs include social and news counts, mean scores and their absolute-unit changes from the previous trading session (current minus previous). The enhanced model requires both channels on consecutive sessions. Missing observations stay blank. A measured neutral score can be zero. Weighted scores remain available for comparison.
- Join data/processed/features/targets.parquet by exchange, code and session. Training requires a known target_return and target_available_utc at or before the training cutoff. Keep all target columns out of predictors. The return uses the next raw close divided by the current close minus one. Split crossings are excluded and corporate actions flagged separately.

The [coverage report](reports/feature_coverage.csv) shows 4,690 complete price rows through December 24, 2026. Of these, 4,680 have observed outcomes. The [latest rows](reports/features_latest.csv) have no next close yet. All 588 texts are [pending](reports/sentiment_pending.csv) for December 28, so no historical row qualifies for the enhanced model. The [retrospective report](reports/retrospective_features.csv) shows 57 completed stock-session pairs by publication date for exploration only. Never join this report to model inputs.

## Step 9 - Next-session forecasts

After Step 8 run the [forecast module](src/sentiment_agent/models/forecast.py) locally. No API credentials are used.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.models.forecast
```

The [latest CSV](reports/forecasts_latest.csv) has one row per stock. Read code as text. The reference is the last completed session close in local currency. The no-change benchmark carries it forward. The price model estimates the next fractional return, then multiplies the reference by one plus that estimate to get price_close. Direction is the sign of the estimate. These are unvalidated model outputs. No positions are generated.

Each stock uses up to two years of history. Training excludes outcomes unavailable at the reference bar's cutoff_utc. StandardScaler learns means and scales on the training rows alone. The initial Ridge penalty is fixed at alpha 1.0. A minimum of 60 eligible labeled rows per fit is a provisional guard against short histories, not evidence of predictive power. The enhanced model and matched price model require the same sentiment-covered training dates and complete current features. Missing inputs leave their predictions blank. The main price model uses all eligible price rows.

The first run for each exchange and target date saves forecasts, timestamps, standardized model coefficients, intercepts, input values and scaling parameters in reports/forecasts. Repeating the command reuses the original issued records. After a target closes, refresh the price and text snapshots and rebuild Steps 6 through 8 before issuing new forecasts. Historical evaluation belongs in Step 10 and must refit each fold independently.

The December 26, 2026 run targeted December 28 using December 24 closes. Each [HKEX model](reports/forecasts/HKEX_2026-12-28.json) used 471 labels and each [KRX model](reports/forecasts/KRX_2026-12-28.json) used 465. No observed sentiment labels qualified. See Step 10 for historical results.

## Step 10 - Walk-forward evaluation

Run locally after generating Step 8 features. The evaluator also reads any archived Step 9 forecasts.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.models.evaluate
```

The [evaluator](src/sentiment_agent/models/evaluate.py) uses the latest 240 target sessions per exchange. The first three blocks of 60 are for validation. The last 60 are a separate final test. All stocks on an exchange use the same target dates. Each simulation refits Step 9 on an expanding history up to two years, including earlier test outcomes only once available. Alpha and minimum history stayed fixed. The evaluator checks the saved targets against the following bars. Historical prices may include vendor revisions. The simulated availability delay is an assumption.

- [Daily predictions and actual closes](reports/walk_forward.csv) show training counts, cutoffs, actions and withheld forecasts. A simulated row represents a historical replay.
- [Per-fold metrics](reports/validation_metrics.csv) compare each model and baseline on the same scored dates. Positive mae_improvement means lower mean absolute price error in the stock's currency. Return MAE is in basis points. Direction requires an exact sign match including flat. The no-change forecast always predicts flat. Missing scores remain blank. The enhanced model requires matched price forecasts on the same sentiment-covered history.
- [Final test](reports/final_test.csv) covers September 30 through December 24, 2026. Across 600 price forecasts, 270 matched the direction (45.0%). Return MAE was 248.18 basis points versus 236.94 for no change. Only Hyundai Motor had lower price MAE than no change. This test provides no basis for deploying Ridge as a trading signal. Future tuning needs a fresh test period.
- [Forward tracking](reports/forward_tracking.csv) matches issued forecasts to actual closes by exchange, code and target date. All ten December 28 forecasts are pending. Rebuild the features and rerun evaluation when prices arrive. The archive remains untouched.

The first replay exposed unusually low June 10 KRX volume and two invalid predictions. After confirming matching OHLC values against the Naver feed, the revised replay scored all 2,400 dates without invalid or extreme predictions. The original reports and processed inputs are preserved locally under data/history/pre-audit-2026-12-26. This is a corrected replay of a previously inspected holdout. Do not use it as fresh evidence for model selection.

### Additional pre-open evaluation

The [pre-open model](src/sentiment_agent/models/preopen.py) uses domestic price changes, exchange peers and public US prices available 30 minutes before the next domestic open. The [market data adapter](src/sentiment_agent/ingest/overnight.py) downloads two funds per exchange and the US instruments of the five Hong Kong companies via yfinance. No additional key is needed. A US bar becomes eligible 30 minutes after the scheduled New York close. A new run after that deadline can fetch the completed session even if prices were already requested that morning.

Each fit uses expanding daily history, at least 90 known outcomes, training-only standardization and a fixed Ridge penalty of 30. The Hong Kong model falls back to market funds when the company instrument has insufficient history. Simulations keep no-change forecasts on days without fresh usable inputs. A live pre-open forecast requires a fresh US bar and actual receipt before the deadline.

- [Daily predictions](reports/preopen_predictions.csv) record the cutoff, most recent training outcome, US information time, forecast, actual close and method.
- [Per-stock results](reports/preopen_metrics.csv) include price MAE, basis-point errors and direction matches. [Market and pooled results](reports/preopen_summary.csv) include up and down frequencies and historical resampling ranges. The 2024 check uses prices through December 24, 2024. The three validation blocks and final comparison use the same recent dates as the original model.
- The pre-open model matched 365 of 600 directions with mean absolute return error of 218.74 basis points versus 236.94 for no change. Nine stocks had lower price MAE than both baselines. Kia underperformed. The [assessment](ASSESSMENT.md) details forecast timing, previously inspected dates and sampling uncertainty.
- [Pre-open tracking](reports/preopen_tracking.csv) compares the market forecast, the same forecast with the provisional sentiment adjustment and no change. Only a snapshot at most 24 hours old with two contributing social platforms and news can supply the adjustment. The 24-hour limit applies to the report cutoff. Eligible texts come from the preceding ten days. Original issues stay in reports/preopen. Actual closes populate errors and direction hits after the next price refresh. Split crossings are excluded.

### Automaker comparison and source checks

The [automaker model](src/sentiment_agent/models/automakers.py) compares the earlier Korean fund model with an industry-specific alternative for Kia and Hyundai. Both keep the same price targets, domestic features, US cutoff and rolling daily fits. The alternative replaces semiconductor fund returns with the average of US-traded Toyota and Honda returns and the average of their intraday moves. It clips training outcomes at ±4%, sets the Ridge penalty to 100 and scales the predicted return by 0.65. Missing peer data falls back to the earlier model for historical evaluation. Live estimates require actual receipt of both peer prices.

The 2024 development comparison informed this fixed specification. The second half of 2025 was withheld from candidate design and used to decide which stocks would use it. The peer model improved both direction and price error for Kia. Hyundai retains the prior model. The 2026 comparisons reuse previously inspected dates. The [paired comparison](reports/automaker_metrics.csv) includes a weaker 2023 result, and [daily predictions](reports/automaker_predictions.csv) retain every eligible outcome. [Selected summary](reports/selected_summary.csv) uses the new rule for Kia only. The [tracking table](reports/automaker_tracking.csv) preserves both peer estimates separately from all original issues.

The two optional commands below fetch public data without account keys. The first checks regular KRX closes and the latest settled after-market quotes. The second samples Mastodon’s public hashtag timelines for a separate engagement check. These commands do not start Apify or Exa. Run the cached rebuild after updating either source. Use the normal price refresh first if the local price history is stale.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.ingest.confirmation
.\.venv\Scripts\python.exe -m sentiment_agent.ingest.supplement --fetch
.\.venv\Scripts\python.exe -m sentiment_agent.pipeline rebuild
```

The [Mastodon summary](reports/public_supplement.csv) counts public matches with explicit repost and account follower fields. Each tag uses at most 40 recent public results. The [adapter](src/sentiment_agent/ingest/supplement.py) checks a ten-day UTC window, removes repeated URLs per stock, rejects sensitive or non-public posts and uses additional company context for ambiguous tags. Counts may be partial across servers. Accounts can represent publishers, automated feeds and individuals. Links and per-post values stay local. Supplementary posts never enter the assessment mention totals, sentiment or forecasts.

## Step 11 - Indicative positions

Run the [signal engine](src/sentiment_agent/models/signals.py) locally after Steps 8 through 10.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.models.signals
```

The [latest positions](reports/signals_latest.csv) include the evaluation time, target close, forecast, supporting data, test metrics and reason for each decision. Read code as text. Regenerate this snapshot when inputs change and treat positions as expired at target_close_utc. The engine reads only local files and places no orders.

These provisional research rules have not been backtested as a trading strategy.

- **Withheld** means the evidence is insufficient. Require a current forecast aligned with the latest price bar, no flagged corporate action or price disagreement, two observed social sources, news, consecutive sentiment features and an enhanced forecast trained on at least 60 paired rows. Reject absolute predicted returns of 50% or more.
- The enhanced and matched price models must both cover all 60 dates in the final test ending at the reference session, with no flagged extreme predictions. Enhanced price MAE must beat both the matched price model and no change. Enhanced direction accuracy must exceed 50%. Price-only predictions remain visible for context.
- **Flat** means the checks passed but the expected move is no larger than the enhanced model's test MAE, combined sentiment is neutral or disagrees with the forecast, or the predicted close reaches or crosses the trailing 20-session support or resistance. MAE is a heuristic threshold, not a confidence interval.
- **Long** requires a remaining upward forecast with positive sentiment. **Short** requires a remaining downward forecast with negative sentiment.

On December 26, 2026 all ten positions for December 28 were withheld. Pending texts cannot supply observed features for December 24. Enhanced forecasts and matched validation results are unavailable.

## Step 12 - Visual reporting and forward research

Open [Market Lens](reports/market_report.html) in any modern browser. It works offline, including exchange switching, sorting and individual stock details. The Streamlit dashboard adds interactive charts, ranking downloads, article links, and the validation and tracking tables. [Source coverage](reports/source_coverage.csv) counts items with reported engagement. Price disagreements remain visible.

The rolling ten-day window ends at the latest recorded source cutoff. The report averages social scores by source, then weights the mean social score and Exa score equally. These window scores are separate from the daily close-time features in Step 8. Missing coverage stays explicit. The report uses the archived Kia peer forecast when available. All other stocks prefer the [pre-open forecast](reports/preopen_tracking.csv) for the current target. When unavailable, it can show the [earlier research forecast](reports/research_tracking.csv) or the original price model. The model name identifies which estimate drives the direction. See [assessment notes](ASSESSMENT.md) for the adjustment, coverage limitations and corrected results. The ten-day estimate never authorizes a position. Read the position and direction separately.

## Step 13 - Rebuild and refresh

The default automation uses saved snapshots and the local model files. The first command below runs the complete cached workflow. The second starts the local dashboard.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.pipeline rebuild
.\.venv\Scripts\python.exe -m streamlit run dashboard/app.py
```

The [pipeline](src/sentiment_agent/pipeline.py) discovers dated Apify runs, the latest complete ten-stock Exa batch and the latest price cutoff. It records stages and actor builds in data/manifests/rebuild.json. The history under data/history/observations preserves first sightings across later rolling exports. After resolving a failure, rerun the command. It reuses raw caches and local classifications keyed by exact text, matched term and model revision. It preserves issued forecast files. On a fresh machine without raw inputs, open the standalone report or run the dashboard on the exported snapshot. A full rebuild requires source snapshots and the ONNX models.

For a new market close, the following command fetches public prices and updates all available tracking tables. Use it after both exchanges have closed and the 15-minute publication delay has passed. It does not run Apify or Exa.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.refresh prices
```

After the US session closes and the 30-minute publication delay passes, run this additional command at least 30 minutes before the next local open. It uses public price data, existing local text snapshots and the cached classifiers. It refreshes the overseas funds, company instruments and Toyota and Honda. On first use it retrieves 2022–2024 domestic history. It reuses completed snapshots and preserves the first forecast for each target. Without the overseas data, the regular workflow still generates the original comparisons.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.refresh preopen
```

A fresh live collection is optional. Install the dependencies and download the two public classifiers once as in Step 7. Configure credentials in a private .env. Check Apify Free and verify an Exa Starter balance with automatic recharge disabled. Run the following only when the balance is verified. The input is a dollar amount, never an API key.

```powershell
$remaining = Read-Host "Remaining verified Exa Starter credit in USD"
.\.venv\Scripts\python.exe -m sentiment_agent.refresh all --confirmed-starter-credit $remaining
```

This runs a bounded Naver refresh, Daum and Moomoo pages, four public Telegram jobs, LIHKG listing and threads, Exa, domestic prices and the cached workflow. Use the separate preopen command after the US close. It skips completed jobs, stops for incomplete attempts and does not schedule new runs. The balance flag is a manual check and cannot verify billing settings. Do not run live collection if the free limits cannot be confirmed. Individual jobs in Steps 3–5 remain available for diagnosis. Rebuild from cache after a partial run. Deeper paging used in the initial sample is separate from the daily refresh.

### Reproduce the historical model and sentiment study

The extracted review ZIP can rerun the study offline after setup. This command fits the market candidates and the rolling sentiment model using the fixed numeric inputs. It never starts collection or changes issued predictions.

```powershell
.\.venv\Scripts\python.exe -m sentiment_agent.study replay
```

See [VALIDATION.md](VALIDATION.md) for the model selection rule, chronology, failure analysis, paired sentiment comparisons and timing checks. The **Sentiment impact** tab shows the study and the registered forward comparisons separately. A cached rebuild scores pending cases after their verified price bars arrive. It preserves the fixed comparison snapshot. Use the price refresh above on the original development machine for new closes.

## Step 14 - Verification and local handoff

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m sentiment_agent.review
```

The review command writes output/Market-Lens-review.zip from an explicit list of source, configuration, test and report files. It excludes raw posts, credentials, model binaries, private run manifests and the virtual environment. Open reports/market_report.html after extraction or install the dependencies and start the dashboard. The public article links only open on request. No repository, background schedule, external submission or order execution is part of these commands.
