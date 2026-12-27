"""Bounded review of publicly displayed Moomoo metrics, with separate observation time."""

import argparse
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
from apify_client import ApifyClient

from ..config import ROOT, Credentials
from .collect import WEB, collect, included_proxy, web_input
from .social import StopPilot


def public_urls(posts):
    urls = []
    for r in (
        posts.loc[posts.source == "moomoo"].drop_duplicates("post_id").itertuples()
    ):
        link = urlsplit(r.url)
        if (
            link.scheme == "https"
            and link.netloc == "www.moomoo.com"
            and link.path.startswith(("/community/feed/", "/hant/community/feed/"))
            and r.post_id.isdigit()
            and link.path.endswith(r.post_id)
        ):
            urls.append({"url": r.url, "userData": {"postId": r.post_id}})
    return urls


def fetch(mode):
    key = Credentials.load().apify_token
    if not key:
        raise StopPilot("Missing local Apify token")
    client = ApifyClient(token=key, max_retries=0)
    urls = public_urls(pd.read_parquet(ROOT / "data/processed/social_posts.parquet"))
    urls = urls[:4] if mode != "remaining" else urls[4:44]
    if not urls:
        raise StopPilot("No eligible public posts")
    payload = web_input("moomoo", ["00700"])
    urls = [
        {
            "url": f"https://www.moomoo.com/stock/{code}-HK/community",
            "userData": {"posts": urls[i : i + 8]},
        }
        for i, code in zip(
            range(0, len(urls), 8),
            ["00005", "00700", "01810", "03690", "09988"],
            strict=False,
        )
    ]
    payload.update(
        startUrls=urls,
        pageFunction=Path(__file__).with_name("metrics.js").read_text(encoding="utf8"),
        customData={"renderProfiles": mode == "rendered"},
        pageFunctionTimeoutSecs=150,
        maxPagesPerCrawl=len(urls) + (4 if mode == "rendered" else 0),
        maxConcurrency=2,
        proxyConfiguration=included_proxy(client),
    )
    collect(
        client, "metrics-" + mode, WEB, payload, None, 90 if mode == "profiles" else 300
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["profiles", "remaining", "rendered"])
    try:
        fetch(parser.parse_args().mode)
    except StopPilot as error:
        raise SystemExit(str(error)) from None
    except Exception as error:  # noqa: BLE001 - keep tokens out of the console
        raise SystemExit(type(error).__name__) from None
