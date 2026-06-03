"""Fetch and save A-share sector data.

This module is data-only. It fetches industry/concept sector data, standardizes
fields, and writes CSV files for later report and selector modules. It does not
place orders or generate buy instructions.

Amount fields:
- turnover is stored in yuan.
- net_inflow is stored in yuan.
- volume is stored in shares when the source provides hands/lots by converting
  1 hand to 100 shares.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import time

import akshare as ak
import pandas as pd

try:
    from news_config import FOCUS_SECTORS
except Exception:
    FOCUS_SECTORS = {}


BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
CHINA_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")
REQUEST_SLEEP_SECONDS = 0.4
MAX_COMPONENT_SECTORS_PER_TYPE = 20
MAX_THS_CONCEPT_INFO_FETCH = 15

SECTOR_COLUMNS = [
    "trade_date",
    "sector_type",
    "sector_code",
    "sector_name",
    "latest_price",
    "change_pct",
    "change_amount",
    "turnover",
    "net_inflow",
    "volume",
    "amplitude",
    "turnover_rate",
    "rise_count",
    "fall_count",
    "leading_stock_name",
    "leading_stock_code",
    "leading_stock_change_pct",
    "data_source",
    "fetch_time",
]

COMPONENT_COLUMNS = [
    "trade_date",
    "sector_type",
    "sector_code",
    "sector_name",
    "stock_code",
    "stock_name",
    "latest_price",
    "change_pct",
    "turnover",
    "volume",
    "turnover_rate",
    "rank_in_sector",
    "data_source",
    "fetch_time",
]


def fetch_industry_sector_data() -> pd.DataFrame:
    """Fetch industry sector daily data, preferring THS over Eastmoney."""
    errors: list[str] = []

    try:
        raw_summary = ak.stock_board_industry_summary_ths()
        raw_names = ak.stock_board_industry_name_ths()
        data = _standardize_ths_industry_summary(raw_summary, raw_names)
        if not data.empty:
            return data
        errors.append("akshare.stock_board_industry_summary_ths: empty standardized result")
    except Exception as exc:
        errors.append(f"akshare.stock_board_industry_summary_ths: {exc}")
        print(f"Sector data fetch failed: akshare.stock_board_industry_summary_ths: {exc}")

    time.sleep(REQUEST_SLEEP_SECONDS)
    try:
        raw_names = ak.stock_board_industry_name_ths()
        data = _standardize_ths_industry_info_data(raw_names)
        if not data.empty:
            return data
        errors.append("akshare.stock_board_industry_info_ths: empty standardized result")
    except Exception as exc:
        errors.append(f"akshare.stock_board_industry_info_ths: {exc}")
        print(f"Sector data fetch failed: akshare.stock_board_industry_info_ths: {exc}")

    time.sleep(REQUEST_SLEEP_SECONDS)
    try:
        raw_data = ak.stock_board_industry_name_em()
        data = _standardize_em_sector_data(
            raw_data,
            sector_type="industry",
            data_source="akshare.stock_board_industry_name_em",
        )
        if not data.empty:
            return data
        errors.append("akshare.stock_board_industry_name_em: empty standardized result")
    except Exception as exc:
        errors.append(f"akshare.stock_board_industry_name_em: {exc}")
        print(f"Sector data fetch failed: akshare.stock_board_industry_name_em: {exc}")

    print(f"Sector data unavailable for industry: {' | '.join(errors)}")
    return _empty_sectors()


def fetch_concept_sector_data() -> pd.DataFrame:
    """Fetch concept sector daily data, preferring THS over Eastmoney."""
    errors: list[str] = []

    try:
        raw_names = ak.stock_board_concept_name_ths()
        data = _standardize_ths_concept_data(raw_names)
        if not data.empty:
            return data
        errors.append("akshare.stock_board_concept_name_ths: empty standardized result")
    except Exception as exc:
        errors.append(f"akshare.stock_board_concept_name_ths: {exc}")
        print(f"Sector data fetch failed: akshare.stock_board_concept_name_ths: {exc}")

    time.sleep(REQUEST_SLEEP_SECONDS)
    try:
        raw_data = ak.stock_board_concept_name_em()
        data = _standardize_em_sector_data(
            raw_data,
            sector_type="concept",
            data_source="akshare.stock_board_concept_name_em",
        )
        if not data.empty:
            return data
        errors.append("akshare.stock_board_concept_name_em: empty standardized result")
    except Exception as exc:
        errors.append(f"akshare.stock_board_concept_name_em: {exc}")
        print(f"Sector data fetch failed: akshare.stock_board_concept_name_em: {exc}")

    print(f"Sector data unavailable for concept: {' | '.join(errors)}")
    return _empty_sectors()


def fetch_sector_components(
    industry_data: pd.DataFrame | None = None,
    concept_data: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Fetch sector component stocks when Eastmoney component APIs are available."""
    component_frames: list[pd.DataFrame] = []

    for sector_type, sector_data, fetch_func in (
        ("industry", industry_data, ak.stock_board_industry_cons_em),
        ("concept", concept_data, ak.stock_board_concept_cons_em),
    ):
        if sector_data is None or sector_data.empty:
            print(f"Sector components skipped: {sector_type} sector data is empty.")
            continue
        if not _has_eastmoney_source(sector_data):
            print(f"Sector components skipped: {sector_type} sector data is not from Eastmoney.")
            continue

        sector_rows = sector_data.dropna(subset=["sector_name"]).head(MAX_COMPONENT_SECTORS_PER_TYPE)
        for _, sector in sector_rows.iterrows():
            sector_name = str(sector.get("sector_name", "")).strip()
            sector_code = str(sector.get("sector_code", "")).strip()
            if not sector_name:
                continue
            try:
                raw_components = fetch_func(symbol=sector_name)
                standardized = _standardize_component_data(
                    raw_components,
                    sector_type=sector_type,
                    sector_code=sector_code,
                    sector_name=sector_name,
                    data_source=f"akshare.{fetch_func.__name__}",
                )
                component_frames.append(standardized)
            except Exception as exc:
                print(f"Sector component fetch failed: {sector_type} {sector_name}: {exc}")
            time.sleep(REQUEST_SLEEP_SECONDS)

    if not component_frames:
        return _empty_components()

    components = pd.concat(component_frames, ignore_index=True)
    components = components.drop_duplicates()
    components = components.sort_values(
        by=["sector_type", "sector_name", "rank_in_sector"],
        ascending=[True, True, True],
        na_position="last",
    )
    return components.loc[:, COMPONENT_COLUMNS]


