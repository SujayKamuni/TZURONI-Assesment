"""Optional, keyless Mastodon coverage check. Never feeds the assessment model."""

import argparse
import json
import re
from datetime import UTC, datetime, timedelta
from time import sleep
from urllib.parse import urlsplit

import pandas as pd
import requests
from bs4 import BeautifulSoup

from ..config import ROOT, WINDOW_DAYS, load_assets

# Match an independent context term for tags with common non-company meanings.
TAGS = {
    "00005": ("hsbc",),
    "00700": ("tencent",),
    "01810": ("xiaomi",),
    "03690": ("meituan", "美团", "美団"),
    "09988": ("alibaba", "alibabagroup"),
    "005930": ("samsungelectronics", "삼성전자"),
    "000660": ("skhynix", "하이닉스"),
    "000270": ("kia", "kiamotors"),
    "005380": ("hyundaimotor", "hyundai"),
    "035420": ("naver", "네이버"),
}
CONTEXT = {
    "03690": r"meituan|美团|美團|美団",
    "000270": r"\bEV[1-9]\b|electric|차량|auto|motor|ele[kc]tr|vehicle|automotive|car\b|sportage|sorento|cerato|niro|seltos|picanto|hyundai|kiaev|기아차|電動車",
    "005380": r"ioniq|electric|auto|ele[kc]tr|vehicle|motor|car\b|santa fe|kona|tucson|venue|elantra|palisade|sonata|스타리아",
    "09988": r"nyse|stock|group|shares|cloud|baba\b|taobao|qwen|china|ecommerce|e-commerce|aliexpress|阿里巴巴",
    "035420": r"네이버|korea|webtoon|naver\.com|naver (?:corp|cloud|pay|map)|navermap|naverpay|naverwebtoon",
}


def metric(n):
    return n if type(n) is int and n >= 0 else None


def extract(row, code, tag, now):
    if (
        row.get("visibility") != "public"
        or row.get("reblog") is not None
        or row.get("sensitive")
    ):
        return None
    if tag.casefold() not in {
        str(t.get("name", "")).casefold() for t in row.get("tags", [])
    }:
        return None
    try:
        published = datetime.fromisoformat(row["created_at"])
        url = urlsplit(row["url"])
    except (ValueError, KeyError, TypeError):
        return None
    if (
        not published.tzinfo
        or not now - timedelta(days=WINDOW_DAYS) < published <= now
        or url.scheme != "https"
        or not url.hostname
    ):
        return None
    text = BeautifulSoup(row.get("content", ""), "html.parser").get_text(
        " ", strip=True
    )
    if code in CONTEXT and not re.search(CONTEXT[code], text, re.IGNORECASE):
        return None
    author = row.get("account") or {}
    return {
        "code": code,
        "tag": tag,
        "url": row["url"],
        "published_utc": published.astimezone(UTC).isoformat(),
        "observed_utc": now.isoformat(),
        "reposts": metric(row.get("reblogs_count")),
        "likes": metric(row.get("favourites_count")),
        "author_followers": metric(author.get("followers_count")),
        "automated": author.get("bot"),
    }


def fetch(root=ROOT):
    stamp = datetime.now(UTC).date().isoformat()
    folder = root / "data/raw/public_supplement" / stamp
    folder.mkdir(exist_ok=True, parents=True)
    for code, tags in TAGS.items():
        for idx, tag in enumerate(tags):
            file = folder / f"{code}-{idx}.json"
            if file.exists():
                continue
            response = requests.get(
                f"https://mastodon.social/api/v1/timelines/tag/{tag}",
                params={"limit": 40},
                timeout=15,
            )
            response.raise_for_status()
            now = datetime.now(UTC)
            rows = [
                item for r in response.json() if (item := extract(r, code, tag, now))
            ]
            file.write_text(
                json.dumps(
                    {"at": now.isoformat(), "items": rows, "tag": tag},
                    ensure_ascii=False,
                ),
                encoding="utf8",
            )
            print(code, idx, len(rows), flush=True)
            sleep(1.2)


def report(root=ROOT):
    base = root / "data/raw/public_supplement"
    dirs = sorted(base.glob("????-??-??"))
    if not dirs:
        return
    batch = [
        json.loads(p.read_text(encoding="utf8"))
        for p in sorted(dirs[-1].glob("*.json"))
    ]
    if not batch:
        return
    end = max(datetime.fromisoformat(r["at"]) for r in batch)
    seen = set()
    rows = []
    for page in sorted(batch, key=lambda v: v["at"]):
        for row in page["items"]:
            key = (row["code"], row["url"])
            if (
                key in seen
                or not end - timedelta(days=WINDOW_DAYS)
                < datetime.fromisoformat(row["published_utc"])
                <= datetime.fromisoformat(row["observed_utc"])
                <= end
            ):
                continue
            seen.add(key)
            rows.append(row)
    records = []
    for a in load_assets(root / "config/assets.csv").itertuples():
        group = [item for item in rows if item["code"] == a.code]
        records.append(
            {
                "exchange": a.exchange,
                "code": a.code,
                "source": "Mastodon",
                "window_end_utc": end.isoformat(),
                "queries": sum(page["tag"] in TAGS[a.code] for page in batch),
                "posts": len(group),
                "automated": sum(item["automated"] is True for item in group),
                "both_counts": sum(
                    item["reposts"] is not None and item["author_followers"] is not None
                    for item in group
                ),
                "with_reposts": sum((item["reposts"] or 0) > 0 for item in group),
                **{
                    field: sum(item[field] is not None for item in group)
                    for field in ["likes", "reposts", "author_followers"]
                },
            }
        )
    frame = pd.DataFrame(records)
    frame.to_csv(root / "reports/public_supplement.csv", index=False)
    private = root / "data/processed"
    private.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(private / "public_supplement.parquet", index=False)
    print(len(rows), "supplementary matches on", int(frame.posts.gt(0).sum()), "stocks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    if parser.parse_args().fetch:
        fetch()
    report()
