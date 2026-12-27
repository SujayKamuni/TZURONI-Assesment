import numpy as np
import pandas as pd
import pytest

from sentiment_agent.features.sentiment import (
    METRICS,
    aggregate,
    probabilities,
    weights,
)


def test_label_map():
    np.testing.assert_allclose(
        probabilities([[1000, 1000, 1000]], ["Positive", "Negative", "Neutral"]),
        [[1 / 3] * 3],
    )
    np.testing.assert_allclose(
        probabilities(
            [[0] * 5],
            ["Very Negative", "Negative", "Neutral", "Positive", "Very Positive"],
        ),
        [[0.4, 0.2, 0.4]],
    )
    with pytest.raises(ValueError):
        probabilities([[0, 0, 0]], ["up", "down", "neutral"])


def test_weight_limits():
    data = pd.DataFrame(
        [[None] * 4, [0] * 4, [1e9] * 4, [100, None, None, None]], columns=METRICS
    )
    np.testing.assert_allclose(weights(data), [1, 1, 2, 2])


def test_equal_channels_with_missing_data():
    df = pd.DataFrame(
        {
            "exchange": ["HKEX"] * 4,
            "code": ["00700"] * 4,
            "session": [1, 1, 1, 2],
            "source": ["lihkg", "moomoo", "exa", "exa"],
            "kind": ["social", "social", "news", "news"],
            "score": [-1, 1, 1, -0.5],
            "weight": [2, 1, 1, 1],
        }
    )
    result = aggregate(df, "session", True)
    assert result.combined_score.tolist() == [0.5, -0.5]
    assert result.combined_weighted.iloc[0] == pytest.approx(1 / 3)
    assert pd.isna(result.social_score.iloc[1])
    assert result.both_present.tolist() == [True, False]
    retro = aggregate(df.drop(columns="weight"), "session", False)
    assert not any("weighted" in name for name in retro.columns)
    assert aggregate(df.iloc[:0], "session", True).empty