def save_sector_data(
    industry_data: pd.DataFrame,
    concept_data: pd.DataFrame,
    components_data: pd.DataFrame,
    output_dir: Path = OUTPUT_DIR,
    trade_date: str | None = None,
) -> dict[str, Path]:
    """Save dated and latest sector data files."""
    output_dir.mkdir(parents=True, exist_ok=True)
    date_text = trade_date or _today()
    all_data = pd.concat([industry_data, concept_data], ignore_index=True)
    if not all_data.empty:
        all_data = all_data.drop_duplicates()
        all_data = all_data.sort_values(by="change_pct", ascending=False, na_position="last")

    paths = {
        "industry": output_dir / f"sector_industry_{date_text}.csv",
        "concept": output_dir / f"sector_concept_{date_text}.csv",
        "all": output_dir / f"sector_all_{date_text}.csv",
        "components": output_dir / f"sector_components_{date_text}.csv",
    }

    _write_csv(industry_data, paths["industry"], SECTOR_COLUMNS)
    _write_csv(concept_data, paths["concept"], SECTOR_COLUMNS)
    _write_csv(all_data, paths["all"], SECTOR_COLUMNS)
    _write_csv(components_data, paths["components"], COMPONENT_COLUMNS)

    latest_paths = {
        "latest_industry": output_dir / "latest_sector_industry.csv",
        "latest_concept": output_dir / "latest_sector_concept.csv",
        "latest_all": output_dir / "latest_sector_all.csv",
        "latest_components": output_dir / "latest_sector_components.csv",
    }
    shutil.copyfile(paths["industry"], latest_paths["latest_industry"])
    shutil.copyfile(paths["concept"], latest_paths["latest_concept"])
    shutil.copyfile(paths["all"], latest_paths["latest_all"])
    shutil.copyfile(paths["components"], latest_paths["latest_components"])
    return {**paths, **latest_paths}


def get_latest_sector_all() -> pd.DataFrame:
    """Return latest combined industry and concept sector data."""
    return _read_latest("latest_sector_all.csv", SECTOR_COLUMNS)


def get_latest_sector_industry() -> pd.DataFrame:
    """Return latest industry sector data."""
    return _read_latest("latest_sector_industry.csv", SECTOR_COLUMNS)


