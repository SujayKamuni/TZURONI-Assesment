"""Publication-time research only. Never mix these rows into the observed feature store."""

import json
import re
from datetime import datetime
from urllib.parse import urlsplit

import pandas as pd

from ..config import ROOT, load_assets
from ..ingest.archive_news import cost, plan
from ..ingest.archive_social import END, START
from ..ingest.export import match
from .download import MODELS
from .sentiment import score_cached


def fresh_archive(root):
    assets = {r.code: r for r in load_assets(root / "config/assets.csv").itertuples()}
    for folder, options in plan(root):
        path = folder / "response.json"
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf8"))
        cost(data)
        code = folder.name.split("-")[-1]
        asset = assets[code]
        start = datetime.fromisoformat(options["startPublishedDate"])
        end = datetime.fromisoformat(options["endPublishedDate"])
        for item in data["articles"]:
            try:
                when = datetime.fromisoformat(item["publishedDate"])
                url = urlsplit(item["url"])
            except (KeyError, ValueError, TypeError):
                continue
            if (
                not when.tzinfo
                or not start <= when <= end
                or not url.hostname
                or url.scheme not in ("http", "https")
            ):
                continue
            # Titles avoid accidental inclusion of dynamically updated price widgets.
            title = re.sub(r"\s+", " ", item.get("title") or "").strip()
            term = match(asset, title)
            if not term:
                continue
            yield (
                code,
                "news",
                "exa",
                url.hostname + url.path,
                when,
                data["retrieved"],
                title,
                term,
            )
    for path in sorted((root / "data/raw/reconstruction/telegram").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf8"))
        for item in data["rows"]:
            when = datetime.fromisoformat(item["published"])
            text = re.sub(r"https?://\S+", " ", item["text"].split("🌸 科技圈")[0])
            text = re.sub(r"腾讯新闻\s*[|｜].*", "", text)
            text = re.sub(r"\s+", " ", text).strip()
            for code, asset in assets.items():
                term = match(asset, text)
                if not term or term.isdigit() or len(text) < 10:
                    continue
                yield (
                    code,
                    "social",
                    "telegram",
                    item["id"],
                    when,
                    data["observed"],
                    text,
                    term,
                )


def run(root=ROOT):
    reports = root / "reports"
    data = root / "data/processed"
    rows = pd.DataFrame(
        fresh_archive(root),
        columns=[
            "code",
            "kind",
            "source",
            "item_id",
            "published_utc",
            "observed_utc",
            "clean_text",
            "match",
        ],
    )
    for key in ["published_utc", "observed_utc"]:
        rows[key] = pd.to_datetime(rows[key], utc=True, format="mixed")
    recent = pd.read_parquet(data / "sentiment/items.parquet")
    # Issued feed and new archive use the same title-only reconstruction for news.
    recent = recent.loc[recent.eligible].copy()
    news = recent.kind.eq("news")
    recent.loc[news, "clean_text"] = recent.loc[news, "title"]
    recent.loc[news, "item_id"] = recent.loc[news, "url"].map(
        lambda v: urlsplit(v).hostname + urlsplit(v).path
    )
    assets = {a.code: a for a in load_assets(root / "config/assets.csv").itertuples()}
    recent.loc[news, "match"] = [
        match(assets[r.code], r.clean_text) for r in recent[news].itertuples()
    ]
    rows = pd.concat([recent[rows.columns], rows], ignore_index=True)
    for key in ["published_utc", "observed_utc"]:
        rows[key] = pd.to_datetime(rows[key], utc=True, format="mixed")
    rows = rows.loc[
        rows.published_utc.between(START, END, inclusive="left")
        & rows.published_utc.le(rows.observed_utc)
        & rows.match.notna()
    ].copy()
    rows["fingerprint"] = rows.clean_text.str.replace(
        r"\W+", "", regex=True
    ).str.casefold()
    rows = rows.loc[rows.fingerprint.str.len().gt(2)].sort_values(
        ["published_utc", "observed_utc"], kind="stable"
    )
    rows = (
        rows.drop_duplicates(["code", "source", "item_id"])
        .drop_duplicates(["code", "kind", "fingerprint"])
        .reset_index(drop=True)
    )
    path = data / "reconstruction"
    path.mkdir(parents=True, exist_ok=True)
    scores = score_cached(rows, path / "events.parquet")
    rows = pd.concat([rows, scores], axis=1).assign(model_revision=MODELS["xlm"][1])
    rows["exchange"] = rows.code.map({k: a.exchange for k, a in assets.items()})
    rows["assumed_utc"] = rows.published_utc + pd.to_timedelta(
        rows.kind.map({"social": 1, "news": 36}), unit="h"
    )
    rows["basis"] = "reconstructed publication time"
    rows.to_parquet(path / "events.parquet", index=False)
    # Only derived dates, scores and counts are needed to reproduce the experiment.
    columns = [
        "exchange",
        "code",
        "kind",
        "source",
        "published_utc",
        "observed_utc",
        "assumed_utc",
        "score",
        "basis",
    ]
    rows[columns].to_csv(reports / "reconstructed_scores.csv", index=False)
    coverage = (
        rows.groupby(["exchange", "code", "kind", "source"])
        .agg(
            records=("item_id", "size"),
            first=("published_utc", "min"),
            last=("published_utc", "max"),
            truncated=("truncated", "sum"),
            mean_tone=("score", "mean"),
        )
        .reset_index()
    )
    coverage.to_csv(reports / "reconstruction_coverage.csv", index=False)
    print("Historical replay only", rows.groupby("kind").size().to_dict(), flush=True)


if __name__ == "__main__":
    run()
