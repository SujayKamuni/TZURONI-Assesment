"""CPU-only text scoring. Models and inputs are loaded from local files."""

import argparse
import json

import numpy as np
import onnxruntime as ort
import pandas as pd
from tokenizers import Tokenizer

from ..config import ROOT
from .download import CACHE, MODELS

LABELS = ["negative", "neutral", "positive"]
LIMIT = 256


def probabilities(logits, labels):
    values = np.asarray(logits, dtype=float)
    if not np.isfinite(values).all() or values.shape[-1] != len(labels):
        raise ValueError("Invalid model output")
    exp = np.exp(values - values.max(axis=1, keepdims=True))
    probs = exp / exp.sum(axis=1, keepdims=True)
    reduced = np.array([label.lower().removeprefix("very ") for label in labels])
    if set(reduced) != set(LABELS):
        raise ValueError("Unsupported labels")
    return np.column_stack([probs[:, reduced == label].sum(axis=1) for label in LABELS])


class Classifier:
    def __init__(self, name):
        folder = CACHE / MODELS[name][1]
        config = json.loads((folder / "config.json").read_text(encoding="utf8"))
        self.labels = [
            config["id2label"][str(i)] for i in range(len(config["id2label"]))
        ]
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json")).compile()

        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(folder / "model_quantized.onnx"),
            options,
            providers=["CPUExecutionProvider"],
        )

    def score(self, texts, terms=None):
        texts = list(texts)
        encoded = self.tokenizer.encode_batch(texts)
        terms = list(terms) if terms is not None else [""] * len(texts)
        values = np.empty((len(encoded), 3))
        # Independent calls keep quantization independent of other events or future batches.
        for index, (embedding, text, term) in enumerate(
            zip(encoded, texts, terms, strict=True)
        ):
            ids = embedding.ids
            if len(ids) > LIMIT:
                offset = text.lower().find(term.lower())
                center = (
                    len(self.tokenizer.encode(text[:offset]).ids) if offset > 0 else 0
                )
                start = max(1, min(center - LIMIT // 2, len(ids) - LIMIT + 1))
                ids = [ids[0], *ids[start : start + LIMIT - 2], ids[-1]]
            tokens = np.asarray([ids], dtype=np.int64)
            logits = self.session.run(
                None, {"input_ids": tokens, "attention_mask": np.ones_like(tokens)}
            )[0]
            values[index] = probabilities(logits, self.labels)[0]
        result = pd.DataFrame(values, columns=LABELS)
        result["label"] = result[LABELS].idxmax(axis=1)
        result["score"] = result.positive - result.negative
        result["truncated"] = [len(e.ids) > LIMIT for e in encoded]
        return result


def compare():
    checks = pd.read_csv(ROOT / "config/sentiment_checks.csv")
    results = []
    for name in MODELS:
        result = Classifier(name).score(checks.text)
        results.append(
            pd.concat([checks, result], axis=1).assign(
                model=name, correct=result.label == checks.expected
            )
        )
    report = pd.concat(results, ignore_index=True)
    print(report.groupby(["model", "language"]).correct.sum())

    report.to_csv(
        ROOT / "reports/sentiment_checks.csv", index=False, encoding="utf-8-sig"
    )


KEY = ["exchange", "code"]
ID = [*KEY, "kind", "source", "item_id"]
METRICS = ["likes", "views", "reposts", "author_followers"]


def weights(frame):
    # Log growth, bounded by 2x. Missing counts never imply a negative signal.
    scale = pd.Series(
        {"likes": 100, "reposts": 50, "views": 10000, "author_followers": 10000}
    )
    counts = frame[METRICS].astype(float)
    bonus = (np.log1p(counts) / np.log1p(scale)).clip(0, 1)
    return 1 + bonus.mean(axis=1).fillna(0)


def aggregate(events, session, weighted):
    keys = [*KEY, session]
    rows = []
    for (exchange, code, day), group in events.groupby(keys):
        row = {"exchange": exchange, "code": code, session: day}
        for src in ["social", "news"]:
            sub = group[group.kind == src]
            row[src + "_count"] = len(sub) or None
            row[src + "_score"] = sub.score.mean()
            if src == "social":
                row["social_sources"] = sub.source.nunique()
                if weighted:
                    row["social_weighted"] = (
                        np.average(sub.score, weights=sub.weight)
                        if len(sub)
                        else np.nan
                    )
        rows.append(row)
    cols = keys + [
        "social_count",
        "social_sources",
        "news_count",
        "social_score",
        "news_score",
    ]
    if weighted:
        cols += ["social_weighted"]
    out = pd.DataFrame(rows, columns=cols)
    for col in ("social_count", "news_count"):
        out[col] = out[col].astype("Int64")
    for col in ["social_score", "news_score"]:
        out[col] = out[col].astype(float)
    out["combined_score"] = out[["social_score", "news_score"]].mean(axis=1)
    out["both_present"] = out.social_score.notna() & out.news_score.notna()
    if weighted:
        out["social_weighted"] = out.social_weighted.astype(float)
        out["combined_weighted"] = out[["social_weighted", "news_score"]].mean(axis=1)
    return out


def score_cached(data, path):
    # Cache by the exact model input, including the term used for truncation.
    cols = [*LABELS, "score", "label", "truncated"]
    keys = ["clean_text", "match"]
    pred = pd.DataFrame(index=data.index, columns=cols)
    if path.exists():
        saved = pd.read_parquet(path)
        saved = saved[saved.model_revision == MODELS["xlm"][1]].drop_duplicates(keys)
        pred = data[keys].merge(
            saved[keys + cols], on=keys, how="left", validate="many_to_one"
        )[cols]
    missing = pred.score.isna()
    if missing.any():
        batch = data.loc[missing]
        new = Classifier("xlm").score(batch.clean_text, batch.match)
        new.index = batch.index
        pred = (
            pd.concat([pred[~missing], new]).sort_index() if (~missing).any() else new
        )
    return pred.astype({"truncated": bool, "score": float})


def run(root=ROOT):
    folder = root / "data/processed/prepared"
    out = root / "data/processed/sentiment"
    out.mkdir(parents=True, exist_ok=True)
    reports = root / "reports"
    reports.mkdir(exist_ok=True, parents=True)
    data = pd.concat(
        [pd.read_parquet(folder / f"{name}.parquet") for name in ("social", "news")],
        ignore_index=True,
    )
    data = data.loc[data.eligible].reset_index(drop=True)
    if data.empty or data.duplicated(ID).any():
        raise ValueError("Missing or duplicate eligible items")
    pred = score_cached(data, out / "items.parquet")
    scored = pd.concat([data, pred], axis=1)
    scored["model_revision"] = MODELS["xlm"][1]
    scored["weight"] = weights(scored)
    scored.to_parquet(out / "items.parquet", index=False)
    score_fields = ID + LABELS + ["score", "label", "truncated", "model_revision"]
    # Only the publication-time reconstruction drops collection and engagement data.
    for name in ("publication", "pending", "observed"):
        timeline = pd.read_parquet(folder / f"{name}_events.parquet")
        session = "publication_session" if name == "publication" else "observed_session"
        fields = score_fields if name == "publication" else score_fields + ["weight"]
        joined = timeline.merge(
            scored[fields], on=ID, validate="one_to_one", how="left"
        )
        if joined.score.isna().any():
            raise ValueError("Unmatched text event")
        if name == "observed" and (joined.observed_utc > joined.close_utc).any():
            raise ValueError("Observation was unavailable at close")
        daily = aggregate(joined, session, name != "publication")
        daily.to_parquet(out / f"{name}_daily.parquet", index=False)
        daily.to_csv(
            reports / f"sentiment_{name}.csv", index=False, float_format="%.6f"
        )
        print(name, len(joined), "events", len(daily), "stock sessions")
    summary = []
    coverage = pd.read_csv(reports / "preprocessing_coverage.csv", dtype={"code": str})
    for item in coverage.itertuples():
        subset = scored[(scored.code == item.code) & (scored.source == item.source)]
        if len(subset) != item.eligible:
            raise ValueError("Rerun preprocessing to refresh coverage")
        row = {
            "exchange": item.exchange,
            "code": item.code,
            "name": item.company,
            "source": item.source,
            "scored": len(subset),
            "needs_review": item.needs_review,
            "tone": subset.score.mean(),
            "weighted_tone": np.average(subset.score, weights=subset.weight)
            if len(subset)
            else None,
        }
        for label in LABELS:
            row[label] = int(subset.label.eq(label).sum())
        for metric in METRICS:
            row[metric + "_missing"] = (
                int(subset[metric].isna().sum()) if item.source != "exa" else None
            )
        summary.append(row)
    pd.DataFrame(summary).to_csv(
        reports / "sentiment_sources.csv", index=False, float_format="%.6f"
    )
    print(scored.groupby(["kind", "label"]).size())
    return scored


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    if args.compare:
        compare()
    else:
        run()
