"""Observation pool selector for the daily short-term report.

The rules here create an observation pool only. News scores are capped support
signals and must not be used as direct buy decisions.
"""

from pathlib import Path

import pandas as pd


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_NEWS_PATH = BASE_DIR / "output" / "latest_news_analyzed.csv"
MIN_AMOUNT = 500_000_000
MIN_CHANGE_PERCENT = 2
MAX_CHANGE_PERCENT = 8
MAX_CANDIDATES = 5
DAILY_CANDIDATES_FILE = "daily_candidates.csv"
LATEST_CANDIDATES_FILE = "latest_candidates.csv"
STOCK_NEWS_LIMIT = 15
SECTOR_NEWS_LIMIT = 10
NEWS_TOTAL_LIMIT = 15
BASE_SCORE = 100
REPORT_COLUMNS = [
    "代码",
    "名称",
    "最新价",
    "涨跌幅",
    "成交额",
    "成交量",
    "换手率",
    "composite_score",
    "news_score",
    "news_summary",
    "news_risk",
    "has_negative_news",
    "has_positive_news",
    "has_good_news_cashout_risk",
    "入选原因",
    "明日观察条件",
    "不买条件",
]
NO_BUY_CONDITIONS = [
    "次日高开超过 5% 不追",
    "板块或指数明显走弱不买",
    "开盘冲高回落不买",
    "成交量不配合不买",
    "跌破关键均线不买",
]
SECTOR_COLUMNS = ["所属板块", "板块", "行业", "概念"]


def select_observation_pool(market_data: pd.DataFrame) -> pd.DataFrame:
    """Select up to five candidates using market rules plus capped news scoring."""
    data = market_data.copy()
    data["名称"] = data["名称"].astype(str)
    data["涨跌幅"] = pd.to_numeric(data["涨跌幅"], errors="coerce")
    data["成交额"] = pd.to_numeric(data["成交额"], errors="coerce")
    data["成交量"] = pd.to_numeric(data["成交量"], errors="coerce")
    data["换手率"] = pd.to_numeric(data["换手率"], errors="coerce")

    filtered = data[
        ~data["名称"].str.contains("ST", case=False, na=False)
        & ~data["名称"].str.contains("退", na=False)
        & (data["成交额"] >= MIN_AMOUNT)
        & (data["涨跌幅"] >= MIN_CHANGE_PERCENT)
        & (data["涨跌幅"] <= MAX_CHANGE_PERCENT)
    ].copy()

    if filtered.empty:
        candidates = pd.DataFrame(columns=REPORT_COLUMNS)
        candidates.attrs = market_data.attrs.copy()
        return candidates

    filtered = filtered.sort_values(by="成交额", ascending=False).head(MAX_CANDIDATES)
    filtered["代码"] = filtered["代码"].apply(_normalize_stock_code)

    news_data = _load_news_data(DEFAULT_NEWS_PATH)
    filtered = _merge_news_scores(filtered, news_data)
    filtered["composite_score"] = BASE_SCORE + filtered["news_score"]
    filtered = filtered.sort_values(by=["composite_score", "成交额"], ascending=[False, False])

    filtered["入选原因"] = filtered.apply(_build_reason, axis=1)
    filtered["明日观察条件"] = filtered.apply(_build_watch_condition, axis=1)
    filtered["不买条件"] = "；".join(NO_BUY_CONDITIONS)

    candidates = filtered.loc[:, REPORT_COLUMNS]
    candidates.attrs = market_data.attrs.copy()
    return candidates


def save_daily_candidates(candidates: pd.DataFrame, output_dir: Path) -> Path:
    """Save selected candidates to daily and latest CSV files."""
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / DAILY_CANDIDATES_FILE
    latest_path = output_dir / LATEST_CANDIDATES_FILE
    candidates.to_csv(output_path, index=False, encoding="utf-8-sig")
    candidates.to_csv(latest_path, index=False, encoding="utf-8-sig")
    return output_path


def _load_news_data(news_path: Path) -> pd.DataFrame:
    """Load latest analyzed news safely."""
    try:
        if not news_path.exists():
            print(f"News score merge skipped: {news_path} does not exist.")
            return pd.DataFrame()
        news_data = pd.read_csv(news_path, dtype=str).fillna("")
        if news_data.empty:
            print("News score merge skipped: latest_news_analyzed.csv is empty.")
            return pd.DataFrame()
        required_columns = {"news_id", "title", "related_stock", "related_sector", "news_score"}
        missing_columns = required_columns - set(news_data.columns)
        if missing_columns:
            print(f"News score merge skipped: missing columns {sorted(missing_columns)}.")
            return pd.DataFrame()
        print(f"News score merge loaded: {len(news_data)} analyzed news rows.")
        return news_data
    except Exception as exc:
        print(f"News score merge skipped due to error: {exc}")
        return pd.DataFrame()


