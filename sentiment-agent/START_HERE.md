# Market Lens · HKEX and KRX

**Reviewer guide · 27 December 2026**

Open [the interactive report](reports/market_report.html) after extracting the ZIP. It runs offline in a browser with JavaScript enabled. No installation or API keys are needed to review the forecasts. The [two-page brief](output/pdf/Market-Lens-results.pdf) is a printable summary.

## A two-minute review

1. Start with **Kia (000270)**. The 24 December regular close was **111,500 KRW**. Overnight market data gave **111,531 KRW** for the next close. The recorded sentiment adjustment added about **68 KRW**, for an experimental estimate of **111,599 KRW** on 28 December.
2. Switch between **KRX** and **HKEX**. Each market has five stocks. Sort by social mentions, sentiment or direction, then select a company to see its price chart, forecast, support, resistance and sources.
3. Open **See the sentiment test**. Select a company, change the minimum source count, delay the inputs or check the forward test. The accuracy comparison uses the same stocks and dates within each sample.
4. For the data and code, see the [assessment checklist and Apify actor IDs](ASSESSMENT.md), [validation methods](VALIDATION.md), [source coverage](reports/source_coverage.csv), [news references](reports/news_index.html) and [setup guide](README.md).

## What the results show

- **Market models.** A candidate got 17 more directions right across 2,400 historical forecasts, but average error rose slightly. The issued forecasts remain unchanged. The candidate is recorded separately.
- **Sentiment.** In a reconstruction of 404 stock-date pairs, adding social and news scores increased direction accuracy from 60.64% to 64.11% and raised mean absolute error from 217.97 to 218.83 basis points. The posts and headlines were retrieved later. Their precise historical availability is unknown.
- **Forward test.** Ten comparisons were recorded before the 28 December opening deadlines. No target closes were available at the review date. All positions are withheld. The report is a dated research snapshot and places no orders.

## Reproduce the work

The ZIP contains Python source, tests, pinned dependencies, derived inputs, issue-time forecasts and reports. Follow [fresh-copy setup](README.md#recreate-the-environment-in-a-fresh-copy) with Python 3.12 on Windows. Then run these commands from the extracted folder in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m sentiment_agent.study replay
.\.venv\Scripts\python.exe -m streamlit run dashboard/app.py
```

The first installation requires access to the package index. The tests, study replay and dashboard use local files. The replay refits the market candidates and the historical sentiment adjustment from frozen numeric data. It never requests provider credits. Full collection and text classification require separate source access, model downloads and fresh observations. Private tokens, raw posts, account identifiers and downloaded model weights are excluded from this copy.
