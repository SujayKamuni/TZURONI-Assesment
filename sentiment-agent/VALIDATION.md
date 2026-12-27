# How much does sentiment contribute?

**27 December 2026 · Research snapshot for HKEX and KRX**

The evidence is mixed. The historical reconstruction got **14 more directions right in 404 cases** when we added both text signals. Mean absolute error rose by **0.86 basis points**. Seven of those additional hits came on a single date. The forward test currently has ten registered forecasts and **zero observed outcomes**. Those forecasts remain experimental.

[Review the forecast table](reports/market_report.html) · [See the assessment checklist](ASSESSMENT.md) · [Read the two-page brief](output/pdf/Market-Lens-results.pdf)

## 1. Where the existing model struggles

Each target is the closing price of the next local trading session. The reference is the preceding regular close. The comparison uses the existing daily pre-open Ridge forecast, including the automaker version for Kia, **before any text adjustment**. Each stock has 240 recent targets. Accuracy means an exact up, down or flat match. Mean absolute error (MAE) equals the mean of the absolute difference between predicted and actual returns, multiplied by 10,000. One basis point (bp) is 0.01% of the reference price.

| Condition | Cases | Correct direction | MAE (bp) | MAE outside the condition (bp) |
| --- | ---: | ---: | ---: | ---: |
| Trailing 20-session daily volatility at least 3% | 1,201 | 59.20% | 301.17 | 174.25 |
| Log volume at least 2 standard deviations above the prior 20 sessions | 138 | 55.80% | 295.74 | 234.23 |
| Local index moved at least 2% on the target day | 685 | 67.15% | 382.46 | 179.97 |
| Target stock moved at least 4% | 472 | 67.58% | 594.07 | 150.54 |
| Vendor-reported earnings event in the interval | 31 | 58.06% | 313.75 | 236.77 |
| No fresh US session or missing overseas inputs | 50 | 2.00% | 243.22 | 237.65 |

The groups overlap. The model often got the direction right during a large move but understated its size. For missing overseas data the historical rule predicted no change, and only one of those 50 closes was flat. Target-day moves and approximate vendor earnings timestamps are diagnostics only. Event coverage is incomplete. Neither the future index move nor the event flags enter the models.

[All stocks and segments](reports/failure_analysis.csv) · [Five largest errors per stock](reports/largest_errors.csv)

## 2. Price features and timing

The [feature builder](src/sentiment_agent/features/study.py) combines the audited local bars with earlier market history beginning in 2022. The pre-open cutoff is 30 minutes before the next scheduled local open. We use the exchange calendars, allow 15 minutes after a local close and 30 minutes after a US close, and align overseas inputs backwards in time. FX and crude returns are delayed 36 hours from midnight UTC on each date label, with a four-day maximum age. These are modeled availability times. Historical data retrieved later can include revisions.

- The smaller Ridge model uses the stock and basket returns, regional and sector funds, overseas company instruments where available, and Toyota and Honda for Kia. It keeps the existing Kia training-return clip of ±4%, penalty of 100 and forecast multiplier of 0.65.
- Expanded models also use 5- and 20-session returns and volatility, 14-session simple RSI, normalized MACD and signal, Bollinger position and width, volume surprise, intraday range, index-relative performance, Hang Seng or KOSPI returns, local FX, energy and industry proxies.
- The fixed inputs contain realized outcomes and diagnostic fields for audit. An explicit list selects predictors. Training-only medians and scaling are recomputed for every fit. A new month uses the previous two years of labels available by its first cutoff and a minimum of 90 active rows. Outcomes and predictions are bounded for fitting and forecasting. Scoring uses the unmodified realized returns.

## 3. Comparing market models

The [benchmark](src/sentiment_agent/models/benchmark.py) compares the smaller monthly Ridge model with expanded Ridge, logistic classification converted to an expected return using training-group means, random forest, XGBoost, LightGBM and an ensemble. The ensemble gives half its weight to the smaller model and splits the rest across the five alternatives.

Only 2024 results determine model choice. A stock switches if an alternative reduces MAE by at least 1% without fewer direction hits, with at least 120 cases. The rule chose the ensemble for HSBC and the smaller monthly Ridge for the other nine stocks. We retained separate checks for each half of 2025 and replayed 2026. These dates have been examined during development. They are not a fresh holdout.

| Matched market-only comparison | Cases | Current direction | Candidate direction | Current MAE (bp) | Candidate MAE (bp) |
| --- | ---: | ---: | ---: | ---: | ---: |
| All stocks, common 2026 dates | 2,400 | 60.58% | 61.29% | 237.76 | 238.00 |
| Last 60 sessions per stock | 600 | 61.67% | 61.67% | 215.94 | 215.85 |
| Kia, common 2026 dates | 240 | 52.08% | 52.92% | 265.28 | 264.68 |
| Kia, last 60 sessions | 60 | 51.67% | 55.00% | 201.35 | 201.41 |

The candidate got 1,471 directions right against 1,454. It reduced error slightly in the last 60 sessions but raised it on the full common period. We kept the issued estimates and saved all candidate forecasts separately. The full 2026 monthly study has 2,420 eligible rows. The table uses the 2,400 rows also in the original daily evaluation.

[All candidates by period](reports/model_benchmark.csv) · [Matched results](reports/common_dates.csv) · [Row-level predictions](reports/benchmark_predictions.csv.gz) · [Separate forward comparison](reports/shadow_tracking.csv)

## 4. Isolating the text signal

### Publication-time reconstruction

