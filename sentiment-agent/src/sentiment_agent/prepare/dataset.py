"""Offline preparation of text events and price bars on two distinct timelines."""

import html
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import pandas as pd

from ..config import ROOT, load_assets
from ..ingest.prices import FIELDS, MARKETS, schedule, valid
from ..ingest.social import SOURCES

KEY = ["exchange", "code"]
METRICS = ["likes", "views", "reposts", "author_followers"]
PRICE_FIELDS = [
    *KEY,
    "session",
    "price_symbol",
    "currency",
    "open_utc",
    "close_utc",
    "available_utc",
    *FIELDS,
    "source",
    "close_disagreement",
    "dividends",
    "stock_splits",
    "action_flag",
]
TAGS = re.compile(
    r"</?(?:p|span|b|strong|em|div|a|img|br|i|ul|li|h[1-6])\b[^>]*>", re.IGNORECASE
)


def clean(value):
    if pd.isna(value):
        return ""
    text = unicodedata.normalize("NFKC", html.unescape(str(value)))
    text = TAGS.sub(" ", text)
    text = re.sub(r"[\u200b\ufeff\u202a-\u202e\u2066-\u2069]", "", text)
    text = re.sub(r"\[([^\]]+)\]\(https?://[^)]*\)", r"\1", text)
    text = re.sub(r"https?://[^\s<>]+", " ", text)
    text = re.sub(r"(?m)^\s*#{1,6}\s+", "", text)
    return " ".join(text.split())


def news_text(title, excerpt):
    headline, body = clean(title), clean(excerpt)
    if not headline or body.casefold().startswith(headline.casefold().rstrip(" .…")):
        return body or headline
    return (headline + " — " + body) if body else headline


def canonical(url):
    if pd.isna(url):
        return ""
    try:
        parts = urlsplit(str(url).strip())
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    params = sorted(
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"}
    )
    return urlunsplit(
        (parts.scheme, parts.netloc.lower(), parts.path, urlencode(params), "")
    )


def utc(series):
    # Never infer a timezone for an undated or local wall-clock timestamp.
    if not isinstance(series.dtype, pd.DatetimeTZDtype):
        raise TypeError("Expected timezone-aware timestamps from ingestion")
    return series.dt.tz_convert("UTC").astype("datetime64[ns, UTC]")


def prepare_prices(raw, assets):
    prices = (
        raw[PRICE_FIELDS].copy().sort_values([*KEY, "session"]).reset_index(drop=True)
    )
    if prices.duplicated([*KEY, "session"]).any() or not valid(prices).all():
        raise ValueError("Invalid OHLCV or duplicate price session")
    if (
        prices.session.isna().any()
        or prices.session.dt.tz
        or not prices.session.eq(prices.session.dt.normalize()).all()
    ):
        raise ValueError("Expected local session dates without time components")
    for col in ["open_utc", "close_utc", "available_utc"]:
        prices[col] = utc(prices[col])
    if not (
        (prices.open_utc < prices.close_utc)
        & (prices.close_utc <= prices.available_utc)
    ).all():
        raise ValueError("Invalid price availability times")
    symbols = assets.set_index(KEY).price_symbol.to_dict()
    if (
        set(prices.groupby(KEY).groups) != set(symbols)
        or prices[KEY].isna().any().any()
    ):
        raise ValueError("Asset universe mismatch")
    for (market, code), group in prices.groupby(KEY):
        if (
            not group.currency.eq(MARKETS[market][1]).all()
            or not group.price_symbol.eq(symbols[market, code]).all()
        ):
            raise ValueError("Unexpected symbol or currency")
    for market, group in prices.groupby("exchange"):
        final_date = group.session.max()
        days, _ = schedule(market, group.available_utc.max().to_pydatetime())
        expected = days.loc[group.session.min() : final_date]
        for code, stock in group.groupby("code"):
            if not pd.DatetimeIndex(stock.session).equals(expected.index):
                raise ValueError(f"Missing or unexpected session for {code}")
            if (
                not stock.close_utc.reset_index(drop=True)
                .eq(expected.close.reset_index(drop=True))
                .all()
            ):
                raise ValueError(f"Incorrect session close for {code}")
    return prices.rename(columns={"source": "price_source"})


