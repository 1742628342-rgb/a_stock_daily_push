"""Markdown report builder for the daily A-share observation pool."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil

import pandas as pd
from sector_data_fetcher import get_latest_sector_concept, get_latest_sector_industry


BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
LATEST_NEWS_ANALYZED_PATH = OUTPUT_DIR / "latest_news_analyzed.csv"
LATEST_REPORT_PATH = OUTPUT_DIR / "latest_report.md"
CHINA_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")
NO_BUY_CONDITIONS = [
    "次日高开超过 5% 不追",
    "板块或指数明显走弱不买",
    "开盘冲高回落不买",
    "成交量不配合不买",
    "跌破关键均线不买",
]
FOCUS_SECTORS = [
    "半导体",
    "算力",
    "电力",
    "机器人",
    "新能源",
    "军工",
    "低空经济",
    "AI应用",
    "数据中心",
    "光模块",
]


def build_markdown_report(
    candidates: pd.DataFrame,
    raw_data_path: Path,
    candidates_path: Path,
) -> str:
    """Build a Markdown report from the selected observation pool."""
    generated_at = datetime.now(CHINA_TZ)
    report_date = generated_at.strftime("%Y-%m-%d")
    generated_time = generated_at.strftime("%Y-%m-%d %H:%M:%S")
    source_api = candidates.attrs.get("source_api", "AkShare")
    news_data = _load_news_data()

    lines = [
        "# A股短线观察池日报",
        "",
        f"- 日期：{report_date}",
        f"- 生成时间：{generated_time}",
        f"- 数据来源：AkShare `{source_api}`",
        f"- 原始行情文件：`{raw_data_path}`",
        f"- 候选池文件：`{candidates_path}`",
        f"- 新闻分析文件：`{LATEST_NEWS_ANALYZED_PATH}`",
        "- 说明：仅复盘，不交易。",
        "",
    ]

    lines.extend(_build_market_overview_section(candidates, news_data))
    lines.extend(_build_strong_sector_section(news_data))
    lines.extend(_build_sector_data_overview_section())
    lines.extend(_build_candidates_section(candidates))
    lines.extend(_build_sector_news_section(news_data))
    lines.extend(_build_leader_news_section(news_data))
    lines.extend(_build_news_summary_section(news_data))
    lines.extend(_build_today_conclusion_section(candidates, news_data))
    lines.extend(_build_no_buy_section())
    lines.extend(_build_risk_section())

    return "\n".join(lines)


def save_report(content: str, reports_dir: Path) -> Path:
    """Save report content to reports/daily_report_YYYY-MM-DD.md and latest copy."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    report_date = datetime.now(CHINA_TZ).strftime("%Y-%m-%d")
    report_path = reports_dir / f"daily_report_{report_date}.md"
    report_path.write_text(content, encoding="utf-8")
    shutil.copyfile(report_path, LATEST_REPORT_PATH)
    return report_path


