# Assessment review · 27 December 2026

Open [Market Lens](reports/market_report.html) in a browser. Choose HKEX or KRX, sort the ranking and select a company. The report works from disk without external scripts or credentials. The [Streamlit dashboard](dashboard/app.py) adds validation tables, article links and CSV downloads.

## Results at a glance

The selected market models predicted the direction correctly in 370 of 600 historical cases, five more than the previous pre-open model. The updated rule applies to Kia only. All ten stocks have at least two social platforms plus Exa. Six stocks have three platforms. Sentiment still requires forward testing.

| Historical model | Direction correct | Mean absolute return error |
| --- | ---: | ---: |
| Previous close carried forward | 5 / 600 (flat predictions only) | 236.94 basis points |
| Original Ridge at the domestic close | 270 / 600 (45.00%) | 248.18 basis points |
| Pre-open Ridge with overseas market data | 365 / 600 (60.83%) | 218.74 basis points |
| Pre-open models using the automaker rule for Kia | 370 / 600 (61.67%) | 215.94 basis points |

Each comparison uses the same 60 target sessions per exchange, from 30 September to 24 December 2026. This table excludes sentiment. The [separate text study](VALIDATION.md) measures its incremental effect. Return errors divide absolute price errors by the previous close. One basis point is 0.01 percentage points. Direction requires a correct up, flat or down prediction. The no-change model's useful comparison is price error. Of the 600 observed returns, 53% were negative.

## Requirement check

| Assessment requirement | Implementation and evidence | Result |
| --- | --- | --- |
| Python agent for five assets on each exchange | [Asset list](config/assets.csv) and [pipeline](src/sentiment_agent/pipeline.py) | Five HKEX and five KRX equities. Tickers preserve leading zeros. |
| Use Apify and at least two listed social sources per exchange | Moomoo, LIHKG and public Telegram for HKEX. Naver Finance, Daum Finance and public Telegram for KRX. [Source coverage](reports/source_coverage.csv) | All ten stocks have at least two contributing platforms. Telegram now covers all ten. |
| Last ten days of social posts, ticker, cashtag and keyword matching | [Collectors](src/sentiment_agent/ingest/collect.py) retrieve public board and feed pages. [Exporter](src/sentiment_agent/ingest/export.py) checks company names, aliases, codes, qualified symbols and cashtags. | 484 explicit stock-post matches after deduplication in the 240 hours ending 26 December at 17:07:44 UTC. Coverage is sampled. |
| UTC text and engagement aligned with bars | [Preparation](src/sentiment_agent/prepare/dataset.py) records publication and first observation separately. [Coverage](reports/source_coverage.csv) counts items with each field. | 350 matches have likes and 438 have views. A [separate engagement sample](reports/public_supplement.csv) provides repost and account follower counts for 140 additional matches. |
| Recent Exa news | [Exa ingestion](src/sentiment_agent/ingest/news.py) and [article index](reports/news_index.html) | 100 matches at the individual search cutoffs. One aged out before the common cutoff. All stocks have news. |
| Ticker, name, price, sentiment, direction, position, support and resistance | [Hong Kong ranking](reports/HKEX_ranking.csv) and [Korea ranking](reports/KRX_ranking.csv) | Last completed close on 24 December in local currency. The 20-session range includes that day. All positions are withheld. |
| Sortable visual report per exchange | [Portable report](reports/market_report.html) and dashboard | Sort by mentions, signed sentiment, signed forecast return or ticker. Select a stock for details. |
| Predict n+1 with sentiment and check results | [Pre-open forecasts](reports/preopen_tracking.csv), [earlier research](reports/research_tracking.csv) and [original forecasts](reports/forward_tracking.csv) | Ten forecasts for 28 December saved with and without sentiment. [Kia and Hyundai estimates](reports/automaker_tracking.csv) have their own archive. Actual closes are pending. |
| Out-of-sample validation | [Selected models](reports/selected_summary.csv), [prior comparison](reports/preopen_summary.csv), [per-stock metrics](reports/preopen_metrics.csv) and [historical predictions](reports/preopen_predictions.csv) | 2,400 recent walk-forward comparisons and 2,399 earlier historical checks. The operational sentiment model needs additional date-stamped observations. |
| Model and sentiment comparisons | [Failure analysis](reports/failure_analysis.csv), [market candidates](reports/model_benchmark.csv), [sentiment tests](reports/sentiment_comparison.csv) and [registered trials](reports/prospective_trials.csv) | The candidate got 17 more of 2,400 directions right, with slightly higher error. The reconstructed text comparison covers 404 cases. All 10 registered outcomes are pending. |
| Reproducibility and submission | Actor identifiers below, blank [.env.example](.env.example), [setup](README.md) and local review ZIP | The ZIP contains the source, tests and derived study data. It excludes tokens and private source snapshots. Live collection supports reviewer-owned credentials. |

## What the scores mean