def get_latest_sector_concept() -> pd.DataFrame:
    """Return latest concept sector data."""
    return _read_latest("latest_sector_concept.csv", SECTOR_COLUMNS)


def get_latest_sector_components() -> pd.DataFrame:
    """Return latest sector component data."""
    return _read_latest("latest_sector_components.csv", COMPONENT_COLUMNS)


def get_top_sectors_by_change(n: int = 10) -> pd.DataFrame:
    """Return top sectors sorted by change_pct descending."""
    data = get_latest_sector_all()
    if data.empty:
        return data
    data["change_pct"] = pd.to_numeric(data["change_pct"], errors="coerce")
    return data.sort_values("change_pct", ascending=False, na_position="last").head(n)


def get_top_sectors_by_turnover(n: int = 10) -> pd.DataFrame:
    """Return top sectors sorted by turnover descending."""
    data = get_latest_sector_all()
    if data.empty:
        return data
    data["turnover"] = pd.to_numeric(data["turnover"], errors="coerce")
    return data.sort_values("turnover", ascending=False, na_position="last").head(n)


def get_sector_components(sector_name: str | None = None, sector_code: str | None = None) -> pd.DataFrame:
    """Return components for a sector name or sector code."""
    data = get_latest_sector_components()
    if data.empty:
        return data
    if sector_name:
        data = data[data["sector_name"].astype(str) == sector_name]
    if sector_code:
        data = data[data["sector_code"].astype(str) == sector_code]
    return data


def get_stock_related_sectors(stock_code: str | None = None, stock_name: str | None = None) -> pd.DataFrame:
    """Return sectors containing a stock code or stock name."""
    data = get_latest_sector_components()
    if data.empty:
        return data
    if stock_code:
        normalized_code = _normalize_code(stock_code)
        data = data[data["stock_code"].astype(str).map(_normalize_code) == normalized_code]
    if stock_name:
        data = data[data["stock_name"].astype(str) == stock_name]
    return data


def _standardize_ths_industry_summary(raw_summary: pd.DataFrame, raw_names: pd.DataFrame) -> pd.DataFrame:
    """Standardize THS industry summary rows."""
    if raw_summary.empty:
        return _empty_sectors()
    data = raw_summary.copy()
    code_map = {}
    if raw_names is not None and not raw_names.empty:
        code_map = dict(zip(raw_names["name"].astype(str), raw_names["code"].astype(str)))

    standardized = pd.DataFrame(
        {
            "trade_date": _today(),
            "sector_type": "industry",
            "sector_code": data["板块"].astype(str).map(code_map).map(_normalize_sector_code),
            "sector_name": data["板块"].astype(str),
            "latest_price": _num(data.get("均价")),
            "change_pct": _num(data.get("涨跌幅")),
            "change_amount": pd.NA,
            "turnover": _num(data.get("总成交额")) * 100000000,
            "net_inflow": _num(data.get("净流入")) * 100000000,
            "volume": _num(data.get("总成交量")) * 10000 * 100,
            "amplitude": pd.NA,
            "turnover_rate": pd.NA,
            "rise_count": _num(data.get("上涨家数")),
            "fall_count": _num(data.get("下跌家数")),
            "leading_stock_name": data.get("领涨股", pd.Series(dtype=str)).astype(str),
            "leading_stock_code": "",
            "leading_stock_change_pct": _num(data.get("领涨股-涨跌幅")),
            "data_source": "akshare.stock_board_industry_summary_ths",
            "fetch_time": _now(),
        }
    )
    return _clean_sector_data(standardized)


def _standardize_ths_industry_info_data(raw_names: pd.DataFrame) -> pd.DataFrame:
    """Standardize THS industry list and enrich selected rows with info data."""
    if raw_names.empty:
        return _empty_sectors()

    names = raw_names.copy()
    names["name"] = names["name"].astype(str)
    priority_names = _build_industry_priority_names(names)
    info_map = _fetch_ths_industry_info_map(priority_names)

    rows = []
    fetch_time = _now()
    for _, item in names.iterrows():
        name = str(item.get("name", "")).strip()
        info = info_map.get(name, {})
        rows.append(
            {
                "trade_date": _today(),
                "sector_type": "industry",
                "sector_code": _normalize_sector_code(item.get("code", "")),
                "sector_name": name,
                "latest_price": pd.NA,
                "change_pct": info.get("change_pct", pd.NA),
                "change_amount": pd.NA,
                "turnover": info.get("turnover", pd.NA),
                "net_inflow": info.get("net_inflow", pd.NA),
                "volume": info.get("volume", pd.NA),
                "amplitude": pd.NA,
                "turnover_rate": pd.NA,
                "rise_count": info.get("rise_count", pd.NA),
                "fall_count": info.get("fall_count", pd.NA),
                "leading_stock_name": "",
                "leading_stock_code": "",
                "leading_stock_change_pct": pd.NA,
                "data_source": "akshare.stock_board_industry_name_ths+stock_board_industry_info_ths"
                if name in info_map
                else "akshare.stock_board_industry_name_ths",
                "fetch_time": fetch_time,
            }
        )

    standardized = pd.DataFrame(rows)
    enriched = standardized["change_pct"].notna().sum()
    print(f"THS industry data enriched: {enriched}/{len(standardized)} rows have market fields.")
    return _clean_sector_data(standardized)