def prepare_text(raw, kind, assets):
    social = kind == "social"
    events = raw.copy().reset_index(drop=True)
    events["input_row"] = events.index
    events["published_utc"] = utc(events.published_utc)
    events["observed_utc"] = utc(events["collected_utc" if social else "retrieved_utc"])
    if social:
        events["clean_text"] = events.text.map(clean)
        events["item_id"] = events.post_id.fillna("").str.strip()
        events["match"] = events.matched_by
        for column in METRICS:
            counts = pd.to_numeric(events[column], errors="coerce")
            events[column] = counts.where(counts.ge(0) & counts.mod(1).eq(0)).astype(
                "Int64"
            )
    else:
        events["clean_text"] = [
            news_text(t, b) for t, b in zip(events.title, events.excerpt, strict=True)
        ]
        events["item_id"] = events.url.map(canonical)
        events["source"] = "exa"
        events["match"] = events.matched_term
    events["kind"] = kind
    events["reason"] = ""
    universe = set(assets[KEY].itertuples(index=False, name=None))
    for row in events.itertuples():
        reason = ""
        if (row.exchange, row.code) not in universe or (
            social and row.source not in SOURCES[row.exchange]
        ):
            reason = "unknown_asset_or_source"
        elif (
            pd.isna(row.published_utc)
            or pd.isna(row.observed_utc)
            or row.published_utc > row.observed_utc
        ):
            reason = "invalid_time"
        elif not row.clean_text or not row.item_id:
            reason = "missing_content_or_id"
        elif not social and (pd.isna(row.match) or not str(row.match).strip()):
            reason = "unmatched_news"
        if reason:
            events.at[row.Index, "reason"] = reason
    events = events.sort_values(
        ["observed_utc", "published_utc", "input_row"], kind="stable"
    )
    ids = set()
    texts = set()
    for row in events.itertuples():
        if row.reason:
            continue
        identity = (row.exchange, row.code, row.source, row.item_id)
        content = row.clean_text if social else (clean(row.excerpt) or row.clean_text)
        signature = (row.exchange, row.code, row.source, content.casefold())
        if identity in ids:
            events.at[row.Index, "reason"] = "duplicate_id"
        elif signature in texts and (not social or len(content) >= 20):
            events.at[row.Index, "reason"] = "repeat_text"
        else:
            texts.add(signature)
        ids.add(identity)
    events["eligible"] = events["match"].notna() & ~events["match"].isin(
        ["", "board_only"]
    )
    fields = [
        *KEY,
        "kind",
        "source",
        "item_id",
        "url",
        "published_utc",
        "observed_utc",
        "clean_text",
        "match",
        "eligible",
        "input_row",
    ]
    fields += METRICS if social else ["title", "publisher"]
    if social:
        fields += [c for c in ("channel_subscribers","forwarded","view_display","subscriber_display") if c in events]
    return events.loc[events.reason == "", fields].reset_index(drop=True), events.loc[
        events.reason != "", ["kind", *KEY, "source", "input_row", "reason"]
    ]


def assign(times, days):
    """First scheduled close at or after each event. Early closes use their actual schedule."""
    slots = pd.DatetimeIndex(days.close).searchsorted(
        pd.DatetimeIndex(times), side="left"
    )
    if (slots >= len(days)).any():
        raise ValueError("Calendar does not extend to the next trading session")
    return days.index.take(slots)


def align(events, prices):
    out = events.copy()
    for label in ["publication_session", "observed_session"]:
        out[label] = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns]")
    for market, group in out.groupby("exchange"):
        bars = prices[prices.exchange == market]
        start = group.published_utc.min()
        end = group.observed_utc.max()
        future, _ = schedule(market, (end + pd.Timedelta(days=20)).to_pydatetime())
        history = (
            bars.drop_duplicates("session")
            .set_index("session")[["close_utc"]]
            .rename(columns={"close_utc": "close"})
        )
        days = pd.concat(
            [history, future.loc[future.index > history.index.max(), ["close"]]]
        )
        if start < days.close.iloc[0] - pd.Timedelta(days=1):
            raise ValueError("Event predates the available schedule")
        for event_time, label in [
            ("published_utc", "publication_session"),
            ("observed_utc", "observed_session"),
        ]:
            out.loc[group.index, label] = assign(group[event_time], days)
    return out


def rolling_inputs(current, kind, prices, store):
    """Persist first sightings across rolling ingestion windows without changing raw files."""
    social = kind == "social"
    time = "collected_utc" if social else "retrieved_utc"
    keys = [*KEY, "source", "post_id"] if social else [*KEY, "url"]
    path = store / f"{kind}.parquet"
    current = current.copy()
    for col in ["published_utc", time]:
        if current.empty:
            current[col] = pd.to_datetime(current[col], utc=True)
        current[col] = utc(current[col])
    if path.exists():
        current = pd.concat([pd.read_parquet(path), current], ignore_index=True)
    current = current.sort_values(time, kind="stable")
    # Accept only valid chronology into the long-lived first-seen table.
    valid = current.published_utc.le(current[time])
    store.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(".tmp")
    current = current.loc[valid].drop_duplicates(keys, keep="first")
    current.to_parquet(pending, index=False)
    pending.replace(path)
    earliest = prices.groupby("exchange").open_utc.min()
    return current.loc[
        current.published_utc.ge(current.exchange.map(earliest))
    ].reset_index(drop=True)


