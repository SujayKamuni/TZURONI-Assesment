"""Opt-in, keyless public Telegram history. Kept apart from Apify collection and model inputs."""

import json
import re
from datetime import UTC, datetime
from time import sleep

import requests
from bs4 import BeautifulSoup

from ..config import ROOT

START = datetime(2026, 9, 1, tzinfo=UTC)
END = datetime(2026, 12, 25, tzinfo=UTC)
# All channels are public. Follow only the displayed earlier-page cursor.
SEARCHES = {
    "FinanceNewsDaily": ["腾讯", "阿里巴巴", "小米", "美团", "汇丰", "HSBC"],
    "zaihuapd": ["小米", "腾讯", "阿里巴巴", "美团"],
    "shinhanresearch": ["기아", "현대차", "네이버", "하이닉스", "삼성전자"],
    "companyreport": ["기아", "현대차", "NAVER", "하이닉스", "삼성전자"],
    "meritz_research": ["기아", "현대차", "네이버"],
    "shinhan_park": ["기아", "현대차"],
    "xiaomiui": ["Xiaomi"],
}


def parse(page, channel, term):
    doc = BeautifulSoup(page, "html.parser")
    rows = []
    oldest = None
    for post in doc.select(".tgme_widget_message[data-post]"):
        pid = post["data-post"]
        if not re.fullmatch(re.escape(channel) + r"/\d+", pid, re.IGNORECASE):
            continue
        time = post.select_one(".tgme_widget_message_date time[datetime]")
        body = post.select_one(".tgme_widget_message_text")
        if not time or not body:
            continue
        published = datetime.fromisoformat(time["datetime"])
        if not published.tzinfo:
            continue
        oldest = min(published, oldest or published)
        meta = post.select_one(".tgme_widget_message_meta")
        if not START <= published < END or (
            meta and "edited" in meta.get_text().lower()
        ):
            continue
        text = body.get_text(" ", strip=True)
        if term.casefold() not in text.casefold():
            continue
        rows.append(
            {
                "id": pid,
                "published": published.astimezone(UTC).isoformat(),
                "text": text[:8000],
            }
        )
    cursor = doc.select_one("a[data-before]")
    before = cursor.get("data-before") if cursor and oldest and oldest > START else None
    return rows, before if before and before.isdigit() else None


def fetch(root=ROOT):
    folder = root / "data/raw/reconstruction/telegram"
    folder.mkdir(exist_ok=True, parents=True)
    with requests.Session() as session:
        for channel, terms in SEARCHES.items():
            for i, term in enumerate(terms):
                before = None
                total = 0
                for page in range(5):
                    target = folder / f"{channel}-{i}-{page}.json"
                    if not target.exists():
                        params = {"q": term}
                        if before:
                            params["before"] = before
                        url = "https://t.me/s/" + channel
                        sleep(1.1)
                        try:
                            resp = session.get(
                                url, params=params, timeout=12, allow_redirects=False
                            )
                            if resp.status_code in (403, 429):
                                raise RuntimeError(
                                    "Public archive access unavailable. Collection stopped."
                                )
                            if resp.status_code != 200:
                                break
                            rows, nxt = parse(resp.content, channel, term)
                        except requests.RequestException:
                            print("Skipped unavailable page", target.name, flush=True)
                            break
                        record = {
                            "source": resp.url,
                            "observed": datetime.now(UTC).isoformat(),
                            "before": before,
                            "next": nxt,
                            "rows": rows,
                        }
                        target.write_text(
                            json.dumps(record, ensure_ascii=False), encoding="utf8"
                        )
                    data = json.loads(target.read_text(encoding="utf8"))
                    total += len(data["rows"])
                    if not data["next"] or (
                        before and int(data["next"]) >= int(before)
                    ):
                        break
                    before = data["next"]
                print(channel, i, total, flush=True)


if __name__ == "__main__":
    fetch()