def _standardize_ths_concept_data(raw_names: pd.DataFrame) -> pd.DataFrame:
    """Standardize THS concept rows and enrich a limited set with info data."""
    if raw_names.empty:
        return _empty_sectors()

    names = raw_names.copy()
    names["name"] = names["name"].astype(str)
    priority_names = _build_concept_priority_names(names)
    info_map = _fetch_ths_concept_info_map(priority_names)

    rows = []
    fetch_time = _now()
    for _, item in names.iterrows():
        name = str(item.get("name", "")).strip()
        info = info_map.get(name, {})
        rows.append(
            {
                "trade_date": _today(),
                "sector_type": "concept",
                "sector_code": _normalize_sector_code(item.get("code", "")),
                "sector_name": name,
                "latest_price": pd.NA,
                "change_pct": info.get("change_pct", pd.NA),
                "change_amount": pd.NA,
                "turnover": info.get("turnover", pd.NA),
                "net_inflow": info.get("net_inflow", pd.NA),
                "volume": info.get("volume", pd.NA),
                "amplitude": pd.NA,
                "turnover_rate": pd.NA,
                "rise_count": info.get("rise_count", pd.NA),
                "fall_count": info.get("fall_count", pd.NA),
                "leading_stock_name": "",
                "leading_stock_code": "",
                "leading_stock_change_pct": pd.NA,
                "data_source": "akshare.stock_board_concept_name_ths+stock_board_concept_info_ths"
                if name in info_map
                else "akshare.stock_board_concept_name_ths",
                "fetch_time": fetch_time,
            }
        )

    standardized = pd.DataFrame(rows)
    enriched = standardized["change_pct"].notna().sum()
    print(f"THS concept data enriched: {enriched}/{len(standardized)} rows have market fields.")
    return _clean_sector_data(standardized)


def _build_concept_priority_names(names: pd.DataFrame) -> list[str]:
    """Build a small THS concept list to enrich without heavy requests."""
    priority: list[str] = []
    focus_names = list(FOCUS_SECTORS.keys()) if isinstance(FOCUS_SECTORS, dict) else []
    for name in focus_names:
        if name in set(names["name"]):
            priority.append(name)

    try:
        summary = ak.stock_board_concept_summary_ths()
        if not summary.empty and "概念名称" in summary.columns:
            priority.extend(summary["概念名称"].dropna().astype(str).head(30).tolist())
    except Exception as exc:
        print(f"THS concept summary fetch failed: {exc}")

    priority.extend(names["name"].head(20).tolist())
    deduped = []
    valid_names = set(names["name"])
    for name in priority:
        if name in valid_names and name not in deduped:
            deduped.append(name)
        if len(deduped) >= MAX_THS_CONCEPT_INFO_FETCH:
            break
    return deduped


def _build_industry_priority_names(names: pd.DataFrame) -> list[str]:
    """Build a small THS industry list to enrich without heavy requests."""
    focus = ["半导体", "电力", "电力设备", "通信设备", "计算机设备", "软件开发", "自动化设备"]
    priority = [name for name in focus if name in set(names["name"])]
    priority.extend(names["name"].head(20).tolist())

    deduped = []
    valid_names = set(names["name"])
    for name in priority:
        if name in valid_names and name not in deduped:
            deduped.append(name)
        if len(deduped) >= MAX_THS_CONCEPT_INFO_FETCH:
            break
    return deduped


