"""Build a local review copy from an allowlist. Never export provider snapshots."""

from zipfile import ZIP_DEFLATED, ZipFile

from .config import ROOT

FILES = [
    "START_HERE.md",
    "README.md",
    "PIPELINE.md",
    "VALIDATION.md",
    "output/pdf/Market-Lens-results.pdf",
    "output/pdf/Market-Lens-Validation_Detailed.pdf",
    "output/pdf/Market-Lens-Validation-Summary.pdf",
    "ASSESSMENT.md",
    "requirements.in",
    "requirements.txt",
    "pyproject.toml",
    ".streamlit/config.toml",
    ".env.example",
    ".gitignore",
    "dashboard/app.py",
    "config/assets.csv",
    "config/krx_confirmed.csv",
    "config/sentiment_checks.csv",
]
REPORTS = [
    "market_report.html",
    "market_overview.csv",
    "study_inputs.csv.gz",
    "study_reference.csv.gz",
    "benchmark_predictions.csv.gz",
    "model_benchmark.csv",
    "common_dates.csv",
    "failure_analysis.csv",
    "largest_errors.csv",
    "shadow_tracking.csv",
    "reconstructed_scores.csv",
    "reconstruction_coverage.csv",
    "sentiment_trials.csv",
    "sentiment_comparison.csv",
    "sentiment_by_stock.csv",
    "sentiment_placebo.csv",
    "prospective_trials.csv",
    "prospective_metrics.csv",
    "source_coverage.csv",
    "daily_tone.csv",
    "price_chart.csv",
    "news_links.json",
    "news_index.html",
    "HKEX_ranking.csv",
    "KRX_ranking.csv",
    "price_audit.csv",
    "price_coverage.csv",
    "social_coverage.csv",
    "news_coverage.csv",
    "research_tracking.csv",
    "preopen_metrics.csv",
    "preopen_summary.csv",
    "automaker_metrics.csv",
    "automaker_predictions.csv",
    "automaker_tracking.csv",
    "selected_summary.csv",
    "krx_confirmation.csv",
    "public_supplement.csv",
    "preopen_predictions.csv",
    "preopen_tracking.csv",
    "forward_tracking.csv",
    "forecasts_latest.csv",
    "signals_latest.csv",
    "validation_metrics.csv",
    "final_test.csv",
    "walk_forward.csv",
    "feature_coverage.csv",
    "preprocessing_coverage.csv",
    "preprocessing_exclusions.csv",
    "sentiment_checks.csv",
    "retrospective_coverage.csv",
    "retrospective_features.csv",
    "sentiment_sources.csv",
    "sentiment_publication.csv",
    "sentiment_pending.csv",
    "sentiment_observed.csv",
    "daily_prices.csv",
    "features_latest.csv",
]


def package(root=ROOT):
    paths = [root / p for p in FILES] + [root / "reports" / p for p in REPORTS]
    for pattern in [
        "src/sentiment_agent/**/*.py",
        "src/sentiment_agent/ingest/*.js",
        "src/sentiment_agent/report.html",
        "tests/test_*.py",
        "reports/research/*.json",
        "reports/preopen/*.json",
        "reports/automakers/*.json",
        "reports/forecasts/*.json",
        "reports/trials/*.json",
        "reports/shadow/*.json",
    ]:
        paths.extend(sorted(root.glob(pattern)))
    folder = root / "output"
    folder.mkdir(exist_ok=True)
    path = folder / "Market-Lens-review.zip"
    temp = path.with_suffix(".tmp")
    with ZipFile(temp, "w", compression=ZIP_DEFLATED) as bundle:
        for file in paths:
            name = file.relative_to(root).as_posix()
            if file.resolve() != file.absolute() or not file.is_file():
                raise ValueError(f"Missing or redirected review file {name}")
            if name == ".env.example":
                bundle.writestr(name, "APIFY_TOKEN=\nEXA_API_KEY=\n")
            else:
                bundle.write(file, name)
    with ZipFile(temp) as bundle:
        if bundle.testzip() is not None or len(bundle.namelist()) != len(
            set(bundle.namelist())
        ):
            raise ValueError("Invalid review archive")
    temp.replace(path)
    print("Review archive", path)
    return path


if __name__ == "__main__":
    package()
