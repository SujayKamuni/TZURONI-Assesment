"""Streamlit dashboard. Only local, already generated results are read here."""

import json
from datetime import UTC, datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from sentiment_agent.config import ROOT
from sentiment_agent.report import SORTS, current_positions, rank

st.set_page_config(page_title="Market Lens · HKEX and KRX", layout="wide")
REPORTS = ROOT / "reports"
GREEN = "#087767"
GOLD = "#B36F20"


def read(name):
    return pd.read_csv(REPORTS / f"{name}.csv", dtype={"code": str})


def display(value, decimals=2):
    return "—" if pd.isna(value) else f"{value:,.{decimals}f}"


def chart(frame, x, series, axis):
    fig = go.Figure()
    for col, label, color, dash in series:
        fig.add_trace(
            go.Scatter(
                x=frame[x],
                y=frame[col],
                name=label,
                mode="lines+markers" if len(frame) <= 12 else "lines",
                line={"color": color, "width": 2.5, "dash": dash},
                connectgaps=False,
            )
        )
    fig.update_layout(
        height=320,
        margin={"l": 5, "r": 12, "t": 5, "b": 0},
        hovermode="x unified",
        yaxis_title=axis,
        legend={"orientation": "h", "y": -0.16},
        separators=".,",
    )
    fig.update_yaxes(gridcolor="#e9edec")
    fig.update_xaxes(type="category", nticks=7)
    return fig


def metrics(items):
    for col, (label, value) in zip(st.columns(len(items)), items, strict=True):
        col.metric(label, value, border=True)