def _fetch_ths_concept_info_map(concept_names: list[str]) -> dict[str, dict[str, object]]:
    """Fetch THS concept info rows for selected concepts."""
    info_map: dict[str, dict[str, object]] = {}
    for name in concept_names:
        try:
            info_df = ak.stock_board_concept_info_ths(symbol=name)
            info_map[name] = _parse_ths_info_table(info_df)
        except Exception as exc:
            print(f"THS concept info fetch failed: {name}: {exc}")
        time.sleep(REQUEST_SLEEP_SECONDS)
    return info_map


def _fetch_ths_industry_info_map(industry_names: list[str]) -> dict[str, dict[str, object]]:
    """Fetch THS industry info rows for selected industries."""
    info_map: dict[str, dict[str, object]] = {}
    for name in industry_names:
        try:
            info_df = ak.stock_board_industry_info_ths(symbol=name)
            info_map[name] = _parse_ths_info_table(info_df)
        except Exception as exc:
            print(f"THS industry info fetch failed: {name}: {exc}")
        time.sleep(REQUEST_SLEEP_SECONDS)
    return info_map


def _parse_ths_info_table(info_df: pd.DataFrame) -> dict[str, object]:
    """Parse THS info table into standard numeric fields."""
    if info_df.empty or not {"项目", "值"}.issubset(set(info_df.columns)):
        return {}
    values = dict(zip(info_df["项目"].astype(str), info_df["值"].astype(str)))
    rise_count, fall_count = _parse_rise_fall(values.get("涨跌家数", ""))
    return {
        "change_pct": _parse_percent(values.get("板块涨幅")),
        "turnover": _parse_yi(values.get("成交额(亿)")),
        "net_inflow": _parse_yi(values.get("资金净流入(亿)")),
        "volume": _parse_wan_shou(values.get("成交量(万手)")),
        "rise_count": rise_count,
        "fall_count": fall_count,
    }


def _standardize_em_sector_data(raw_data: pd.DataFrame, sector_type: str, data_source: str) -> pd.DataFrame:
    """Standardize Eastmoney sector board data as fallback."""
    if raw_data.empty:
        return _empty_sectors()
    data = raw_data.copy()
    standardized = pd.DataFrame(
        {
            "trade_date": _today(),
            "sector_type": sector_type,
            "sector_code": _pick(data, ["板块代码", "代码"]).map(_normalize_sector_code),
            "sector_name": _pick(data, ["板块名称", "名称"]).astype(str),
            "latest_price": _num(_pick(data, ["最新价"])),
            "change_pct": _num(_pick(data, ["涨跌幅"])),
            "change_amount": _num(_pick(data, ["涨跌额"])),
            "turnover": _num(_pick(data, ["成交额"])),
            "net_inflow": _num(_pick(data, ["净流入", "资金净流入"])),
            "volume": _num(_pick(data, ["成交量"])),
            "amplitude": _num(_pick(data, ["振幅"])),
            "turnover_rate": _num(_pick(data, ["换手率"])),
            "rise_count": _num(_pick(data, ["上涨家数"])),
            "fall_count": _num(_pick(data, ["下跌家数"])),
            "leading_stock_name": _pick(data, ["领涨股票", "领涨股"]).astype(str),
            "leading_stock_code": _pick(data, ["领涨股票代码"]).map(_normalize_code),
            "leading_stock_change_pct": _num(_pick(data, ["领涨股票-涨跌幅"])),
            "data_source": data_source,
            "fetch_time": _now(),
        }
    )
    return _clean_sector_data(standardized)


def _standardize_component_data(
    raw_data: pd.DataFrame,
    sector_type: str,
    sector_code: str,
    sector_name: str,
    data_source: str,
) -> pd.DataFrame:
    """Standardize sector component stock data."""
    if raw_data.empty:
        return _empty_components()
    data = raw_data.copy()
    standardized = pd.DataFrame(
        {
            "trade_date": _today(),
            "sector_type": sector_type,
            "sector_code": _normalize_sector_code(sector_code),
            "sector_name": sector_name,
            "stock_code": _pick(data, ["代码"]).map(_normalize_code),
            "stock_name": _pick(data, ["名称"]).astype(str),
            "latest_price": _num(_pick(data, ["最新价"])),
            "change_pct": _num(_pick(data, ["涨跌幅"])),
            "turnover": _num(_pick(data, ["成交额"])),
            "volume": _num(_pick(data, ["成交量"])),
            "turnover_rate": _num(_pick(data, ["换手率"])),
            "rank_in_sector": range(1, len(data) + 1),
            "data_source": data_source,
            "fetch_time": _now(),
        }
    )
    standardized = standardized.drop_duplicates()
    return standardized.loc[:, COMPONENT_COLUMNS]