def _merge_news_scores(candidates: pd.DataFrame, news_data: pd.DataFrame) -> pd.DataFrame:
    """Merge capped news score fields into candidate rows."""
    candidates = candidates.copy()
    default_values = {
        "news_score": 0,
        "news_summary": "无",
        "news_risk": "无",
        "has_negative_news": False,
        "has_positive_news": False,
        "has_good_news_cashout_risk": False,
    }

    if news_data.empty:
        for column, value in default_values.items():
            candidates[column] = value
        return candidates

    sector_column = _find_sector_column(candidates)
    if not sector_column:
        print("News score merge note: candidate data has no sector column; sector news score is 0.")

    rows: list[dict[str, object]] = []
    try:
        for _, candidate in candidates.iterrows():
            news_result = _score_candidate_news(candidate, news_data, sector_column)
            row = candidate.to_dict()
            row.update(news_result)
            rows.append(row)
        print("News score merge succeeded.")
        return pd.DataFrame(rows)
    except Exception as exc:
        print(f"News score merge failed; using zero news score: {exc}")
        for column, value in default_values.items():
            candidates[column] = value
        return candidates


def _score_candidate_news(
    candidate: pd.Series,
    news_data: pd.DataFrame,
    sector_column: str | None,
) -> dict[str, object]:
    """Calculate capped news score for one candidate."""
    stock_name = str(candidate.get("名称", "")).strip()
    sector_name = str(candidate.get(sector_column, "")).strip() if sector_column else ""

    stock_news = news_data[news_data["related_stock"].astype(str).str.strip() == stock_name].copy()
    sector_news = pd.DataFrame()
    if sector_name:
        sector_news = news_data[news_data["related_sector"].astype(str).str.strip() == sector_name].copy()

    stock_news = _deduplicate_news(stock_news)
    sector_news = _deduplicate_news(sector_news)

    stock_score = _cap_score(_sum_effective_news_score(stock_news), -STOCK_NEWS_LIMIT, STOCK_NEWS_LIMIT)
    sector_score = _cap_score(_sum_effective_news_score(sector_news) * 0.5, -SECTOR_NEWS_LIMIT, SECTOR_NEWS_LIMIT)
    total_news_score = _cap_score(stock_score + sector_score, -NEWS_TOTAL_LIMIT, NEWS_TOTAL_LIMIT)

    matched_news = pd.concat([stock_news, sector_news], ignore_index=True)
    has_negative_news = _has_direction(matched_news, "利空")
    has_positive_news = _has_direction(matched_news, "利好")
    has_cashout_risk = _has_cashout_risk(matched_news)
    has_major_negative_news = _has_major_negative_news(matched_news)

    if has_major_negative_news:
        total_news_score = min(total_news_score, -NEWS_TOTAL_LIMIT)

    return {
        "news_score": int(round(total_news_score)),
        "news_summary": _build_news_summary(matched_news),
        "news_risk": _build_news_risk(has_major_negative_news, has_negative_news, has_cashout_risk),
        "has_negative_news": bool(has_negative_news),
        "has_positive_news": bool(has_positive_news),
        "has_good_news_cashout_risk": bool(has_cashout_risk),
    }


def _sum_effective_news_score(news_rows: pd.DataFrame) -> float:
    """Sum scores for actionable news only."""
    if news_rows.empty:
        return 0

    total_score = 0.0
    for _, row in news_rows.iterrows():
        direction = str(row.get("影响方向", "")).strip()
        news_type = str(row.get("新闻类型", "")).strip()
        basis = str(row.get("判断依据", "")).strip()
        if direction in {"不确定", "中性"}:
            continue
        if news_type in {"普通新闻", "不确定"} and "重复旧闻" in basis:
            continue
        total_score += _to_float(row.get("news_score", 0))
    return total_score