def evidence(code, stock, decimals):
    if not (REPORTS / "sentiment_comparison.csv").exists():
        st.info("The historical study has not been built for this snapshot.")
        return
    st.subheader("Does sentiment help?")
    trials = (
        read("prospective_trials")
        if (REPORTS / "prospective_trials.csv").exists()
        else pd.DataFrame()
    )
    if not trials.empty:
        done = trials.status.eq("observed").sum()
        st.write(
            f"**Forward test** · {done} of {len(trials)} registered outcomes observed"
        )
        trial = trials[
            (trials.code == code) & (trials.target_session == stock.target_session)
        ]
        if len(trial):
            row = trial.iloc[0]
            metrics(
                [
                    ("Market only", display(row.market_close, decimals)),
                    ("With sentiment", display(row.combined_close, decimals)),
                    (
                        "Effect in " + stock.currency,
                        f"{row.combined_close - row.market_close:+,.{decimals}f}",
                    ),
                    (
                        "Actual close",
                        display(row.actual_close, decimals)
                        if pd.notna(row.actual_close)
                        else row.status.capitalize(),
                    ),
                ]
            )
            st.caption(
                f"{stock['name']} · {stock.target_session} · {stock.currency}. Both estimates use the same market inputs and issue-time text cutoff."
            )
        if done:
            st.dataframe(read("prospective_metrics"), hide_index=True, width="stretch")
    st.subheader("Historical reconstruction")
    st.caption(
        "The text was collected later. Each simulation assumes social posts appeared one hour after publication and news appeared 36 hours later. This cannot establish live availability."
    )
    options = {
        "All stocks · social and news": "one_or_more",
        str(stock["name"]) + " only": "stock",
        "Fresh US session": "fresh_us",
        "Two social platforms plus news": "two_or_more",
        "Delay test · original timing": "matched_normal",
        "Delay test · 24 hours later": "matched_plus_24h",
        "Learned adjustment": "rolling_fit",
    }
    choice = options[st.selectbox("Comparison sample", list(options))]
    if choice == "stock":
        frame = read("sentiment_by_stock")
        group = frame.loc[frame.code.eq(code)].copy()
    else:
        frame = read("sentiment_comparison")
        group = frame.loc[frame["sample"].eq(choice)].copy()
    if group.empty:
        st.info("No matched cases for this sample.")
        return
    both = group[group.model.eq("combined")].iloc[0]
    st.write(
        f"**{both.n} matched forecasts** · {both.dates} dates · {both['first']} to {both['last']}"
    )
    names = {
        "market": "Market only",
        "news": "Market + news",
        "social": "Market + social",
        "combined": "Market + both",
        "text_only": "Sentiment alone",
        "learned": "Fitted adjustment",
    }
    group["model"] = group.model.map(names)
    a, b = st.columns([1, 1])
    for target, key, title, unit in [
        (a, "direction_pct", "Correct direction", "%"),
        (b, "mae_bps", "Mean absolute error", " bp"),
    ]:
        figure = go.Figure(
            go.Bar(
                x=group[key],
                y=group.model,
                orientation="h",
                marker_color=[
                    GREEN if v == "Market + both" else "#526e80" for v in group.model
                ],
                text=[f"{v:.2f}{unit}" for v in group[key]],
                textposition="outside",
                cliponaxis=False,
            )
        )
        figure.update_layout(
            height=242,
            margin={"l": 5, "r": 76, "t": 34, "b": 10},
            title={"text": title, "font": {"size": 15}},
            xaxis={"rangemode": "tozero", "showticklabels": False},
            yaxis={"autorange": "reversed"},
        )
        target.plotly_chart(figure, width="stretch")
    st.write(
        f"Adding both signals changed direction accuracy by **{both.direction_gain_pp:+.2f} percentage points** and reduced error by **{both.gain_bps:+.2f} bp**."
        if both.gain_bps >= 0
        else f"Adding both signals changed direction accuracy by **{both.direction_gain_pp:+.2f} percentage points** and increased error by **{-both.gain_bps:.2f} bp**."
    )
    interval = (
        f"The 95% interval for error reduction is {both.gain_bps_low:+.2f} to {both.gain_bps_high:+.2f} bp."
        if pd.notna(both.gain_bps_low)
        else "Too few dates for a block interval."
    )
    st.caption(
        interval
        + " One basis point is 0.01% of the previous close. Half the 14 additional correct directions in the full reconstruction came from one day without fresh US data."
    )
    st.subheader("Market models without sentiment")
    comparison = read("common_dates")
    part = comparison[comparison.code.isin([code, "All"])].copy()
    part["model"] = part.model.map(
        {"preopen_return": "Current", "selected": "Candidate"}
    )
    part["code"] = part.code.replace({code: stock["name"], "All": "All stocks"})
    st.dataframe(
        part.rename(
            columns={
                "window": "Sample",
                "code": "Company",
                "model": "Model",
                "n": "Cases",
                "correct": "Correct",
                "direction_pct": "Direction (%)",
                "mae_bps": "MAE (bp)",
                "rmse_bps": "RMSE (bp)",
            }
        ).round(2),
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "The candidate improved directional accuracy over the full common period but raised average error. We track its forecasts separately from issued estimates."
    )