The local multilingual model produces positive, neutral and negative probabilities. Tone is positive minus negative. The report averages posts within each source and then averages social sources equally. It gives social and Exa news equal weight. One text can match multiple stocks. Mentions count eligible stock-post pairs. They do not measure unique users or total market discussion.

| Market | Eligible stock-post matches | Coverage details |
| --- | ---: | --- |
| HKEX | 87 | 53 Moomoo, 3 LIHKG and 31 Telegram. Telegram supplied 13 for Tencent, 11 for Xiaomi, 4 for Alibaba, 2 for Meituan and 1 for HSBC. |
| KRX | 397 | 168 Naver, 153 Daum and 76 Telegram. Telegram supplied 21 for Kia, 6 for NAVER, 22 for Samsung, 15 for Hyundai and 12 for SK hynix. |

Telegram fills the LIHKG gaps for Tencent and Xiaomi and the Daum gaps for Kia and NAVER. All Telegram channels count as one platform. Some posts concern products, company news or promotions. The sample is subject to source selection, pagination, translation and classification errors. A single LIHKG post can influence a stock's score as much as all its Moomoo matches combined.

All 107 Telegram matches have channel audience counts and 51 carry a forwarded-message indicator. These describe channel reach and message origin. Neither establishes the individual author's follower count or how often the post was shared. Public Moomoo profile checks yielded no reliable additional counts. Missing data stays blank in the records.

