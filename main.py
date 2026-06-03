"""Entry point for the A-share daily observation pool report.

The daily pipeline fetches market data, fetches and analyzes news, merges news
scores into the observation pool, saves local files, and optionally pushes the
Markdown report through PushPlus. It does not contain automatic trading, order
placement, or buy advice.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil

from data_fetcher import fetch_a_stock_market_data, save_raw_market_data
from push import push_markdown, push_report
from report import build_markdown_report, save_report
from sector_data_fetcher import (
    fetch_concept_sector_data,
    fetch_industry_sector_data,
    fetch_sector_components,
    save_sector_data,
)
from selector import save_daily_candidates, select_observation_pool


BASE_DIR = Path(__file__).resolve().parent
REPORTS_DIR = BASE_DIR / "reports"
OUTPUT_DIR = BASE_DIR / "output"
CHINA_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")


def ensure_directories() -> None:
    """Create local output folders required by the project."""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def main() -> None:
    """Run the complete daily report pipeline."""
    ensure_directories()
    run_date = datetime.now(CHINA_TZ).strftime("%Y-%m-%d")

    log_step("数据获取开始")
    try:
        market_data = fetch_a_stock_market_data()
        raw_data_path = save_raw_market_data(market_data, OUTPUT_DIR)
        dated_raw_path = copy_to_dated_file(raw_data_path, f"raw_market_data_{run_date}.csv")
        log_step(f"数据获取完成：{len(market_data)} 行，已保存 {dated_raw_path}")
    except Exception as exc:
        log_error("数据获取失败", exc)
        error_content = build_error_report(exc)
        error_report_path = save_report(error_content, REPORTS_DIR)
        log_step(f"错误报告生成完成：{error_report_path}")
        log_step("PushPlus 推送开始：错误报告")
        push_ok = push_markdown(title=f"A股短线观察池报告生成失败 - {run_date}", content=error_content)
        log_step(f"PushPlus 推送完成：{'成功' if push_ok else '失败或跳过'}")
        raise SystemExit(1) from exc

    sector_status = run_sector_pipeline(run_date)

    news_status = run_news_pipeline(run_date)

    log_step("观察池筛选开始")
    log_step("新闻分合并开始")
    try:
        candidates = select_observation_pool(market_data)
        log_step("新闻分合并完成")
        log_step(f"观察池筛选完成：{len(candidates)} 只候选")
    except Exception as exc:
        log_error("观察池筛选或新闻分合并失败", exc)
        raise SystemExit(1) from exc

    try:
        candidates_path = save_daily_candidates(candidates, OUTPUT_DIR)
        dated_candidates_path = copy_to_dated_file(candidates_path, f"daily_candidates_{run_date}.csv")
        log_step(f"候选股 CSV 保存完成：{dated_candidates_path}")
    except Exception as exc:
        log_error("候选股 CSV 保存失败", exc)
        raise SystemExit(1) from exc

    log_step("报告生成开始")
    try:
        report_content = build_markdown_report(candidates, raw_data_path, candidates_path)
        if not sector_status["ok"]:
            report_content += build_sector_failure_note(sector_status["errors"])
        if not news_status["ok"]:
            report_content += build_news_failure_note(news_status["errors"])
        report_path = save_report(report_content, REPORTS_DIR)
        log_step(f"报告生成完成：{report_path}")
    except Exception as exc:
        log_error("报告生成失败", exc)
        raise SystemExit(1) from exc

    log_step("PushPlus 推送开始")
    try:
        push_ok = push_report(report_path, title=f"A股短线观察池报告 - {run_date}")
        log_step(f"PushPlus 推送完成：{'成功' if push_ok else '失败或跳过'}")
    except Exception as exc:
        log_error("PushPlus 推送异常，本地文件已保存", exc)

    log_step(f"Raw market data saved: {raw_data_path}")
    log_step(f"Daily candidates saved: {candidates_path}")
    log_step(f"Report generated: {report_path}")


def run_news_pipeline(run_date: str) -> dict[str, object]:
    """Fetch and analyze news; failures do not stop the main report."""
    raw_news: list[dict[str, str]] = []
    errors: list[str] = []

    log_step("新闻获取开始")
    try:
        from news_config import FOCUS_SECTORS, get_all_leader_names
        from news_fetcher import fetch_sector_news, fetch_stock_news, save_raw_news

        raw_news = fetch_sector_news(FOCUS_SECTORS)
        raw_news.extend(fetch_stock_news(get_all_leader_names()))
        raw_news_path = save_raw_news(raw_news, run_date)
        log_step(f"新闻获取完成：{len(raw_news)} 条，已保存 {raw_news_path}")
    except Exception as exc:
        message = f"新闻获取失败：{exc}"
        errors.append(message)
        log_error("新闻获取失败，继续生成基础观察池", exc)
        try_save_empty_news(run_date)

    log_step("新闻分析开始")
    try:
        from news_analyzer import analyze_news, save_analyzed_news

        analyzed_news = analyze_news(raw_news)
        analyzed_news_path = save_analyzed_news(analyzed_news, run_date)
        log_step(f"新闻分析完成：{len(analyzed_news)} 条，已保存 {analyzed_news_path}")
    except Exception as exc:
        message = f"新闻分析失败：{exc}"
        errors.append(message)
        log_error("新闻分析失败，候选股新闻分将默认为 0", exc)
        try_save_empty_analyzed_news(run_date)

    return {"ok": not errors, "errors": errors}


def run_sector_pipeline(run_date: str) -> dict[str, object]:
    """Fetch and save sector datasets; failures do not stop the main report."""
    errors: list[str] = []

    log_step("开始获取行业板块数据")
    try:
        industry_data = fetch_industry_sector_data()
        log_step(f"行业板块数据获取完成，记录数量：{len(industry_data)}")
    except Exception as exc:
        industry_data = empty_dataframe()
        errors.append(f"行业板块数据失败：{exc}")
        log_error("行业板块数据失败，继续后续流程", exc)

    log_step("开始获取概念板块数据")
    try:
        concept_data = fetch_concept_sector_data()
        log_step(f"概念板块数据获取完成，记录数量：{len(concept_data)}")
    except Exception as exc:
        concept_data = empty_dataframe()
        errors.append(f"概念板块数据失败：{exc}")
        log_error("概念板块数据失败，继续后续流程", exc)

    log_step("开始获取板块成分股数据")
    try:
        components_data = fetch_sector_components(industry_data, concept_data)
        log_step(f"板块成分股获取完成，记录数量：{len(components_data)}")
    except Exception as exc:
        components_data = empty_dataframe()
        errors.append(f"板块成分股数据失败：{exc}")
        log_error("板块成分股数据失败，继续后续流程", exc)

    try:
        sector_paths = save_sector_data(industry_data, concept_data, components_data, OUTPUT_DIR, run_date)
        log_step(f"板块数据文件保存完成：{sector_paths}")
    except Exception as exc:
        errors.append(f"板块数据文件保存失败：{exc}")
        log_error("板块数据文件保存失败，继续后续流程", exc)

    return {"ok": not errors, "errors": errors}


def try_save_empty_news(run_date: str) -> None:
    """Try to save empty raw-news files so downstream steps have stable paths."""
    try:
        from news_fetcher import save_raw_news

        save_raw_news([], run_date)
    except Exception as exc:
        log_error("空新闻原始文件保存失败", exc)


def try_save_empty_analyzed_news(run_date: str) -> None:
    """Try to save empty analyzed-news files so downstream steps have stable paths."""
    try:
        from news_analyzer import save_analyzed_news

        save_analyzed_news([], run_date)
    except Exception as exc:
        log_error("空新闻分析文件保存失败", exc)


def copy_to_dated_file(source_path: Path, file_name: str) -> Path:
    """Copy an output file to a dated filename in output/."""
    target_path = OUTPUT_DIR / file_name
    shutil.copyfile(source_path, target_path)
    return target_path


def build_error_report(error: Exception) -> str:
    """Build a Markdown error report that can also be pushed."""
    generated_at = datetime.now(CHINA_TZ).strftime("%Y-%m-%d %H:%M:%S")
    return "\n".join(
        [
            "# A股短线观察池日报生成失败",
            "",
            f"- 生成时间：{generated_at}",
            "- 失败环节：行情数据获取",
            f"- 错误信息：{error}",
            "",
            "## 处理建议",
            "",
            "- 检查 AkShare 数据源是否可访问",
            "- 检查 GitHub Actions 或本地网络连接",
            "- 检查代理设置",
            "",
            "## 风险提示",
            "",
            "本消息仅用于系统运行状态提醒，不构成投资建议，不包含任何自动交易功能。",
            "",
        ]
    )


def build_news_failure_note(errors: list[str]) -> str:
    """Append a short note when the news module failed."""
    if not errors:
        return ""
    lines = [
        "",
        "## 新闻模块异常说明",
        "",
        "今日暂无有效新闻数据或新闻模块获取失败，观察池已按行情基础规则生成。",
    ]
    for error in errors:
        lines.append(f"- {error}")
    lines.append("")
    return "\n".join(lines)


def build_sector_failure_note(errors: list[str]) -> str:
    """Append a short note when sector data failed."""
    if not errors:
        return ""
    lines = [
        "",
        "## 板块数据异常说明",
        "",
        "部分板块数据缺失，观察池基础报告和推送流程已继续执行。",
    ]
    for error in errors:
        lines.append(f"- {error}")
    lines.append("")
    return "\n".join(lines)


def empty_dataframe():
    """Return an empty DataFrame without importing pandas at module import time."""
    import pandas as pd

    return pd.DataFrame()


def log_step(message: str) -> None:
    """Print a timestamped pipeline log message."""
    timestamp = datetime.now(CHINA_TZ).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] {message}")


def log_error(message: str, error: Exception) -> None:
    """Print a timestamped error log message."""
    log_step(f"{message}。异常原因：{type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
