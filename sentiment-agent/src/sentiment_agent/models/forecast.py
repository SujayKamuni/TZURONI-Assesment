"""Fit local next-close models and preserve the first forecast for each session."""

import json
from datetime import UTC, datetime

import exchange_calendars as xc
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ..config import CALENDARS, ROOT, load_assets
from ..features.engineering import INDEX, PRICE_INPUTS, TEXT_INPUTS
from ..ingest.prices import schedule
from ..prepare.dataset import KEY

MIN_ROWS = 60
ALPHA = 1.0


class InvalidReturn(ValueError):
    pass


def fit_ridge(train, current, columns):
    """Return the prediction and the fitted parameters needed to reproduce it."""
    pipeline = make_pipeline(StandardScaler(), Ridge(alpha=ALPHA))
    pipeline.fit(train[columns], train.target_return)
    estimate = float(pipeline.predict(current[columns])[0])
    if not np.isfinite(estimate) or estimate <= -1:
        raise InvalidReturn("Invalid predicted return")
    scaler, ridge = pipeline.steps[0][1], pipeline.steps[1][1]
    return estimate, {
        "inputs": columns,
        "alpha": ALPHA,
        "mean": scaler.mean_.tolist(),
        "scale": scaler.scale_.tolist(),
        "coefficients": ridge.coef_.tolist(),
        "intercept": float(ridge.intercept_),
        "current_inputs": current[columns].iloc[0].astype(float).tolist(),
        "first_session": str(train.session.min().date()),
        "last_session": str(train.session.max().date()),
        "last_label_utc": train.target_available_utc.max().isoformat(),
        "n": len(train),
    }


def forecast_stock(stock, session):
    """Fit one stock as of its bar availability time, also usable for historical folds."""
    if len(stock[KEY].drop_duplicates()) != 1 or stock.session.duplicated().any():
        raise ValueError("Expected one stock with unique sessions")
    stock = stock.sort_values("session")
    current = stock.loc[stock.session == session]
    if len(current) != 1:
        raise ValueError("Missing reference session")
    row = current.iloc[0]
    cutoff = row.available_utc
    known = stock.loc[
        stock.session.between(
            session - pd.DateOffset(years=2), session, inclusive="left"
        )
        & stock.available_utc.le(cutoff)
        & stock.target_session.gt(stock.session)
        & stock.target_session.le(session)
        & stock.target_available_utc.le(cutoff)
        & stock.target_return.notna()
    ]
    price = known.loc[known.price_ready].dropna(subset=PRICE_INPUTS)
    paired = price.loc[price.enhanced_ready].dropna(subset=TEXT_INPUTS)
    result = {
        "exchange": row.exchange,
        "code": row.code,
        "currency": row.currency,
        "session": str(session.date()),
        "close_utc": row.close_utc.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "reference_close": float(row.close),
        "reference_action": bool(row.action_flag),
        "no_change_close": float(row.close),
        "price_rows": len(price),
        "paired_rows": len(paired),
    }
    models = {}
    for label, train, cols, ready in [
        ("price", price, PRICE_INPUTS, row.price_ready),
        ("matched_price", paired, PRICE_INPUTS, row.enhanced_ready and row.price_ready),
        (
            "enhanced",
            paired,
            PRICE_INPUTS + TEXT_INPUTS,
            row.enhanced_ready and row.price_ready,
        ),
    ]:
        required = PRICE_INPUTS if label == "price" else PRICE_INPUTS + TEXT_INPUTS
        result[label + "_return"] = result[label + "_close"] = result[
            label + "_direction"
        ] = None
        if not ready or current[required].isna().any().any():
            result[label + "_status"] = "missing current features"
        elif len(train) < MIN_ROWS:
            result[label + "_status"] = "insufficient history"
        else:
            try:
                value, models[label] = fit_ridge(train, current, cols)
            except InvalidReturn:
                result[label + "_status"] = "invalid return"
                continue
            result[label + "_return"] = value
            result[label + "_close"] = float(row.close) * (1 + value)
            result[label + "_direction"] = (
                "up" if value > 0 else "down" if value < 0 else "flat"
            )
            result[label + "_status"] = "unvalidated"
    return result, models


def next_target(exchange, available, now):
    days, target = schedule(exchange, available)
    close = xc.get_calendar(CALENDARS[exchange]).session_close(target)
    if available > now or now >= close:
        raise ValueError(
            f"{exchange} reference unavailable or target already closed. Refresh data."
        )
    return days.index[-1], target, close


def archive(path, records):
    """Never replace an issued forecast on rerun."""
    payload = json.dumps(records, ensure_ascii=False, allow_nan=False, indent=2)
    try:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(payload)
    except FileExistsError:
        return json.loads(path.read_text(encoding="utf-8"))
    return records


def run(root=ROOT):
    folder = root / "data/processed/features"
    x = pd.read_parquet(folder / "sessions.parquet")
    y = pd.read_parquet(folder / "targets.parquet")
    panel = x.merge(y, how="outer", on=INDEX, validate="one_to_one", indicator=True)
    assets = load_assets(root / "config/assets.csv").set_index(KEY)
    if not panel._merge.eq("both").all() or set(panel.groupby(KEY).groups) != set(
        assets.index
    ):
        raise ValueError("Mismatched feature, target or asset keys")
    dest = root / "reports/forecasts"
    dest.mkdir(parents=True, exist_ok=True)
    batches = []
    for exchange, market in panel.groupby("exchange"):
        latest = market.loc[market.session == market.session.max()]
        if latest.available_utc.nunique() != 1 or len(latest) != len(
            assets.loc[exchange]
        ):
            raise ValueError("Inconsistent market snapshot")
        reference = latest.available_utc.iloc[0]
        session, target, deadline = next_target(exchange, reference, reference)
        archive_file = dest / f"{exchange}_{target.date()}.json"
        if archive_file.exists():
            records = json.loads(archive_file.read_text(encoding="utf-8"))
            if any(r["forecast"]["session"] != str(session.date()) for r in records):
                raise ValueError("Unexpected archived reference date")
            batches.append((archive_file, deadline, records))
            continue
        next_target(exchange, reference, datetime.now(UTC))
        if session != market.session.max():
            raise ValueError("Unexpected reference session")
        records = []
        for key, stock in market.groupby(KEY):
            result, models = forecast_stock(stock, session)
            result.update(
                name=assets.loc[key, "name"],
                target_session=str(target.date()),
                target_close_utc=deadline.isoformat(),
            )
            records.append({"forecast": result, "models": models})
        batches.append((dest / f"{exchange}_{target.date()}.json", deadline, records))
    issued = datetime.now(UTC)
    if any(issued >= deadline and not path.exists() for path, deadline, _ in batches):
        raise ValueError("Target closed during training")
    rows = []
    for path, _, records in batches:
        for record in records:
            record["forecast"].setdefault("issued_utc", issued.isoformat())
        rows.extend(record["forecast"] for record in archive(path, records))
    table = pd.DataFrame(rows)
    table.to_csv(
        root / "reports/forecasts_latest.csv", index=False, encoding="utf-8-sig"
    )
    print(
        table[
            [
                "exchange",
                "code",
                "target_session",
                "price_rows",
                "paired_rows",
                "price_status",
                "enhanced_status",
            ]
        ].to_string(index=False)
    )
    return table


if __name__ == "__main__":
    run()