def _deduplicate_news(news_rows: pd.DataFrame) -> pd.DataFrame:
    """Remove duplicate news by ID, source-title, stock-title, and title."""
    if news_rows.empty:
        return news_rows
    rows = news_rows.copy()
    rows["news_id"] = rows["news_id"].astype(str)
    rows["title"] = rows["title"].astype(str)
    if "source" not in rows.columns:
        rows["source"] = ""
    if "related_stock" not in rows.columns:
        rows["related_stock"] = ""
    rows["source"] = rows["source"].astype(str)
    rows["related_stock"] = rows["related_stock"].astype(str)
    rows = rows.drop_duplicates(subset=["news_id"])
    rows = rows.drop_duplicates(subset=["title"])
    rows = rows.drop_duplicates(subset=["source", "title"])
    rows = rows.drop_duplicates(subset=["related_stock", "title"])
    return rows


def _build_reason(stock: pd.Series) -> str:
    """Build a plain observation reason without buy advice."""
    reason = f"涨幅 {stock['涨跌幅']:.2f}%，成交额 {stock['成交额'] / 100_000_000:.2f} 亿。"
    if bool(stock.get("has_negative_news", False)):
        reason += " 利空，仅观察。"
    elif bool(stock.get("has_good_news_cashout_risk", False)):
        reason += " 兑现风险。"
    elif bool(stock.get("has_positive_news", False)):
        reason += " 有利好。"
    return reason


def _build_watch_condition(stock: pd.Series) -> str:
    """Build tomorrow watch condition without buy advice."""
    condition = "看涨幅、成交额、换手。"
    if bool(stock.get("has_negative_news", False)):
        condition += " 利空发酵则仅观察。"
    if bool(stock.get("has_good_news_cashout_risk", False)):
        condition += " 高开回落则谨慎。"
    return condition


def _build_news_summary(news_rows: pd.DataFrame) -> str:
    """Build a short news summary capped at 80 Chinese characters."""
    if news_rows.empty:
        return "无"
    summaries: list[str] = []
    for _, row in news_rows.head(3).iterrows():
        title = str(row.get("title", "")).strip()
        direction = str(row.get("影响方向", "")).strip()
        if title:
            summaries.append(f"{direction}:{title}" if direction else title)
    summary = "；".join(summaries) if summaries else "无"
    return summary[:80]


def _build_news_risk(
    has_major_negative_news: bool,
    has_negative_news: bool,
    has_cashout_risk: bool,
) -> str:
    """Build news risk warning."""
    risks: list[str] = []
    if has_major_negative_news:
        risks.append("重大利空")
    elif has_negative_news:
        risks.append("利空")
    if has_cashout_risk:
        risks.append("兑现风险")
    return "；".join(risks) if risks else "无"


def _has_direction(news_rows: pd.DataFrame, direction: str) -> bool:
    """Return whether news rows contain a direction."""
    if news_rows.empty or "影响方向" not in news_rows.columns:
        return False
    return news_rows["影响方向"].astype(str).str.strip().eq(direction).any()


def _has_cashout_risk(news_rows: pd.DataFrame) -> bool:
    """Return whether positive-news cashout risk is present."""
    if news_rows.empty or "是否存在利好兑现风险" not in news_rows.columns:
        return False
    return news_rows["是否存在利好兑现风险"].astype(str).str.contains("兑现|追高", na=False).any()


def _has_major_negative_news(news_rows: pd.DataFrame) -> bool:
    """Return whether major negative news exists."""
    if news_rows.empty:
        return False
    negative_types = {"监管", "事故", "制裁"}
    negative_scores = pd.to_numeric(news_rows.get("news_score", 0), errors="coerce").fillna(0)
    negative_direction = _optional_text_series(news_rows, "影响方向").str.strip().eq("利空")
    negative_type = _optional_text_series(news_rows, "新闻类型").str.strip().isin(negative_types)
    return bool(((negative_direction & negative_type) | (negative_scores <= -20)).any())


def _optional_text_series(data: pd.DataFrame, column: str) -> pd.Series:
    """Return a text series for optional columns."""
    if column in data.columns:
        return data[column].astype(str)
    return pd.Series([""] * len(data), index=data.index, dtype=str)


def _find_sector_column(data: pd.DataFrame) -> str | None:
    """Find a sector-like column when the market data source provides one."""
    for column in SECTOR_COLUMNS:
        if column in data.columns:
            return column
    return None


def _cap_score(value: float, lower: float, upper: float) -> float:
    """Limit score within lower and upper bounds."""
    return max(lower, min(upper, value))


def _to_float(value: object) -> float:
    """Parse numeric values safely."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _normalize_stock_code(value: object) -> str:
    """Normalize common AkShare code formats to a six-digit stock code."""
    code = str(value).strip()
    if code.lower().startswith(("sh", "sz", "bj")):
        code = code[2:]
    if code.endswith(".0"):
        code = code[:-2]
    return code.zfill(6) if code.isdigit() else code