The optional [Mastodon supplement](reports/public_supplement.csv) covers all ten tickers separately. It counts 140 public stock-post matches with both [repost totals](https://docs.joinmastodon.org/entities/Status/#reblogs_count) and [account followers](https://docs.joinmastodon.org/entities/Account/#followers_count). Twenty-five matches had at least one repost. Twenty-five came from accounts marked as automated. Counts reflect the collecting server's view and are not an estimate of total engagement. Meituan and NAVER each had only one match. These additional records are excluded from all assessment scores and forecasts. They cannot fill missing metrics for posts on other platforms.

## Price verification

The two Korean feeds differed on 338 closes. The [evidence register](config/krx_confirmed.csv) identifies 14 corrections that matched the full alternate bar and an independent close. The September 2025 checks use [the market closing report](https://news-wa.com/article/economy/stock/2025/09/18/20250918500023) and [NAVER's investor table](https://navercorp.com/en/investment/stock?page=31). [Yonhap](https://www.yna.co.kr/amp/view/AKR20251002163800008) corroborates the October Samsung close. The 2026 values match [FinanceData's KRX snapshots](https://github.com/FinanceData/fdr_krx_data_cache/tree/master/data/listing/krx). The correction rule requires the same instrument, date, alternate close and matching open, high, low and volume. The [audit file](reports/price_audit.csv) retains both vendor values.

The [regular and after-market checks](reports/krx_confirmation.csv) confirm the regular close on all 324 remaining vendor differences and on all 300 Korean test rows. The public [Stock Analysis price table for Kia](https://stockanalysis.com/quote/krx/000270/history/) illustrates the regular-close source. [Naver publishes after-market quotes](https://www.naverfincorp.com/report/reportView?articleId=32325). On 24 December, Kia's 111,500 KRW regular close and 111,900 KRW after-market quote refer to different sessions. The alternate prices for Hyundai and NAVER also matched after-market quotes. The exact cause of the Samsung and SK hynix differences remains unconfirmed. The model uses the independently corroborated regular closes. Earlier archives preserve the original information at issue.

## What was tested

The [original evaluator](src/sentiment_agent/models/evaluate.py) refits a standardized Ridge regression on known price and volume outcomes. Three 60-session validation blocks precede the last 60 sessions on each exchange. Five Yahoo bars on 10 June 2026 had less than 1% of Naver's volume with identical OHLC prices. Using the complete Naver bars removed extreme predictions. The 14 additional corrections above were applied before recomputing both comparison models. The 2026 test dates were already inspected during the audit and model development. Treat these comparisons as research results.

The [pre-open model](src/sentiment_agent/models/preopen.py) uses a later decision time, 30 minutes before the next local open. It considers the domestic move, the median move of the five stocks in each market and completed US returns. [Overseas inputs](src/sentiment_agent/features/overnight.py) include EWH and KWEB for Hong Kong, EWY and SOXX for Korea, and eligible US-listed or OTC instruments for the Hong Kong companies. A US bar becomes eligible 30 minutes after its scheduled close. Historical vendor data may be revised. The publication delays are assumptions.

Each fit uses only earlier labels known by the cutoff, at least 90 usable rows, training-only standardization and a Ridge penalty of 30. Inputs are clipped to ±20%, training returns to ±15% and forecasts to ±12%. Historical simulations use no change when fresh inputs or adequate training data are unavailable. Those cases remain in the score, including 10 of the latest 600. New pre-open estimates require a fresh eligible US session.

| Period | Predictions | Direction correct | Pre-open error in basis points | No-change error in basis points |
| --- | ---: | ---: | ---: | ---: |
| 2024 historical check | 2,399 | 59.11% | 164.21 | 176.23 |
| 2026 validation 1 | 600 | 61.17% | 251.58 | 279.58 |
| 2026 validation 2 | 600 | 56.17% | 251.65 | 270.47 |
| 2026 validation 3 | 600 | 63.33% | 231.89 | 258.15 |
| 2026 final block, HKEX | 300 | 65.67% | 170.54 | 194.75 |
| 2026 final block, KRX | 300 | 57.67% | 261.34 | 279.14 |

The 2026 rows use the selected models. The 2024 row evaluates the original pre-open model. That check uses separate dates and expanding training history beginning in 2022. It ends on 24 December 2024 and excludes unavailable reference prices or outcomes. The [uncertainty calculation](src/sentiment_agent/models/comparison.py) resamples circular blocks of five target dates 2,000 times, keeping stocks on each date together. The middle 95% of the pooled 2026 final-block scores ranges from 56.41% to 66.72% for direction. Error reduction versus no change ranges from 7.30 to 34.52 basis points. The KRX-only error reduction range includes zero. Selected market forecasts beat no change on price MAE for all ten stocks in the latest block. These ranges describe historical variation and do not account for model selection.

## Kia and Hyundai

The [automaker comparison](reports/automaker_metrics.csv) keeps the same domestic inputs and EWY market fund. It replaces SOXX with average daily and intraday returns of US-traded Toyota and Honda. It uses a Ridge penalty of 100, clips training outcomes at ±4% and scales the predicted return by 0.65. This reduces the effect of extreme days. Missing peer quotes trigger the original model in historical comparisons. The rules were chosen on 2024 data after testing several sector and broad-market inputs. The separate second half of 2025 guided adoption. It is no longer an untouched final test.

| Kia period | Forecasts | Earlier direction | New direction | Earlier error in basis points | New error in basis points |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2023 earlier check | 243 | 56.38% | 52.67% | 120.12 | 120.37 |
| 2024 development | 239 | 51.88% | 54.39% | 179.74 | 178.45 |
| Second half of 2025 | 124 | 51.61% | 53.23% | 135.97 | 132.53 |
| 2026 all four blocks | 240 | 47.08% | 52.08% | 271.92 | 265.28 |
| Latest 60 sessions within 2026 | 60 | 43.33% | 51.67% | 229.39 | 201.35 |

The latest Kia result was 31 correct directions versus 26. The paired five-day block resampling range for the gain was −3.33 to +21.67 percentage points, so a consistent directional advantage remains uncertain. The latest price MAE fell from 2,326.16 to 2,040.38 KRW. No change had return error of 204.95 basis points in that block, and beat both models during the 2025 check. Hyundai's 2025 direction accuracy declined, and its latest return error increased. Its original model remains active.

The [paired predictions](reports/automaker_predictions.csv) show all comparison dates. The [issued forecasts](reports/automaker_tracking.csv) retain their original values from before the last 14 historical corrections. A full replay recomputes evaluation results while preserving these forecasts.

## What the sentiment study found

The [historical study](VALIDATION.md) used later-retrieved headlines and public discussion. On 404 matched forecasts across 62 dates, adding both signals raised correct direction from 60.64% to 64.11%. Mean absolute error rose from 217.97 to 218.83 basis points. Only 36 examples had two social platforms plus news. Seven of the 14 additional direction hits came on 27 November when there was no fresh US bar. This reconstruction cannot demonstrate a live edge.

## Forward validation

The first social and news observations arrived after the last completed close. The operational supervised sentiment model has no eligible historical labels yet. Publication dates alone cannot establish when a text or engagement count was available to the agent.

The new pre-open estimate adds 0.25 × 20-session daily volatility × combined sentiment to the market model's return when the snapshot is recent and covers two social platforms and Exa. This coefficient is provisional. [Tracking](reports/preopen_tracking.csv) preserves both estimates from the same issue time, along with the no-change benchmark. After prices arrive, it records absolute errors, return errors and direction hits, excluding split crossings. Earlier forecast files stay unchanged. A new forward period is required to test sentiment's contribution. No forecast triggers an order.

## Apify actors verified against account metadata

| Actor | ID | Use |
| --- | --- | --- |
| apify/web-scraper | moJRLRc85AitArpNN | Public Moomoo, LIHKG, Daum and Telegram pages |
| hgservices/naver-stock-discussion-scraper | xXFbG2oX6UpaPtcTC | Naver stock boards |
| claude_code_reviewer/lihkg-scraper-en | PJDFRxJdpPknN9nYn | Failed search pilot only. No scored data from this actor. |

Exa uses its own news search API. Public market bars require no additional API key. Keep credentials in the local environment. A reviewer can inspect the frozen report without keys.
