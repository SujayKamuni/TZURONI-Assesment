import pytest

from sentiment_agent.config import ROOT, Credentials, load_assets
from sentiment_agent.pipeline import main


def test_universe():
    stocks = load_assets()
    assert len(stocks) == 10
    assert {"00700", "00005", "005930"} <= set(stocks.code)
    assert "삼성전자" in stocks.loc[stocks.code == "005930", "keywords"].item()


@pytest.mark.parametrize(
    "column,value",
    [("code", "700"), ("exchange", "KRX"), ("name", " "), ("price_symbol", "0001.HK")],
)
def test_bad_config(tmp_path, column, value):
    data = load_assets()
    data.loc[0, column] = value
    path = tmp_path / "invalid.csv"
    data.to_csv(path, index=False)
    with pytest.raises(ValueError):
        load_assets(path)


def test_optional_credentials(tmp_path, monkeypatch, capsys):
    for key in ("APIFY_TOKEN", "EXA_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    env = tmp_path / ".env"
    assert Credentials.load(env) == Credentials()
    env.write_text("APIFY_TOKEN=test-local\nEXA_API_KEY=test-news\n")
    monkeypatch.setenv("APIFY_TOKEN", "test-override")
    creds = Credentials.load(env)
    assert creds == Credentials("test-override", "test-news")
    assert "test-" not in repr(creds)
    main()
    output = capsys.readouterr().out
    assert "test-" not in output
    assert "Offline only" in output


def test_dashboard():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(ROOT / "dashboard/app.py"), default_timeout=30).run()
    if not (ROOT / "reports/market_overview.csv").exists():
        assert not app.exception and "No local report" in app.info[0].value
        return
    for market, code in [("HKEX", "00700"), ("KRX", "005930")]:
        app.radio[0].set_value(market).run()
        assert not app.exception
        frame = app.dataframe[0].value
        assert len(frame) == 5 and code in set(frame.code)
        app.selectbox[0].select("Sentiment").run()
        assert app.dataframe[0].value.tone.dropna().is_monotonic_decreasing
        app.toggle[0].set_value(True).run()
        assert app.dataframe[0].value.tone.dropna().is_monotonic_increasing
        app.selectbox[1].set_value(code).run()
        assert not app.exception
        app.toggle[0].set_value(False).run()


def test_remaining_dependencies():
    from apify_client import ApifyClient
    from exa_py import Exa
    from plotly.graph_objects import Figure
    from sklearn.linear_model import Ridge
    from yfinance import Ticker

    assert all(callable(item) for item in (ApifyClient, Exa, Figure, Ridge, Ticker))
