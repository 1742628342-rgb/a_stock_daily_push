"""Real AkShare news fetcher for the optional news module.

The fetcher uses only public AkShare interfaces. It avoids login-only sites,
keeps request frequency low, and fails closed by returning an empty list when
all data sources are unavailable.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import csv
import hashlib
import re
import shutil
import time

import akshare as ak
import pandas as pd


OUTPUT_DIR = Path(__file__).resolve().parent / "output"
NEWS_FIELDNAMES = [
    "news_id",
    "title",
    "summary",
    "source",
    "publish_time",
    "url",
    "related_sector",
    "related_stock",
    "fetch_time",
]
MAX_SECTOR_NEWS = 5
MAX_STOCK_NEWS = 3
REQUEST_SLEEP_SECONDS = 0.5
RECENT_DAYS = 3
CHINA_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")


def fetch_sector_news(sectors: list[str]) -> list[dict[str, str]]:
    """Fetch recent sector-related financial news from AkShare."""
    fetch_time = _now_text()
    selected_sectors = _select_strong_sectors(sectors)
    try:
        finance_news = _fetch_finance_news()
    except Exception as exc:
        print(f"fetch_sector_news failed: {exc}")
        return []

    news_list: list[dict[str, str]] = []
    seen_titles: set[str] = set()
    for sector in selected_sectors:
        sector_count = 0
        for row in finance_news:
            if sector_count >= MAX_SECTOR_NEWS:
                break
            text = f"{row.get('title', '')} {row.get('summary', '')}"
            if sector not in text:
                continue
            if not _is_recent(row.get("publish_time", "")):
                continue

            title = row.get("title", "").strip()
            if not title or title in seen_titles:
                continue
            seen_titles.add(title)
            news_list.append(
                _build_news_item(
                    title=title,
                    summary=row.get("summary", ""),
                    source=row.get("source", "AkShare财经新闻"),
                    publish_time=row.get("publish_time", ""),
                    url=row.get("url", ""),
                    related_sector=sector,
                    related_stock="",
                    fetch_time=fetch_time,
                )
            )
            sector_count += 1

    return _deduplicate_news(news_list)


def fetch_stock_news(stock_names: list[str]) -> list[dict[str, str]]:
    """Fetch recent stock news and announcements for configured leading names."""
    fetch_time = _now_text()
    code_map = _load_stock_code_map()
    news_list: list[dict[str, str]] = []

    for stock_name in stock_names:
        try:
            stock_code = code_map.get(stock_name)
            if not stock_code:
                print(f"fetch_stock_news skipped: code not found for {stock_name}")
                continue

            stock_items = _fetch_one_stock_news(stock_name, stock_code, fetch_time)
            if not stock_items:
                stock_items = _fetch_one_stock_notice(stock_name, stock_code, fetch_time)

            news_list.extend(stock_items[:MAX_STOCK_NEWS])
            time.sleep(REQUEST_SLEEP_SECONDS)
        except Exception as exc:
            print(f"fetch_stock_news failed for {stock_name}: {exc}")
            continue

    return _deduplicate_news(news_list)


def save_raw_news(news_list: list[dict[str, str]], date: str) -> Path:
    """Save raw news to output/news_raw_YYYY-MM-DD.csv and latest snapshot."""
    output_path = OUTPUT_DIR / f"news_raw_{date}.csv"
    latest_path = OUTPUT_DIR / "latest_news_raw.csv"
    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        _write_csv(output_path, news_list)
        shutil.copyfile(output_path, latest_path)
    except Exception as exc:
        print(f"save_raw_news failed: {exc}")
    return output_path


def _fetch_finance_news() -> list[dict[str, str]]:
    """Try financial-news style interfaces in priority order."""
    errors: list[str] = []
    for source_name, fetch_func in (
        ("stock_news_main_cx", _fetch_caixin_news),
        ("stock_js_weibo_report", _fetch_jin10_weibo_report),
    ):
        try:
            items = fetch_func()
            if items:
                return items
            errors.append(f"{source_name}: empty result")
        except Exception as exc:
            errors.append(f"{source_name}: {exc}")
        time.sleep(REQUEST_SLEEP_SECONDS)

    raise RuntimeError("财经新闻接口均不可用：" + " | ".join(errors))


def _fetch_caixin_news() -> list[dict[str, str]]:
    """Fetch general financial news from Caixin data via AkShare."""
    df = ak.stock_news_main_cx()
    items: list[dict[str, str]] = []
    for _, row in df.iterrows():
        summary = str(row.get("summary", "")).strip()
        url = str(row.get("url", "")).strip()
        publish_time = _extract_date_from_text(url)
        items.append(
            {
                "title": summary[:60] if summary else str(row.get("tag", "")).strip(),
                "summary": summary,
                "source": "财新",
                "publish_time": publish_time,
                "url": url,
            }
        )
    return items


def _fetch_jin10_weibo_report() -> list[dict[str, str]]:
    """Fetch a short social-monitoring report as a financial-news fallback."""
    df = ak.stock_js_weibo_report(time_period="CNHOUR24")
    publish_time = _now_text()
    items: list[dict[str, str]] = []
    for _, row in df.iterrows():
        name = str(row.get("name", "")).strip()
        rate = str(row.get("rate", "")).strip()
        if not name:
            continue
        items.append(
            {
                "title": f"{name}微博舆情热度变化",
                "summary": f"{name}近 24 小时微博舆情指标：{rate}",
                "source": "金十数据",
                "publish_time": publish_time,
                "url": "",
            }
        )
    return items


def _fetch_one_stock_news(stock_name: str, stock_code: str, fetch_time: str) -> list[dict[str, str]]:
    """Fetch recent Eastmoney stock news for one stock code."""
    try:
        df = ak.stock_news_em(symbol=stock_code)
    except Exception as exc:
        print(f"stock_news_em failed for {stock_name}({stock_code}): {exc}")
        return []

    items: list[dict[str, str]] = []
    for _, row in df.iterrows():
        publish_time = str(row.get("发布时间", "")).strip()
        if not _is_recent(publish_time):
            continue
        items.append(
            _build_news_item(
                title=str(row.get("新闻标题", "")).strip(),
                summary=str(row.get("新闻内容", "")).strip(),
                source=str(row.get("文章来源", "东方财富")).strip() or "东方财富",
                publish_time=publish_time,
                url=str(row.get("新闻链接", "")).strip(),
                related_sector="",
                related_stock=stock_name,
                fetch_time=fetch_time,
            )
        )
        if len(items) >= MAX_STOCK_NEWS:
            break
    return items


def _fetch_one_stock_notice(stock_name: str, stock_code: str, fetch_time: str) -> list[dict[str, str]]:
    """Fetch recent Eastmoney announcements when stock news is unavailable."""
    end_date = datetime.now(CHINA_TZ).strftime("%Y%m%d")
    begin_date = (datetime.now(CHINA_TZ) - timedelta(days=RECENT_DAYS)).strftime("%Y%m%d")
    try:
        df = ak.stock_individual_notice_report(
            security=stock_code,
            symbol="全部",
            begin_date=begin_date,
            end_date=end_date,
        )
    except Exception as exc:
        print(f"stock_individual_notice_report failed for {stock_name}({stock_code}): {exc}")
        return []

    items: list[dict[str, str]] = []
    for _, row in df.iterrows():
        publish_time = str(row.get("公告日期", "")).strip()
        if not _is_recent(publish_time):
            continue
        title = str(row.get("公告标题", "")).strip()
        notice_type = str(row.get("公告类型", "")).strip()
        items.append(
            _build_news_item(
                title=title,
                summary=f"{stock_name}公告：{notice_type}",
                source="东方财富公告",
                publish_time=publish_time,
                url=str(row.get("网址", "")).strip(),
                related_sector="",
                related_stock=stock_name,
                fetch_time=fetch_time,
            )
        )
        if len(items) >= MAX_STOCK_NEWS:
            break
    return items


def _select_strong_sectors(sectors: list[str]) -> list[str]:
    """Try to rank focus sectors by AkShare board data; fall back to input order."""
    unique_sectors = _unique_non_empty(sectors)
    if not unique_sectors:
        return []

    ranked: list[str] = []
    for fetch_func in (ak.stock_board_industry_name_em, ak.stock_board_concept_name_em):
        try:
            df = fetch_func()
            if "板块名称" not in df.columns or "涨跌幅" not in df.columns:
                continue
            matched = df[df["板块名称"].astype(str).isin(unique_sectors)].copy()
            matched["涨跌幅"] = pd.to_numeric(matched["涨跌幅"], errors="coerce")
            matched = matched.sort_values("涨跌幅", ascending=False)
            ranked.extend(matched["板块名称"].astype(str).tolist())
        except Exception as exc:
            print(f"strong sector probe failed: {exc}")
            continue
        time.sleep(REQUEST_SLEEP_SECONDS)

    ranked.extend(unique_sectors)
    return _unique_non_empty(ranked)[:10]


def _load_stock_code_map() -> dict[str, str]:
    """Load A-share name-to-code mapping from AkShare, with manual fallback."""
    manual_map = {
        "中芯国际": "688981",
        "北方华创": "002371",
        "中微公司": "688012",
        "韦尔股份": "603501",
        "兆易创新": "603986",
        "寒武纪": "688256",
        "工业富联": "601138",
        "中际旭创": "300308",
        "新易盛": "300502",
        "浪潮信息": "000977",
        "紫光股份": "000938",
        "长江电力": "600900",
        "中国核电": "601985",
        "华能国际": "600011",
        "国电电力": "600795",
        "国投电力": "600886",
        "汇川技术": "300124",
        "埃斯顿": "002747",
        "绿的谐波": "688017",
        "鸣志电器": "603728",
        "机器人": "300024",
        "宁德时代": "300750",
        "阳光电源": "300274",
        "隆基绿能": "601012",
        "通威股份": "600438",
        "比亚迪": "002594",
    }
    try:
        df = ak.stock_info_a_code_name()
        code_map = dict(zip(df["name"].astype(str), df["code"].astype(str).str.zfill(6)))
        manual_map.update(code_map)
    except Exception as exc:
        print(f"stock code map probe failed, using manual map: {exc}")
    return manual_map


def _deduplicate_news(news_list: list[dict[str, str]]) -> list[dict[str, str]]:
    """Remove duplicate and stale news items."""
    deduped: list[dict[str, str]] = []
    seen_titles: set[str] = set()
    seen_source_titles: set[tuple[str, str]] = set()
    seen_stock_titles: set[tuple[str, str]] = set()

    for item in news_list:
        title = item.get("title", "").strip()
        source = item.get("source", "").strip()
        stock = item.get("related_stock", "").strip()
        if not title or not _is_recent(item.get("publish_time", "")):
            continue

        title_key = title
        source_title_key = (source, title)
        stock_title_key = (stock, title)
        if title_key in seen_titles:
            continue
        if source_title_key in seen_source_titles:
            continue
        if stock and stock_title_key in seen_stock_titles:
            continue

        seen_titles.add(title_key)
        seen_source_titles.add(source_title_key)
        if stock:
            seen_stock_titles.add(stock_title_key)
        deduped.append(item)

    return deduped


def _build_news_item(
    title: str,
    summary: str,
    source: str,
    publish_time: str,
    url: str,
    related_sector: str,
    related_stock: str,
    fetch_time: str,
) -> dict[str, str]:
    """Build one normalized news item."""
    normalized = {
        "title": title.strip(),
        "summary": summary.strip(),
        "source": source.strip(),
        "publish_time": publish_time.strip(),
        "url": url.strip(),
        "related_sector": related_sector.strip(),
        "related_stock": related_stock.strip(),
        "fetch_time": fetch_time,
    }
    normalized["news_id"] = _news_id(normalized)
    return normalized


def _news_id(item: dict[str, str]) -> str:
    """Create a stable short ID for a news item."""
    raw = "|".join(
        [
            item.get("source", ""),
            item.get("title", ""),
            item.get("publish_time", ""),
            item.get("related_stock", ""),
            item.get("related_sector", ""),
        ]
    )
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def _is_recent(publish_time: str) -> bool:
    """Return True when publish_time is within the recent retention window."""
    parsed = _parse_datetime(publish_time)
    if parsed is None:
        return True
    cutoff = datetime.now(CHINA_TZ) - timedelta(days=RECENT_DAYS)
    return parsed >= cutoff


def _parse_datetime(value: str) -> datetime | None:
    """Parse common AkShare datetime strings."""
    if not value:
        return None
    text = str(value).strip()
    for fmt, length in (
        ("%Y-%m-%d %H:%M:%S", 19),
        ("%Y-%m-%d %H:%M", 16),
        ("%Y-%m-%d", 10),
        ("%Y%m%d", 8),
    ):
        try:
            parsed = datetime.strptime(text[:length], fmt)
            return parsed.replace(tzinfo=CHINA_TZ)
        except ValueError:
            continue
    return None


def _extract_date_from_text(text: str) -> str:
    """Extract YYYY-MM-DD from URLs or free text when available."""
    match = re.search(r"(20\d{2})[-/](\d{2})[-/](\d{2})", text)
    if not match:
        return _now_text()
    return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"


def _now_text() -> str:
    """Return current China time as a string."""
    return datetime.now(CHINA_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _unique_non_empty(values: list[str]) -> list[str]:
    """Keep non-empty values in original order."""
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value).strip()
        if text and text not in seen:
            result.append(text)
            seen.add(text)
    return result


def _write_csv(output_path: Path, rows: list[dict[str, str]]) -> None:
    """Write normalized news rows with a stable CSV header."""
    with output_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=NEWS_FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