def _build_candidates_section(candidates: pd.DataFrame) -> list[str]:
    """Build the observation-pool section with news fields."""
    lines = ["## 今日候选股票", ""]
    if candidates.empty:
        return lines + ["无", ""]

    lines.extend(
        [
            "| 代码 | 名称 | 最新价 | 涨跌幅 | 成交额 | 新闻分 | 新闻摘要 | 利空 | 利好 | 兑现风险 | 新闻风险 | 入选原因 | 明日观察条件 |",
            "| --- | --- | ---: | ---: | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for _, stock in candidates.iterrows():
        news_summary = str(stock.get("news_summary", "")).strip()
        if not news_summary or news_summary == "暂无匹配新闻":
            news_summary = "无"

        lines.append(
            f"| {_format_code(stock['代码'])} | {stock['名称']} | {stock['最新价']} | "
            f"{float(stock['涨跌幅']):.2f}% | {_format_amount(stock['成交额'])} | "
            f"{_format_int(stock.get('news_score', 0))} | {news_summary} | "
            f"{_yes_no(stock.get('has_negative_news', False))} | "
            f"{_yes_no(stock.get('has_positive_news', False))} | "
            f"{_yes_no(stock.get('has_good_news_cashout_risk', False))} | "
            f"{stock.get('news_risk', '无')} | "
            f"{stock['入选原因']} | {stock['明日观察条件']} |"
        )
    return lines + [""]


def _build_market_overview_section(candidates: pd.DataFrame, news_data: pd.DataFrame) -> list[str]:
    """Build a compact market overview from available local data."""
    candidate_count = len(candidates)
    positive_news = 0
    negative_news = 0
    if not news_data.empty and "影响方向" in news_data.columns:
        positive_news = int((news_data["影响方向"].astype(str) == "利好").sum())
        negative_news = int((news_data["影响方向"].astype(str) == "利空").sum())

    return [
        "## 今日市场概览",
        "",
        f"- 今日基础观察池候选数：{candidate_count}",
        f"- 已纳入新闻分析数量：{len(news_data)}",
        f"- 新闻偏利好数量：{positive_news}",
        f"- 新闻偏利空数量：{negative_news}",
        "- 市场判断：仅复盘。",
        "",
    ]


def _build_strong_sector_section(news_data: pd.DataFrame) -> list[str]:
    """Build a strong-sector section from positive news scores."""
    lines = ["## 强势板块", ""]
    sector_scores = _sector_score_summary(news_data)
    if not sector_scores:
        return lines + ["无", ""]

    lines.append("按新闻催化分排序的方向：")
    for item in sector_scores[:5]:
        lines.append(f"- {item}")
    lines.append("")
    return lines


def _build_sector_data_overview_section() -> list[str]:
    """Build a simple sector data overview without subjective judgment."""
    lines = ["## 板块数据概览", ""]
    try:
        industry = get_latest_sector_industry()
        concept = get_latest_sector_concept()
        update_time = _latest_fetch_time(industry, concept)

        lines.extend(
            [
                f"- 行业板块记录数：{len(industry)}",
                f"- 概念板块记录数：{len(concept)}",
                f"- 数据更新时间：{update_time}",
                f"- 数据获取状态：{_sector_data_status(industry, concept)}",
                "",
                "### 行业板块涨幅前 10",
                "",
            ]
        )
        lines.extend(_sector_table(industry, sort_by="change_pct"))
        lines.extend(["", "### 概念板块涨幅前 10", ""])
        lines.extend(_sector_table(concept, sort_by="change_pct"))
        lines.extend(["", "### 行业板块成交额前 10", ""])
        lines.extend(_sector_table(industry, sort_by="turnover"))
        lines.extend(["", "### 概念板块成交额前 10", ""])
        lines.extend(_sector_table(concept, sort_by="turnover"))
        lines.append("")
    except Exception as exc:
        lines.extend([f"板块数据失败：{exc}", ""])
    return lines


def _build_sector_news_section(news_data: pd.DataFrame) -> list[str]:
    """Build the focus-sector news section."""
    lines = ["## 今日重点板块新闻", ""]
    if news_data.empty:
        return lines + ["无", ""]

    for sector in FOCUS_SECTORS:
        lines.extend([f"### {sector}", ""])
        sector_news = news_data[news_data["related_sector"].astype(str).str.strip() == sector].head(3)
        if sector_news.empty:
            lines.extend(["无", ""])
            continue
        for _, item in sector_news.iterrows():
            lines.extend(
                [
                    f"- 板块名称：{sector}",
                    f"  - 新闻标题：{item.get('title', '')}",
                    f"  - 来源：{item.get('source', '-')}",
                    f"  - 发布时间：{item.get('publish_time', '-')}",
                    f"  - 影响方向：{item.get('影响方向', '不确定')}",
                    f"  - 影响强度：{_display_strength(item.get('影响强度', '无'))}",
                    f"  - 新闻评分：{item.get('news_score', 0)}",
                    f"  - 短线影响：{item.get('短线有效期', '不确定')}",
                    f"  - 风险提示：{item.get('风险提示', '无')}",
                ]
            )
        lines.append("")
    return lines


def _build_leader_news_section(news_data: pd.DataFrame) -> list[str]:
    """Build the leading-company news section."""
    lines = ["## 龙头公司新闻", ""]
    if news_data.empty:
        return lines + ["无", ""]

    stock_news = news_data[news_data["related_stock"].astype(str).str.strip() != ""].copy()
    if stock_news.empty:
        return lines + ["无", ""]

    for stock_name, group in stock_news.groupby("related_stock", sort=False):
        lines.extend([f"### {stock_name}", ""])
        for _, item in group.head(2).iterrows():
            direction = str(item.get("影响方向", "不确定"))
            score = _to_float(item.get("news_score", 0))
            needs_confirm = "是" if direction in {"利好", "利空", "不确定"} else "否"
            affects_pool = "是" if score != 0 else "否"
            lines.extend(
                [
                    f"- 股票名称：{stock_name}",
                    f"  - 新闻标题：{item.get('title', '')}",
                    f"  - 新闻类型：{item.get('新闻类型', '不确定')}",
                    f"  - 影响方向：{direction}",
                    f"  - 新闻评分：{item.get('news_score', 0)}",
                    f"  - 是否影响观察池：{affects_pool}",
                    f"  - 是否需要人工确认：{needs_confirm}",
                    f"  - 风险提示：{item.get('风险提示', '无')}",
                ]
            )
        lines.append("")
    return lines


def _build_news_summary_section(news_data: pd.DataFrame) -> list[str]:
    """Build the news summary section."""
    lines = ["## 新闻总结", ""]
    if news_data.empty:
        return lines + ["无", ""]

    positive = news_data[news_data["影响方向"].astype(str) == "利好"]
    negative = news_data[news_data["影响方向"].astype(str) == "利空"]
    sector_scores = _sector_score_summary(news_data)
    risk_directions = _risk_directions(news_data)
    has_cashout = news_data["是否存在利好兑现风险"].astype(str).str.contains("兑现|追高", na=False).any()
    has_major_negative = _has_major_negative(news_data)

    lines.extend(
        [
            f"1. 今日新闻偏利好的板块：{_join_or_none(_unique_non_empty(positive.get('related_sector', pd.Series(dtype=str)).tolist()))}",
            f"2. 今日新闻偏利空的板块：{_join_or_none(_unique_non_empty(negative.get('related_sector', pd.Series(dtype=str)).tolist()))}",
            f"3. 新闻催化最强的 3 个方向：{_join_or_none(sector_scores[:3])}",
            f"4. 需要回避的风险方向：{_join_or_none(risk_directions)}",
            "5. 明日观察重点：看成交延续。",
            f"6. 是否存在利好兑现风险：{'是' if has_cashout else '否'}",
            f"7. 是否存在重大利空风险：{'是' if has_major_negative else '否'}",
            "",
        ]
    )
    return lines


def _build_today_conclusion_section(candidates: pd.DataFrame, news_data: pd.DataFrame) -> list[str]:
    """Build the required non-trading daily conclusion."""
    has_major_negative = _has_major_negative(news_data) if not news_data.empty else False
    has_cashout = False
    if not news_data.empty and "是否存在利好兑现风险" in news_data.columns:
        has_cashout = news_data["是否存在利好兑现风险"].astype(str).str.contains("兑现|追高", na=False).any()

    if candidates.empty or has_major_negative:
        conclusion = "不建议开仓"
    elif has_cashout:
        conclusion = "谨慎观察"
    else:
        conclusion = "适合观察"

    return [
        "## 今日结论",
        "",
        f"今日结论：{conclusion}。",
        "说明：仅复盘。",
        "",
    ]


def _build_no_buy_section() -> list[str]:
    """Build the no-buy condition section."""
    lines = ["## 不买条件", ""]
    for condition in NO_BUY_CONDITIONS:
        lines.append(f"- {condition}")
    return lines + [""]


def _build_risk_section() -> list[str]:
    """Build the mandatory bottom risk section."""
    return [
        "## 风险提示",
        "",
        "- 新闻仅作加减分。",
        "- 新闻不能单独决策。",
        "- 利好可能已反映。",
        "- 高开过多不追。",
        "- 市场退潮不买。",
        "- 不自动下单。",
        "- 不输出必涨、稳赚、满仓、梭哈等结论。",
        "- 仅个人复盘，不构成建议。",
        "",
    ]


def _load_news_data() -> pd.DataFrame:
    """Load latest analyzed news safely for reporting."""
    try:
        if not LATEST_NEWS_ANALYZED_PATH.exists():
            return pd.DataFrame()
        news_data = pd.read_csv(LATEST_NEWS_ANALYZED_PATH, dtype=str).fillna("")
        required = {"title", "related_sector", "related_stock", "影响方向", "影响强度", "news_score"}
        if news_data.empty or not required.issubset(news_data.columns):
            return pd.DataFrame()
        return news_data
    except Exception as exc:
        print(f"Report news module failed: {exc}")
        return pd.DataFrame()


def _sector_score_summary(news_data: pd.DataFrame) -> list[str]:
    """Return sectors sorted by total positive score."""
    if news_data.empty:
        return []
    data = news_data.copy()
    data["score_value"] = pd.to_numeric(data["news_score"], errors="coerce").fillna(0)
    data = data[data["related_sector"].astype(str).str.strip() != ""]
    if data.empty:
        return []
    grouped = data.groupby("related_sector")["score_value"].sum().sort_values(ascending=False)
    return [f"{sector}({score:.0f})" for sector, score in grouped.items() if score > 0]


def _sector_table(data: pd.DataFrame, sort_by: str) -> list[str]:
    """Build a compact sector ranking table."""
    if data.empty:
        return ["无"]
    table_data = data.copy()
    table_data[sort_by] = pd.to_numeric(table_data[sort_by], errors="coerce")
    table_data = table_data.sort_values(sort_by, ascending=False, na_position="last").head(10)
    if table_data.empty:
        return ["无"]

    lines = [
        "| 板块代码 | 板块名称 | 涨跌幅 | 成交额 | 资金净流入 | 成交量 | 数据源 |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for _, row in table_data.iterrows():
        lines.append(
            f"| {row.get('sector_code', '')} | {row.get('sector_name', '')} | "
            f"{_format_optional_percent(row.get('change_pct', ''))} | "
            f"{_format_optional_amount(row.get('turnover', ''))} | "
            f"{_format_optional_amount(row.get('net_inflow', ''))} | "
            f"{_format_optional_number(row.get('volume', ''))} | {row.get('data_source', '')} |"
        )
    return lines


def _latest_fetch_time(*frames: pd.DataFrame) -> str:
    """Return the latest fetch_time across sector data frames."""
    times: list[str] = []
    for frame in frames:
        if not frame.empty and "fetch_time" in frame.columns:
            times.extend(frame["fetch_time"].dropna().astype(str).tolist())
    return max(times) if times else "无"


def _sector_data_status(industry: pd.DataFrame, concept: pd.DataFrame) -> str:
    """Return sector data status text."""
    if industry.empty and concept.empty:
        return "行业和概念板块数据均缺失"
    if industry.empty:
        return "行业板块数据缺失，概念板块数据可用"
    if concept.empty:
        return "概念板块数据缺失，行业板块数据可用"
    return "行业和概念板块数据已生成"


def _risk_directions(news_data: pd.DataFrame) -> list[str]:
    """Return risk sectors or stocks from negative news."""
    negative = news_data[news_data["影响方向"].astype(str) == "利空"]
    values: list[str] = []
    for _, row in negative.iterrows():
        values.append(str(row.get("related_sector", "") or row.get("related_stock", "")).strip())
    return _unique_non_empty(values)


def _has_major_negative(news_data: pd.DataFrame) -> bool:
    """Detect major negative news in the report data."""
    negative_types = {"监管", "事故", "制裁"}
    score = pd.to_numeric(news_data["news_score"], errors="coerce").fillna(0)
    news_type = news_data.get("新闻类型", "").astype(str)
    return bool(((score <= -20) | news_type.isin(negative_types)).any())


def _format_code(value: object) -> str:
    """Keep stock codes readable even when data sources return numbers."""
    text = str(value).strip()
    if text.lower().startswith(("sh", "sz", "bj")):
        text = text[2:]
    if text.endswith(".0"):
        text = text[:-2]
    return text.zfill(6) if text.isdigit() else text


def _format_amount(value: object) -> str:
    """Format amount in CNY hundred-million units."""
    amount = float(value)
    return f"{amount / 100_000_000:.2f} 亿"


def _format_int(value: object) -> str:
    """Format a numeric value as integer text."""
    return f"{_to_float(value):.0f}"


def _format_optional_percent(value: object) -> str:
    """Format optional percentage values."""
    number = _to_float(value)
    return "-" if pd.isna(number) else f"{number:.2f}%"


def _format_optional_amount(value: object) -> str:
    """Format optional amount values in yuan as hundred-million yuan."""
    number = _to_float(value)
    return "-" if pd.isna(number) else f"{number / 100_000_000:.2f} 亿"


def _format_optional_number(value: object) -> str:
    """Format optional numeric values."""
    number = _to_float(value)
    return "-" if pd.isna(number) else f"{number:,.0f}"


def _display_strength(value: object) -> str:
    """Map internal strength labels to report labels."""
    text = str(value)
    if text == "强":
        return "高"
    if text == "中":
        return "中"
    if text == "弱":
        return "低"
    return "低"


def _yes_no(value: object) -> str:
    """Format boolean-like values as yes/no text."""
    return "是" if str(value).lower() in {"true", "1", "yes", "是"} else "否"


def _to_float(value: object) -> float:
    """Parse numeric values safely."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


def _unique_non_empty(values: list[object]) -> list[str]:
    """Return unique non-empty values in original order."""
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value).strip()
        if text and text not in seen:
            result.append(text)
            seen.add(text)
    return result


def _join_or_none(values: list[str]) -> str:
    """Join values or return a fallback."""
    return "、".join(values) if values else "无"
