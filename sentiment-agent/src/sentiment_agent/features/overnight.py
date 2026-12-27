"""Point-in-time overseas inputs. All joins use scheduled UTC availability."""

import exchange_calendars as xc
import pandas as pd

from ..config import CALENDARS, ROOT, load_assets
from ..ingest.overnight import ADRS, MOTOR_PEERS, US, US_DELAY, completed_session
from ..ingest.prices import schedule, valid

LAG = pd.Timedelta(minutes=30)


def us_panel(folder, received=None, symbols=US):
    # Reindex before joining to avoid silently using a stale quote on a missing day.
    cal = xc.get_calendar("XNYS")
    last = pd.Timestamp(completed_session(received)) if received is not None else None
    tables = []
    for symbol in symbols:
        d = pd.read_parquet(folder / f"{symbol}.parquet")
        d.index = d.index.tz_convert(cal.tz).tz_localize(None).normalize()
        if last is not None:
            d = d.loc[d.index <= last]
        if d.index.has_duplicates:
            raise ValueError(f"Duplicate US sessions for {symbol}")
        d = d.loc[d.Close.gt(0) & d.Open.gt(0) & d.Volume.gt(0), ["Close", "Open"]]
        tables.append(d.rename(columns={"Close": symbol, "Open": symbol + "_open"}))
    start = min(t.index.min() for t in tables)
    finish = max(t.index.max() for t in tables) + pd.Timedelta(days=15)
    out = cal.schedule.loc[start:finish, ["close"]].rename(
        columns={"close": "us_close"}
    )
    out = out.join(pd.concat(tables, axis=1))
    out["us_available"] = out.us_close + US_DELAY
    return out.reset_index(names="us_session")


def motor_features(data, basic):
    """Equal-weight US-traded Japanese automakers. No forward-filled peer quotes."""
    cols = ["local_move", "basket", "EWY_move", "EWY_intraday"]
    if not set(cols).issubset(basic):
        raise ValueError("Peer model requires Korean inputs")
    for k in MOTOR_PEERS:
        data[k + "_move"] = data[k].pct_change(fill_method=None)
        data[k + "_intraday"] = data[k] / data[k + "_open"] - 1
    for suffix in ("_move", "_intraday"):
        name = "auto" + suffix
        data[name] = (
            data[[k + suffix for k in MOTOR_PEERS]]
            .mean(axis=1, skipna=False)
            .clip(-0.20, 0.20)
        )
        cols.append(name)
    return cols


def history(root=ROOT):
    # This block ends before the first day in the original two-year dataset.
    frames = []
    for a in load_assets(root / "config/assets.csv").itertuples():
        bars = pd.read_parquet(
            root / "data/raw/overnight/history" / f"{a.price_symbol}.parquet"
        )
        cal = xc.get_calendar(CALENDARS[a.exchange])
        bars.index = bars.index.tz_convert(cal.tz).tz_localize(None).normalize()
        bars = bars.rename(columns=str.lower)
        bars = bars.loc[valid(bars)]
        days = cal.schedule.loc["2022-01-01":"2024-12-24", ["open", "close"]]
        x = days.rename(columns={"open": "open_utc", "close": "close_utc"}).join(
            bars[["close", "stock splits"]].rename(
                columns={"stock splits": "stock_splits"}
            )
        )
        x = x.assign(
            code=a.code,
            exchange=a.exchange,
            available_utc=x.close_utc + pd.Timedelta(minutes=15),
        )
        frames.append(x.reset_index(names="session"))
    return pd.concat(frames, ignore_index=True)


def domestic(raw, live):
    x = raw.sort_values(["exchange", "code", "session"]).reset_index(drop=True).copy()
    groups = x.groupby(["exchange", "code"])
    x["target_session"] = groups.session.shift(-1)
    x["target_open"] = groups.open_utc.shift(-1)
    x["label_time"] = groups.available_utc.shift(-1)
    x["actual_close"] = groups.close.shift(-1).where(
        groups.stock_splits.shift(-1).eq(0)
    )
    x["actual_return"] = x.actual_close / x.close - 1
    if live:
        for exchange, g in x.groupby("exchange"):
            _, target = schedule(exchange, g.available_utc.max())
            cal = xc.get_calendar(CALENDARS[exchange])
            last = g.index[g.session == g.session.max()]
            x.loc[last, "target_session"] = target
            x.loc[last, "target_open"] = cal.session_open(target)
    x["local_move"] = groups.close.pct_change(fill_method=None).where(
        x.stock_splits.eq(0)
    )
    x = x.dropna(subset=["target_open"]).copy()
    x["cutoff"] = x.target_open - LAG
    x["basket"] = x.groupby(["exchange", "session"]).local_move.transform("median")
    if (x.available_utc >= x.cutoff).any():
        raise ValueError("Domestic bars unavailable by forecast cutoff")
    return x


def features(stock, us):
    """Use the latest scheduled US bar, with its publication delay, before the local open."""
    stock = stock.sort_values("session").reset_index(drop=True)
    joined = pd.merge_asof(
        stock, us, left_on="cutoff", right_on="us_available", direction="backward"
    )
    if (joined.us_available > joined.cutoff).any():
        raise ValueError("Future US close")
    # A US holiday may leave the last quote unchanged. It carries no new return.
    active = joined.us_close.gt(joined.close_utc)
    hk = stock.exchange.iloc[0] == "HKEX"
    symbols = ["EWH", "KWEB"] if hk else ["EWY", "SOXX"]
    columns = ["local_move", "basket"]
    for symbol in symbols:
        joined[symbol + "_move"] = joined[symbol].pct_change(fill_method=None)
        joined[symbol + "_intraday"] = joined[symbol] / joined[symbol + "_open"] - 1
        columns.extend([symbol + "_move", symbol + "_intraday"])
    extra = []
    if hk:
        adr = ADRS[stock.code.iloc[0]]
        ratio = joined[adr] / joined.close
        joined["adr_spread"] = (
            ratio / ratio.shift().rolling(20, min_periods=10).median() - 1
        )
        joined["adr_move"] = joined[adr].pct_change(fill_method=None)
        extra = ["adr_spread", "adr_move"]
    joined[columns + extra] = joined[columns + extra].clip(-0.2, 0.2)
    joined["active"] = active & joined[columns].notna().all(axis=1)
    return joined, columns, extra
