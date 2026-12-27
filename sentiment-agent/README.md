# Market Lens

Market Lens predicts the next closing price for five Hong Kong stocks and five South Korean stocks. It combines market data with sentiment from public discussions and Exa news.

## View the results

After extracting the review ZIP, open `reports/market_report.html` in a browser. No installation or API keys are needed. Select a stock to see its forecast, then choose **See the sentiment test** to compare predictions with and without sentiment.

[One-page summary](output/pdf/Market-Lens-Validation-Summary.pdf) | [Detailed results](output/pdf/Market-Lens-Validation_Detailed.pdf) | [Validation methods](VALIDATION.md)

## What we found

- The market model predicted the correct direction for **370 of 600 forecasts (61.67%)** in the last 60 trading sessions per stock.
- On 404 matched historical forecasts, adding sentiment raised direction accuracy from **60.64% to 64.11%**. Average price error rose slightly. The text was collected later, so the benefit in live forecasts remains uncertain.

## Recreate the environment in a fresh copy

For the interactive dashboard, use Python 3.12 on Windows. Run these commands in PowerShell from the extracted review folder. The ZIP includes the saved data needed for the dashboard and tests.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
.\.venv\Scripts\python.exe -m streamlit run dashboard/app.py
```

Open [localhost:8501](http://127.0.0.1:8501). Press Ctrl+C to stop the dashboard.

## Run the tests and repeat the study

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m sentiment_agent.study replay
```

Both commands work offline after setup. For fresh data, see the [pipeline guide](PIPELINE.md) and [Apify actor IDs](ASSESSMENT.md). Keep Apify and Exa keys in a private `.env` file and check free credits before collection.