def build(root=ROOT, *, history=False):
    folder = root / "data/processed"
    assets = load_assets(root / "config/assets.csv")
    prices = prepare_prices(pd.read_parquet(folder / "prices.parquet"), assets)
    out = folder / "prepared"
    reports = root / "reports"
    out.mkdir(exist_ok=True, parents=True)
    reports.mkdir(exist_ok=True, parents=True)
    events = []
    exclusions = []
    per_source = []
    for kind, filename in [("social", "social_posts"), ("news", "news")]:
        raw = pd.read_parquet(folder / f"{filename}.parquet")
        if history:
            raw = rolling_inputs(raw, kind, prices, root / "data/history/observations")
        kept, rejected = prepare_text(raw, kind, assets)
        kept = align(kept, prices)
        events.append(kept)
        exclusions.append(rejected)
        print(
            kind,
            len(raw),
            "input,",
            len(kept),
            "retained,",
            int(kept.eligible.sum()),
            "explicit matches",
        )
        for a in assets.itertuples():
            for src in SOURCES[a.exchange] if kind == "social" else ["exa"]:
                group = kept[(kept.source == src) & (kept.code == a.code)]
                per_source.append(
                    {
                        "exchange": a.exchange,
                        "code": a.code,
                        "company": a.name,
                        "source": src,
                        "retained": len(group),
                        "eligible": int(group.eligible.sum()),
                        "needs_review": int((~group.eligible).sum()),
                        "removed": len(
                            rejected[
                                (rejected.source == src) & (rejected.code == a.code)
                            ]
                        ),
                    }
                )
    combined = pd.concat(
        [
            e[
                [
                    *KEY,
                    "kind",
                    "source",
                    "item_id",
                    "eligible",
                    "clean_text",
                    "published_utc",
                    "observed_utc",
                    "publication_session",
                    "observed_session",
                ]
            ]
            for e in events
        ],
        ignore_index=True,
    )
    eligible = combined[combined.eligible].copy()
    historical = eligible.drop(columns=["observed_utc", "observed_session", "eligible"])
    # Historical reconstruction is never joined to the point-in-time feature table.
    keys = [*KEY, "publication_session"]
    retrospective = (
        historical.groupby([*keys, "kind"])
        .size()
        .unstack("kind")
        .reindex(columns=["social", "news"])
        .astype("Int64")
        .reset_index()
    )
    retrospective = retrospective.merge(
        prices[[*KEY, "session", "close_utc", "close", "currency"]].rename(
            columns={"session": "publication_session"}
        ),
        on=keys,
        how="left",
        validate="one_to_one",
    )
    retrospective["has_price"] = retrospective.close.notna()
    retrospective.to_csv(reports / "retrospective_coverage.csv", index=False)
    actual = eligible.drop(columns=["publication_session", "eligible"])
    actual = actual.merge(
        prices[[*KEY, "session", "close_utc"]].rename(
            columns={"session": "observed_session"}
        ),
        on=[*KEY, "observed_session"],
        how="left",
        validate="many_to_one",
    )
    pending = actual.close_utc.isna()
    if (actual.observed_utc > actual.close_utc).any():
        raise ValueError("Future information in observed features")
    for kind in ["social", "news"]:
        counts = (
            actual.loc[~pending & actual.kind.eq(kind)]
            .groupby([*KEY, "observed_session"])
            .size()
        )
        counts.index.names = [*KEY, "session"]
        prices = prices.join(
            counts.astype("Int64").rename(f"{kind}_count"), on=[*KEY, "session"]
        )
    frames = {
        "social": events[0],
        "news": events[1],
        "publication_events": historical,
        "observed_events": actual[~pending],
        "pending_events": actual[pending].drop(columns="close_utc"),
        "sessions": prices,
    }
    for label, frame in frames.items():
        frame.to_parquet(out / f"{label}.parquet", index=False)
    pd.concat(exclusions).to_csv(reports / "preprocessing_exclusions.csv", index=False)
    pd.DataFrame(per_source).to_csv(
        reports / "preprocessing_coverage.csv", index=False, encoding="utf-8-sig"
    )
    print(
        len(prices),
        "price sessions,",
        len(actual) - int(pending.sum()),
        "observed matches,",
        int(pending.sum()),
        "pending",
    )
    return frames


if __name__ == "__main__":
    build()