We combined a bounded public Telegram history with the existing Apify sample and Exa headlines. Fifty cached Exa Lite searches covered five 18-day windows per stock. The recorded cost of these additional searches was **$0.20 in Starter credits**. No refresh is needed to replay the study. We filtered publication times, required company matches and deduplicated within each stock by source identifier and normalized content. The local multilingual XLM-R classifier scored **685 social matches and 467 news matches**. These counts include recent matches and can overlap across stocks.

A historical cutoff admits items published in the previous ten days after an assumed delay of one hour for social and 36 hours for headlines. It uses no historical engagement weights. Actual collection happened later, so coverage, search rankings, edits, missing posts and publication timestamps can all bias this exercise. The social sources include news-oriented channels. These observations are separate from the production features that require a real first-observed timestamp.

The social score averages within each platform, then gives platforms equal weight. News uses the mean headline score. The combined score is their average. Each score is positive probability minus negative probability. The fixed adjustment is **0.25 × trailing 20-session volatility × tone** in return units. Sentiment alone omits the market forecast but still uses volatility for scale. The issued report uses its frozen text snapshot, which can include richer news text.

Of the last 600 stock-date pairs, 404 across 62 dates had at least one social platform and news. All variants below use these same 404 outcomes. The operational estimate requires two social platforms and news. The more permissive reconstruction is a sensitivity study.

| Inputs | Directions correct | Accuracy | MAE (bp) | Error reduction vs market (bp) |
| --- | ---: | ---: | ---: | ---: |
| Market only | 245 | 60.64% | 217.97 | 0.00 |
| Market + social | 259 | 64.11% | 218.46 | −0.49 |
| Market + news | 259 | 64.11% | 219.61 | −1.64 |
| Market + both | 259 | 64.11% | 218.83 | −0.86 |
| Sentiment alone | 192 | 47.52% | 240.13 | −22.16 |

**Kia** had 57 eligible cases. The combined rule got 33 directions right compared with 29 for the market model, from 50.88% to 57.89%. MAE rose from 206.01 to 207.14 bp. The direction difference has a wide interval of −3.51 to +17.54 percentage points.

### Checks on the result

- **Uncertainty.** We generated 2,000 bootstrap replicates. Each resamples circular blocks of five consecutive observed dates until it reaches the original date count, keeping all stocks on a date together. The combined rule gained 3.47 percentage points in direction with a 95% interval of +0.24 to +7.27. Error reduction ranged from −2.32 to +0.77 bp. The intervals are descriptive and unadjusted for multiple comparisons. The overlapping text windows can induce dependence longer than a block.
- **Fresh US data.** On 27 November, eight baseline forecasts were flat. Seven became correct after adding tone. Excluding that date leaves 396 cases. Accuracy moved from 61.87% to 63.64%, with a difference interval of −0.26 to +3.75 percentage points. MAE increased from 214.38 to 215.47 bp.
- **Two platforms plus news.** Just 36 cases across six dates and nine stocks qualify. Accuracy rose from 72.22% to 77.78%, and MAE fell by 0.64 bp. We do not estimate intervals with fewer than 20 dates.
- **Timing.** Adding a day of delay leaves 381 matched cases. The combined forecast had MAE of 217.34 bp with the original timing and 217.22 bp with the delay. The market-only forecast had MAE of 216.74 bp on the same rows.
- **Placebo.** In 268 of 1,000 trials, shifting each stock’s tone sequence cyclically produced error as low as or lower than the unshifted sequence. This is a diagnostic and does not establish causality.
- **Learned weights.** A pooled Ridge fit predicts standardized market residuals using social and news tone. It uses at least 90 settled examples over 20 prior dates, excludes the same target date and limits the adjustment to half a volatility unit. Across 302 eligible cases, direction accuracy fell from 62.25% to 60.93% and MAE rose from 211.72 to 212.55 bp. This model remains experimental.

[Coverage](reports/reconstruction_coverage.csv) · [Comparison and intervals](reports/sentiment_comparison.csv) · [By stock](reports/sentiment_by_stock.csv) · [Matched cases](reports/sentiment_trials.csv) · [Placebo](reports/sentiment_placebo.csv)

### Real-time comparison

Ten [trial records](reports/trials) preserve six variants for the 28 December close. They use only data seen by the original text cutoff. Two variants reproduce the original market-only and combined estimates. The others isolate social, news, sentiment alone and engagement weighting. The registration timestamp must follow the original issue and precede the deadline 30 minutes before open. Split crossings are excluded. The trial files are write-once.

The [forward cases](reports/prospective_trials.csv) and [forward metrics](reports/prospective_metrics.csv) are separate from the historical reconstruction. No outcomes were available on 27 December. After verified bars arrive, the local price refresh and rebuild score them by exchange, ticker and target session. A single session cannot establish persistent improvement. Continue collecting independently observed dates before changing the model or enabling positions.

## Reproduction

After [setup](README.md#recreate-the-environment-in-a-fresh-copy), run `python -m sentiment_agent.study replay` with the project environment active. It uses the bundled [dated inputs](reports/study_inputs.csv.gz), [reference predictions](reports/study_reference.csv.gz), [derived text scores](reports/reconstructed_scores.csv), [daily prices](reports/daily_prices.csv) and forecast archives. It refreshes the study tables without changing issued forecasts, calling providers or rerunning text classification.

The original development environment also supports `python -m sentiment_agent.study build` from the matching private market and text caches. The additional collectors are [market context](src/sentiment_agent/ingest/context.py), [social history](src/sentiment_agent/ingest/archive_social.py) and [historical news](src/sentiment_agent/ingest/archive_news.py). Only the news archive requires the existing Exa key and explicit verified free credit. The regular refresh never starts this historical collection. Historical search results can change. The bundled numeric replay is the reproducible comparison.
