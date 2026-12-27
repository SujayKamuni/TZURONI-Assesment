import pandas as pd
import pytest

from sentiment_agent.models.signals import decide

NOW = pd.Timestamp("2026-12-26T15:00:00Z")


def candidate(move=0.03, score=0.4):
    row = {
        "exchange": "HKEX",
        "session": "2026-12-24",
        "target_session": "2026-12-28",
        "cutoff_utc": "2026-12-24T04:15:00Z",
        "issued_utc": "2026-12-26T14:00:00Z",
        "target_close_utc": "2026-12-28T08:00:00Z",
        "available_utc": pd.Timestamp("2026-12-24T04:15:00Z"),
        "close": 100,
        "reference_close": 100,
        "support_20": 95,
        "resistance_20": 105,
        "reference_action": False,
        "action_flag": False,
        "close_disagreement": False,
        "enhanced_ready": True,
        "social_count": 4,
        "social_sources": 2,
        "news_count": 1,
        "social_score": score,
        "news_score": score,
        "combined_score": score,
        "enhanced_return": move,
        "enhanced_close": 100 * (1 + move),
        "paired_rows": 90,
    }
    for model, base, error in [
        ("enhanced", "matched_price", 1),
        ("matched_price", "no_change", 2),
    ]:
        metrics = {
            "status": "scored",
            "baseline": base,
            "scheduled": 60,
            "n": 60,
            "start": "2026-09-30",
            "end": row["session"],
            "price_mae": error,
            "baseline_price_mae": error + 1,
            "direction_pct": 55,
            "extreme_returns": 0,
        }
        row.update({f"{model}_test_{k}": v for k, v in metrics.items()})
    return row


@pytest.mark.parametrize(
    ("move", "score", "expected"),
    [
        (0.03, 0.2, "Long"),
        (-0.03, -0.2, "Short"),
        (0.03, 0, "Flat"),
        (0.03, -0.2, "Flat"),
        (0.005, 0.2, "Flat"),
        (0.05, 0.2, "Flat"),
        (-0.05, -0.2, "Flat"),
    ],
)
def test_indications(move, score, expected):
    assert decide(candidate(move, score), NOW)[0] == expected


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("social_sources", 1),
        ("news_count", 0),
        ("combined_score", None),
        ("enhanced_close", float("nan")),
        ("enhanced_return", 0.99),
        ("paired_rows", 59),
        ("enhanced_test_n", 59),
        ("matched_price_test_status", "pending"),
        ("enhanced_test_price_mae", 2),
        ("matched_price_test_baseline_price_mae", 0.9),
        ("enhanced_test_end", "2026-12-28"),
        ("enhanced_test_direction_pct", 50),
        ("enhanced_test_extreme_returns", 1),
        ("action_flag", True),
        ("close_disagreement", True),
        ("support_20", 101),
        ("target_session", "2026-12-29"),
    ],
)
def test_missing_or_unsafe_evidence(field, value):
    row = candidate()
    row[field] = value
    position, reason = decide(row, NOW)
    assert position == "Withheld" and reason


def test_expiry_and_early_issue():
    row = candidate()
    for now in [pd.Timestamp(row["target_close_utc"]), pd.Timestamp(row["cutoff_utc"])]:
        assert decide(row, now)[0] == "Withheld"