def main():
    if not (REPORTS / "market_overview.csv").is_file():
        st.title("Market Lens")
        st.info("No local report yet. Run the cached rebuild described in README.md.")
        return
    table = current_positions(read("market_overview"), datetime.now(UTC))
    st.html("""<style>
    .stMainBlockContainer {max-width:1450px;padding:2.6rem 4% 3rem}
    [data-testid="stMetricValue"]{font-size:1.65rem;font-weight:650;color:#133f40}
    [data-testid="stMetric"]{background:white}
    .brand {font-size:.75rem;letter-spacing:.15em;color:#06705e;font-weight:700;margin-top:12px}
    </style><div class="brand">MARKET LENS &nbsp; / &nbsp; EQUITIES RESEARCH</div>""")
    left, right = st.columns([3, 1])
    with right:
        exchange = st.radio("Exchange", ["HKEX", "KRX"], index=1, horizontal=True)
    stocks = table[table.exchange == exchange]
    row = stocks.iloc[0]
    currency = row.currency
    decimals = 2 if exchange == "HKEX" else 0
    with left:
        st.title(
            "Hong Kong equities" if exchange == "HKEX" else "South Korean equities"
        )
        st.caption(
            f"Close {row.session} · Next session {row.target_session} · {currency} · Ten-day sample ending {pd.Timestamp(row.window_end_utc):%d %b %Y %H:%M} UTC"
        )
    prediction = st.container(border=True)
    metrics(
        [
            ("Social mentions", int(stocks.mentions.sum())),
            ("News matches", int(stocks.articles.sum())),
            ("2+ social sources", f"{stocks.sources.ge(2).sum()} / {len(stocks)}"),
            (
                "Forecast direction",
                f"{stocks.direction.eq('Up').sum()} up · {stocks.direction.eq('Down').sum()} down",
            ),
        ]
    )
    a, b, c = st.columns([3, 2, 1])
    with a:
        st.subheader("Stock ranking")
    with b:
        by = st.selectbox("Sort by", list(SORTS), label_visibility="collapsed")
    with c:
        ascending = st.toggle("Low first")
    frame = rank(stocks, by, ascending)
    fields = [
        "code",
        "name",
        "reference_close",
        "forecast_close",
        "mentions",
        "tone",
        "direction",
        "position",
        "support_20",
        "resistance_20",
        "model",
    ]
    st.dataframe(
        frame[fields],
        hide_index=True,
        width="stretch",
        column_config={
            "code": "Ticker",
            "name": "Company",
            "reference_close": f"Close ({currency})",
            "mentions": st.column_config.ProgressColumn(
                "Mentions",
                min_value=0,
                max_value=max(1, int(frame.mentions.max())),
                format="%d",
            ),
            "tone": st.column_config.NumberColumn("Sentiment", format="%+.3f"),
            "direction": "Direction",
            "forecast_close": st.column_config.NumberColumn(
                f"Predicted close ({currency})", format=f"%.{decimals}f"
            ),
            "position": "Position",
            "support_20": "Support",
            "resistance_20": "Resistance",
            "model": "Estimate",
        },
    )
    st.caption(
        "Counts cover explicit matches in a partial sample. Direction sorts by signed forecast return. The pre-open model uses later market data. Sentiment adjustments remain experimental and cannot authorize a position."
    )
    left, right = st.columns([3, 1])
    choices = stocks.sort_values("code").set_index("code")
    with left:
        code = st.selectbox(
            "Inspect stock",
            list(choices.index),
            format_func=lambda v: f"{choices.loc[v, 'name']}   ·   {v}",
            key=exchange,
        )
    with right:
        st.download_button(
            "Download ranking",
            data=frame[fields].to_csv(index=False).encode("utf-8-sig"),
            file_name=f"{exchange}_ranking.csv",
            mime="text/csv",
            width="stretch",
        )
    s = choices.loc[code]
    with prediction:
        st.subheader(f"{s['name']} ({code}) · Price prediction")
        a, b, c = st.columns(3)
        a.metric(
            f"Last close · {s.session}",
            f"{display(s.reference_close, decimals)} {currency}",
        )
        b.metric(
            f"Predicted close · {s.target_session}",
            f"{display(s.forecast_close, decimals)} {currency}",
        )
        c.metric(
            "Expected change",
            f"{s.forecast_return:+.2%}" if pd.notna(s.forecast_return) else "—",
        )
        st.caption(
            f"{s.model} · Experimental forecast. Use Inspect stock below to change companies. Position refers to trade eligibility."
        )

    def selected(name):
        df = read(name)
        return df[(df.exchange == exchange) & (df.code == code)]

    if pd.notna(s.get("regular_confirmed")) and s.regular_confirmed:
        st.caption(
            f"Stock Analysis confirms the regular close of {display(s.reference_close, decimals)} {currency}. "
            f"Naver after-market close {display(s.after_price, decimals)} {currency}. "
            + (
                "The alternate series matches this later quote."
                if s.after_confirmed
                else f"The alternate series reports {display(s.alternate_close, decimals)} {currency}. The difference remains flagged."
            )
        )
    elif s.close_disagreement:
        st.warning(
            f"Price feeds disagree. Displayed {s.price_source} close {display(s.reference_close, decimals)} · alternate close {display(s.alternate_close, decimals)} {currency}."
        )
    st.info(f"**Position · {s.position}**  —  {str(s.reason).replace(' | ', '. ')}.")
    view, impact, history, coverage = st.tabs(
        ["Forecast and sentiment", "Sentiment impact", "Validation", "Sources and news"]
    )
    with view:
        first, second = st.columns([1.35, 1])
        with first:
            st.subheader("Price and 20-session range")
            prices = read("price_chart")
            prices["session"] = pd.to_datetime(prices.session)
            prices = (
                prices[(prices.exchange == exchange) & (prices.code == code)]
                .sort_values("session")
                .tail(60)
                .copy()
            )
            prices["session"] = prices.session.dt.strftime("%Y-%m-%d")
            fig = chart(
                prices,
                "session",
                [
                    ("close", "Close", GREEN, "solid"),
                    ("support_20", "Support", "#4882bb", "dot"),
                    ("resistance_20", "Resistance", GOLD, "dot"),
                ],
                currency,
            )
            if pd.notna(s.forecast_close):
                fig.add_trace(
                    go.Scatter(
                        x=[s.session, s.target_session],
                        y=[s.reference_close, s.forecast_close],
                        mode="lines+markers",
                        line={"dash": "dot", "color": "#773dc1"},
                        name=s.model + " estimate",
                    )
                )
            st.plotly_chart(fig, width="stretch")
            st.caption(
                f"Reference close {s.close_utc} · Price source {s.price_source}. Support and resistance are the lowest low and highest high of the last 20 completed sessions."
            )
        with second:
            st.subheader("Social and news tone")
            daily = selected("daily_tone").copy()
            daily["day"] = daily.end.str.slice(0, 10)
            fig = chart(
                daily,
                "day",
                [
                    ("social_tone", "Social", GREEN, "solid"),
                    ("news_tone", "News", GOLD, "solid"),
                ],
                "Tone",
            )
            fig.update_yaxes(range=[-1.05, 1.05])
            st.plotly_chart(fig, width="stretch")
            st.caption(
                "Publication time · rolling 24-hour bins ending in UTC. Missing samples leave gaps. Only observed texts enter forecasts."
            )
        metrics(
            [
                ("Original price-only", display(s.price_close, decimals)),
                ("Earlier research", display(s.research_close, decimals)),
                ("Pre-open model", display(s.get("new_preopen_close"), decimals)),
                ("Pre-open + tone", display(s.get("new_adjusted_close"), decimals)),
            ]
        )
        if pd.notna(s.get("new_preopen_close")):
            st.caption(
                f"Pre-open forecast issued {s.new_issued_utc} · {int(s.new_sources)} social sources · Tone {display(s.new_tone, 3)}. "
                + (
                    "The provisional adjustment adds 0.25 × 20-session volatility × tone to the pre-open return. Earlier estimates remain frozen."
                    if pd.notna(s.get("new_adjusted_close"))
                    else "Insufficient recent text for a sentiment adjustment."
                )
            )
        elif pd.notna(s.research_close):
            st.caption(
                f"Research issue {s.research_issued} · {int(s.research_sources)} social source(s) plus Exa. Return equals price Ridge plus 0.25 × 20-session daily volatility × sentiment. The coefficient is provisional. The issued value stays fixed as the sample updates."
            )
        else:
            st.caption(
                "No pre-open research estimate. The price-only forecast is shown when available."
            )
        if pd.notna(s.get("peer_preopen_close")):
            st.subheader("Automaker comparison")
            metrics(
                [
                    ("Peer market forecast", display(s.peer_preopen_close, decimals)),
                    ("Peers + tone", display(s.peer_adjusted_close, decimals)),
                    ("Tone at issue", display(s.peer_tone, 3)),
                ]
            )
            st.caption(
                (
                    "Kia uses the peer forecast. "
                    if s.model.startswith("Auto peers")
                    else "Hyundai retains the earlier model. "
                )
                + f"The alternative uses US-traded Toyota and Honda. Issued {s.peer_issued_utc}. "
                "The earlier forecast is preserved with its original information cutoff."
            )
    with history:
        if (REPORTS / "preopen_summary.csv").is_file():
            summary = read(
                "selected_summary"
                if "prior_preopen_mae" in table
                and (REPORTS / "selected_summary.csv").exists()
                else "preopen_summary"
            )
            current = summary.loc[
                (summary.period == "test")
                & (summary.exchange == exchange)
                & (summary.last_target == s.session)
            ]
            if not current.empty:
                result = current.iloc[0]
                st.subheader(f"{exchange} · Historical results for all five stocks")
                metrics(
                    [
                        ("Pre-open direction", f"{result.preopen_direction_pct:.1f}%"),
                        (
                            "Close-time direction",
                            f"{result.original_direction_pct:.1f}%",
                        ),
                        ("Pre-open error", f"{result.preopen_mae_bps:.1f} bps"),
                        ("No-change error", f"{result.no_change_mae_bps:.1f} bps"),
                    ]
                )
                st.caption(
                    f"{result.predictions} forecasts across {result.dates} dates. "
                    f"The middle 95% of the resampled pre-open direction scores ranges from "
                    f"{result.direction_pct_low:.1f}% to {result.direction_pct_high:.1f}%. "
                    "Each of 2,000 samples uses blocks of five dates with all stocks together. "
                    "Errors are mean absolute return errors in basis points. These figures exclude sentiment."
                )
        st.subheader(f"{s['name']} · Walk-forward comparison")
        if pd.notna(s.get("preopen_direction")):
            overnight = selected("preopen_predictions")
            daily_test = overnight[overnight.period == "test"].copy()
            if pd.notna(s.get("auto_direction_pct")):
                peer_stats = selected("automaker_metrics")
                if code == "000270":
                    daily = selected("automaker_predictions")
                    price_map = (
                        daily[daily.period == "test"]
                        .set_index("target_session")
                        .auto_close
                    )
                    daily_test["preopen_close"] = daily_test.target_session.map(
                        price_map
                    )
                st.caption(
                    f"Same-date direction accuracy was {s.prior_preopen_direction:.1f}% for the earlier model and "
                    f"{s.auto_direction_pct:.1f}% for the automaker model. Kia uses the new rule. "
                    "Hyundai keeps the earlier model. The 2024 data guided model design and the 2025 comparison guided adoption."
                )
                st.dataframe(
                    peer_stats[
                        [
                            "period",
                            "n",
                            "baseline_direction_pct",
                            "auto_direction_pct",
                            "baseline_mae_bps",
                            "auto_mae_bps",
                            "no_change_bps",
                        ]
                    ],
                    hide_index=True,
                    width="stretch",
                )
                st.caption(
                    "Errors are mean absolute return errors in basis points. The next chart uses the selected model."
                )
            metrics(
                [
                    ("Pre-open MAE", display(s.preopen_mae)),
                    ("Close-time MAE", display(s.price_test_price_mae)),
                    ("Pre-open direction", display(s.preopen_direction, 1) + "%"),
                    (
                        "Close-time direction",
                        display(s.price_test_direction_pct, 1) + "%",
                    ),
                ]
            )
            st.plotly_chart(
                chart(
                    daily_test,
                    "target_session",
                    [
                        ("actual_close", "Actual", GREEN, "solid"),
                        ("price_close", "Close-time Ridge", GOLD, "dot"),
                        ("preopen_close", "Pre-open", "#5951b5", "dash"),
                    ],
                    currency,
                ),
                width="stretch",
            )
            st.caption(
                "The pre-open model can use US data available 30 minutes before the next local open. The close-time model has an earlier cutoff. Both historical tests exclude sentiment. The validation dates were inspected previously. The 2024 check uses separate dates and earlier training data."
            )
            st.caption("Original pre-open model by period")
            st.dataframe(
                selected("preopen_metrics")[
                    [
                        "period",
                        "start",
                        "end",
                        "n",
                        "active",
                        "preopen_mae",
                        "no_change_mae",
                        "preopen_direction",
                        "original_direction",
                    ]
                ],
                hide_index=True,
                width="stretch",
            )
        st.subheader("Original close-time model")
        history_rows = selected("walk_forward")
        test = history_rows.loc[history_rows.fold == "test"]
        metrics(
            [
                ("Final test rows", int(s.price_test_n)),
                ("Model MAE", display(s.price_test_price_mae)),
                ("No-change MAE", display(s.price_test_baseline_price_mae)),
                ("Direction accuracy", display(s.price_test_direction_pct, 1) + "%"),
            ]
        )
        st.plotly_chart(
            chart(
                test,
                "target_session",
                [
                    ("actual_close", "Actual", GREEN, "solid"),
                    ("price_close", "Price Ridge", GOLD, "dash"),
                ],
                currency,
            ),
            width="stretch",
        )
        st.caption(
            "Expanding daily fits. Three 60-session validation blocks precede the final 60-session test. MAE is mean absolute error in local currency. The test was rerun after correcting five volume bars. A fresh test period is needed. Price-only errors cannot validate sentiment."
        )
        validation = selected("validation_metrics")
        st.dataframe(
            validation[
                [
                    "fold",
                    "model",
                    "baseline",
                    "status",
                    "n",
                    "price_mae",
                    "baseline_price_mae",
                    "direction_pct",
                ]
            ],
            hide_index=True,
            width="stretch",
        )
        st.subheader("Issued forecasts vs actual closes")
        for label, file, col in [
            ("Original price-only", "forward_tracking", "price_close"),
            ("Earlier research", "research_tracking", "research_close"),
            ("Pre-open model", "preopen_tracking", "preopen_close"),
            ("Pre-open + tone", "preopen_tracking", "adjusted_close"),
            ("Auto peers", "automaker_tracking", "preopen_close"),
            ("Auto peers + tone", "automaker_tracking", "adjusted_close"),
        ]:
            path = REPORTS / f"{file}.csv"
            if not path.is_file() or path.stat().st_size < 10:
                continue
            tracking = selected(file)
            if tracking.empty:
                continue
            st.caption(label)
            prefix = col.removesuffix("_close")
            columns = [
                "target_session",
                "issued_utc",
                col,
                "actual_close",
                "status",
                prefix + "_error_bps",
                prefix + "_direction_hit",
            ]
            st.dataframe(
                tracking[[field for field in columns if field in tracking]],
                hide_index=True,
                width="stretch",
            )
    with impact:
        evidence(code, s, decimals)
    with coverage:
        st.subheader("Source coverage")
        st.caption(
            "Tone averages eligible texts within each source. The social mean gives each available discussion source equal weight. The combined score gives social and news equal weight. Missing data stays blank."
        )
        st.dataframe(
            selected("source_coverage")[
                [
                    "source",
                    "status",
                    "items",
                    "days",
                    "tone",
                    "likes",
                    "views",
                    "reposts",
                    "author_followers",
                    "channel_counts",
                    "known_forwards",
                ]
            ],
            hide_index=True,
            width="stretch",
        )
        st.caption(
            "Engagement columns count items that supplied the field. Days count 24-hour bins with matches. Telegram counts may be rounded. Channel counts measure available subscriber totals, and known forwards count forwarded messages. Neither measures individual author followers or repost totals."
        )
        if pd.notna(s.get("both_counts")):
            st.subheader("Separate public engagement sample")
            st.caption(
                f"Mastodon supplied {int(s.both_counts)} matches with both repost and account follower counts. "
                f"{int(s.with_reposts)} had at least one repost and {int(s.automated)} came from accounts marked as bots. "
                "Counts reflect what the instance could see at collection. These matches are excluded from rankings and model inputs."
            )
        st.subheader("Exa news")
        articles = pd.DataFrame(
            json.loads((REPORTS / "news_links.json").read_text(encoding="utf8"))
        )
        if articles.empty:
            st.caption("No matching articles in this snapshot.")
            return
        news = articles[articles.code == code].sort_values(
            "published_utc", ascending=False
        )
        st.dataframe(
            news[["published_utc", "title", "publisher", "score", "url"]],
            width="stretch",
            hide_index=True,
            column_config={
                "url": st.column_config.LinkColumn("Source", display_text="Open"),
                "score": st.column_config.NumberColumn("Tone", format="%+.3f"),
                "title": st.column_config.TextColumn("Headline", width="large"),
            },
        )
    st.caption("Local research only · no trade execution")


main()