def _clean_sector_data(data: pd.DataFrame) -> pd.DataFrame:
    """Clean sector data before output."""
    if data.empty:
        return _empty_sectors()
    data = data.drop_duplicates()
    data["change_pct"] = pd.to_numeric(data["change_pct"], errors="coerce")
    data = data.sort_values("change_pct", ascending=False, na_position="last")
    return data.loc[:, SECTOR_COLUMNS]


def _empty_sectors() -> pd.DataFrame:
    """Return an empty sector DataFrame with standard columns."""
    return pd.DataFrame(columns=SECTOR_COLUMNS)


def _empty_components() -> pd.DataFrame:
    """Return an empty component DataFrame with standard columns."""
    return pd.DataFrame(columns=COMPONENT_COLUMNS)


def _has_eastmoney_source(data: pd.DataFrame) -> bool:
    """Return whether rows came from Eastmoney APIs that support component fetch."""
    if data.empty or "data_source" not in data.columns:
        return False
    return data["data_source"].astype(str).str.contains("_em", regex=False).any()


def _read_latest(file_name: str, columns: list[str]) -> pd.DataFrame:
    """Read a latest output file safely."""
    path = OUTPUT_DIR / file_name
    try:
        if not path.exists():
            return pd.DataFrame(columns=columns)
        return pd.read_csv(path, dtype=str)
    except Exception as exc:
        print(f"Read latest sector file failed: {path}: {exc}")
        return pd.DataFrame(columns=columns)


def _write_csv(data: pd.DataFrame, path: Path, columns: list[str]) -> None:
    """Write a CSV file with stable columns."""
    if data is None or data.empty:
        data = pd.DataFrame(columns=columns)
    data.loc[:, columns].to_csv(path, index=False, encoding="utf-8-sig")


def _pick(data: pd.DataFrame, names: list[str]) -> pd.Series:
    """Return the first available source column or an empty series."""
    for name in names:
        if name in data.columns:
            return data[name]
    return pd.Series([pd.NA] * len(data), index=data.index)


def _num(series: pd.Series | None) -> pd.Series:
    """Convert a source series to numeric values."""
    if series is None:
        return pd.Series(dtype="float64")
    return pd.to_numeric(series, errors="coerce")


def _parse_percent(value: object) -> float | pd.NA:
    """Parse percent text such as '2.71%'."""
    if value is None or pd.isna(value):
        return pd.NA
    text = str(value).replace("%", "").strip()
    return pd.to_numeric(text, errors="coerce")


def _parse_yi(value: object) -> float | pd.NA:
    """Parse amount in yi yuan and convert to yuan."""
    if value is None or pd.isna(value):
        return pd.NA
    parsed = pd.to_numeric(str(value).strip(), errors="coerce")
    return parsed * 100000000 if pd.notna(parsed) else pd.NA


def _parse_wan_shou(value: object) -> float | pd.NA:
    """Parse volume in ten-thousand hands and convert to shares."""
    if value is None or pd.isna(value):
        return pd.NA
    parsed = pd.to_numeric(str(value).strip(), errors="coerce")
    return parsed * 10000 * 100 if pd.notna(parsed) else pd.NA


def _parse_rise_fall(value: object) -> tuple[object, object]:
    """Parse THS rise/fall text like '416/71'."""
    text = str(value).strip()
    if "/" not in text:
        return pd.NA, pd.NA
    left, right = text.split("/", 1)
    return pd.to_numeric(left, errors="coerce"), pd.to_numeric(right, errors="coerce")


def _normalize_code(value: object) -> str:
    """Normalize A-share stock codes to six digits when possible."""
    if pd.isna(value):
        return ""
    text = str(value).strip()
    if text.lower().startswith(("sh", "sz", "bj")):
        text = text[2:]
    if text.endswith(".0"):
        text = text[:-2]
    return text.zfill(6) if text.isdigit() else text


def _normalize_sector_code(value: object) -> str:
    """Normalize sector code text."""
    if pd.isna(value):
        return ""
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    return text


def _today() -> str:
    """Return current China date."""
    return datetime.now(CHINA_TZ).strftime("%Y-%m-%d")


def _now() -> str:
    """Return current China datetime."""
    return datetime.now(CHINA_TZ).strftime("%Y-%m-%d %H:%M:%S")
