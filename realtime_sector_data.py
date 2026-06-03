"""Realtime sector data utilities for the Streamlit dashboard.

AkShare is used for the realtime dashboard. The dashboard does not use
simulated data, so unavailable interfaces are reported as empty real data.

Units:
- turnover, net_inflow and all order-flow amount fields are stored in yuan.
- volume is stored in shares.
- change_pct and turnover_rate are stored as percentage numbers, e.g. 3.25.
"""

from __future__ import annotations

import logging
from pathlib import Path
import random
import time

import akshare as ak
import pandas as pd

from realtime_config import (
    DISPLAY_COLUMNS,
    LOG_DIR,
    OUTPUT_DIR,
    REALTIME_SPOT_LIMIT_PER_TYPE,
    now_china,
)


STATUS_COLUMNS = ["data_status", "used_fallback", "error_message", "real_update_time"]
COMPONENT_COLUMNS = [
    "rank",
    "stock_code",
    "stock_name",
    "latest_price",
    "change_pct",
    "change_amount",
    "turnover",
    "volume",
    "turnover_rate",
    "net_inflow",
    "main_net_inflow",
    "sector_name",
    "sector_type",
    "update_time",
    "data_source",
]

INDUSTRY_SECTORS = [
    "半导体",
    "软件开发",
    "通信设备",
    "电力",
    "自动化设备",
    "国防军工",
    "光伏设备",
    "电池",
    "消费电子",
    "计算机设备",
    "煤炭开采加工",
    "文化传媒",
]

CONCEPT_SECTORS = [
    "AI应用",
    "算力租赁",
    "数据中心",
    "光模块",
    "机器人概念",
    "低空经济",
    "新能源车",
    "国产芯片",
    "军工信息化",
    "华为概念",
    "DeepSeek概念",
    "AI智能体",
]

LEADING_STOCKS = [
    ("中芯国际", "688981"),
    ("北方华创", "002371"),
    ("工业富联", "601138"),
    ("中际旭创", "300308"),
    ("长江电力", "600900"),
    ("汇川技术", "300124"),
    ("宁德时代", "300750"),
    ("航发动力", "600893"),
    ("新易盛", "300502"),
    ("寒武纪", "688256"),
]


def setup_logging() -> None:
    """Configure a dated file logger for dashboard errors and interface status."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_path = LOG_DIR / f"realtime_sector_dashboard_{now_china():%Y-%m-%d}.log"
        if not logging.getLogger().handlers:
            logging.basicConfig(
                filename=log_path,
                level=logging.INFO,
                format="%(asctime)s %(levelname)s %(message)s",
                encoding="utf-8",
            )
        logging.info("Realtime sector dashboard started.")
    except Exception:
        logging.basicConfig(level=logging.INFO)


def fetch_realtime_industry_sector_data() -> pd.DataFrame:
    """Fetch realtime industry sector market data with AkShare."""
    try:
        raw = ak.stock_board_industry_summary_ths()
        data = _standardize_ths_industry_summary(raw)
        logging.info("THS industry sector summary fetched: %s rows.", len(data))
        if not data.empty:
            return _attach_status(data, "真实数据", False, "", _latest_update_time(data))
    except Exception as exc:
        logging.exception("THS industry sector summary interface failed: %s", exc)

    frames: list[pd.DataFrame] = []
    try:
        names = ak.stock_board_industry_name_em()
        logging.info("Industry sector list fetched: %s rows.", len(names))
    except Exception as exc:
        logging.exception("Industry sector list interface failed: %s", exc)
        return _empty_dashboard_data("行业板块接口失败", False, str(exc))

    for _, row in names.head(REALTIME_SPOT_LIMIT_PER_TYPE).iterrows():
        sector_name = str(row.get("板块名称", row.get("名称", ""))).strip()
        sector_code = str(row.get("板块代码", row.get("代码", ""))).strip()
        if not sector_name:
            continue
        try:
            spot = ak.stock_board_industry_spot_em(symbol=sector_code or sector_name)
            frames.append(
                _standardize_spot_table(
                    spot,
                    sector_name=sector_name,
                    sector_code=sector_code,
                    sector_type="行业板块",
                    data_source="akshare.stock_board_industry_spot_em",
                )
            )
        except Exception as exc:
            logging.exception("Industry spot interface failed: %s: %s", sector_name, exc)
        time.sleep(0.2)

    data = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=DISPLAY_COLUMNS)
    logging.info("Industry sector realtime status: %s rows.", len(data))
    return _attach_status(data, "真实数据", False, "", _latest_update_time(data))


def fetch_realtime_concept_sector_data() -> pd.DataFrame:
    """Fetch realtime concept sector market data with AkShare."""
    frames: list[pd.DataFrame] = []
    try:
        names = ak.stock_board_concept_name_em()
        logging.info("Concept sector list fetched: %s rows.", len(names))
    except Exception as exc:
        logging.exception("Concept sector list interface failed: %s", exc)
        return _empty_dashboard_data("概念板块接口失败", False, str(exc))

    for _, row in names.head(REALTIME_SPOT_LIMIT_PER_TYPE).iterrows():
        sector_name = str(row.get("板块名称", row.get("名称", ""))).strip()
        sector_code = str(row.get("板块代码", row.get("代码", ""))).strip()
        if not sector_name:
            continue
        try:
            spot = ak.stock_board_concept_spot_em(symbol=sector_code or sector_name)
            frames.append(
                _standardize_spot_table(
                    spot,
                    sector_name=sector_name,
                    sector_code=sector_code,
                    sector_type="概念板块",
                    data_source="akshare.stock_board_concept_spot_em",
                )
            )
        except Exception as exc:
            logging.exception("Concept spot interface failed: %s: %s", sector_name, exc)
        time.sleep(0.2)

    data = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=DISPLAY_COLUMNS)
    logging.info("Concept sector realtime status: %s rows.", len(data))
    return _attach_status(data, "真实数据", False, "", _latest_update_time(data))


def fetch_sector_fund_flow() -> pd.DataFrame:
    """Fetch sector fund-flow data from AkShare and standardize it."""
    frames: list[pd.DataFrame] = []
    errors: list[str] = []

    for sector_type, ak_sector_type in (("行业板块", "行业资金流"), ("概念板块", "概念资金流")):
        try:
            raw = ak.stock_sector_fund_flow_rank(indicator="今日", sector_type=ak_sector_type)
            standardized = _standardize_fund_flow_rank(raw, sector_type)
            frames.append(standardized)
            logging.info("Fund-flow interface status: %s %s rows.", sector_type, len(standardized))
        except Exception as exc:
            errors.append(f"{sector_type}: {exc}")
            logging.exception("Fund-flow interface failed: %s: %s", sector_type, exc)
        time.sleep(0.4)

    if not frames:
        return _empty_dashboard_data("资金流接口失败", False, " | ".join(errors))

    data = pd.concat(frames, ignore_index=True)
    return _attach_status(data, "真实资金流", False, " | ".join(errors), _latest_update_time(data))


def fetch_sector_components_realtime(sector_name: str | None = None, sector_code: str | None = None) -> pd.DataFrame:
    """Fetch component stocks for one selected sector only."""
    sector_name = (sector_name or "").strip()
    sector_code = (sector_code or "").strip()
    symbol = sector_code or sector_name
    if not symbol:
        return _empty_components()

    attempts = [
        ("行业板块", ak.stock_board_industry_cons_em, "akshare.stock_board_industry_cons_em"),
        ("概念板块", ak.stock_board_concept_cons_em, "akshare.stock_board_concept_cons_em"),
    ]
    errors: list[str] = []

    for sector_type, func, source in attempts:
        try:
            raw = func(symbol=symbol)
            components = _standardize_component_data(raw, sector_name or symbol, sector_type, source)
            if not components.empty:
                logging.info("Sector components fetched: %s %s rows.", symbol, len(components))
                return components
        except Exception as exc:
            errors.append(f"{source}: {exc}")
            logging.exception("Sector components interface failed: %s %s: %s", source, symbol, exc)
        time.sleep(0.2)

    logging.info("Sector components unavailable: %s errors=%s.", symbol, " | ".join(errors))
    return _empty_components()


def merge_sector_market_and_fund_flow(market_data: pd.DataFrame, fund_flow_data: pd.DataFrame) -> pd.DataFrame:
    """Merge market data with fund-flow data by sector name and type."""
    try:
        if market_data.empty and fund_flow_data.empty:
            logging.info("Data merge status: both market and fund-flow data are empty.")
            return pd.DataFrame(columns=DISPLAY_COLUMNS + STATUS_COLUMNS)
        if market_data.empty:
            logging.info("Data merge status: market empty, using fund-flow data only.")
            return standardize_sector_columns(fund_flow_data)
        if fund_flow_data.empty:
            logging.info("Data merge status: fund-flow empty, using market data only.")
            return standardize_sector_columns(market_data)

        fund_columns = [
            "sector_name",
            "sector_type",
            "net_inflow",
            "main_net_inflow",
            "super_large_net_inflow",
            "large_net_inflow",
            "medium_net_inflow",
            "small_net_inflow",
            "leading_stock_name",
            "leading_stock_code",
        ]
        merged = market_data.drop(columns=[column for column in STATUS_COLUMNS if column in market_data.columns])
        flow = fund_flow_data.loc[:, [column for column in fund_columns if column in fund_flow_data.columns]]
        merged = merged.merge(flow, on=["sector_name", "sector_type"], how="left", suffixes=("", "_flow"))

        for column in fund_columns[2:]:
            flow_column = f"{column}_flow"
            if flow_column in merged.columns:
                merged[column] = merged[flow_column].combine_first(merged.get(column))
                merged = merged.drop(columns=[flow_column])

        merged = standardize_sector_columns(merged)
        logging.info("Data merge status: %s rows.", len(merged))
        return _attach_status(merged, "真实数据", False, "", _latest_update_time(merged))
    except Exception as exc:
        logging.exception("Data merge failed: %s", exc)
        return standardize_sector_columns(market_data)


def standardize_sector_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure dashboard columns exist and have consistent numeric types."""
    data = df.copy() if df is not None else pd.DataFrame()
    for column in DISPLAY_COLUMNS + STATUS_COLUMNS:
        if column not in data.columns:
            data[column] = pd.NA if column not in {"sector_name", "sector_type", "data_source"} else ""

    for column in _sector_numeric_columns():
        data[column] = pd.to_numeric(data[column], errors="coerce")

    data = data.drop_duplicates(subset=["sector_name", "sector_type"], keep="first")
    data = data.sort_values("change_pct", ascending=False, na_position="last").reset_index(drop=True)
    data["rank"] = range(1, len(data) + 1)
    return data.loc[:, DISPLAY_COLUMNS + STATUS_COLUMNS]


def get_realtime_sector_dashboard_data(use_mock_fallback: bool = False) -> pd.DataFrame:
    """Return dashboard-ready sector data from real public data sources only."""
    errors: list[str] = []
    frames: list[pd.DataFrame] = []

    industry = fetch_realtime_industry_sector_data()
    concept = fetch_realtime_concept_sector_data()
    if not industry.empty:
        frames.append(industry)
    else:
        errors.append(str(industry.attrs.get("error_message", "行业板块为空")))
    if not concept.empty:
        frames.append(concept)
    else:
        errors.append(str(concept.attrs.get("error_message", "概念板块为空")))

    market = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=DISPLAY_COLUMNS)
    fund_flow = fetch_sector_fund_flow()
    merged = merge_sector_market_and_fund_flow(market, fund_flow)

    if len(merged) > 0:
        logging.info("Latest realtime data update: %s.", _latest_update_time(merged))
        return _attach_status(merged, "真实数据", False, " | ".join(errors), _latest_update_time(merged))

    if use_mock_fallback:
        mock_data = generate_mock_realtime_sector_data()
        logging.info("Fallback status: using mock data, errors=%s.", " | ".join(errors))
        return _attach_status(mock_data, "模拟数据 fallback", True, " | ".join(errors), now_china().strftime("%Y-%m-%d %H:%M:%S"))

    logging.info("Real data unavailable. Mock fallback disabled. errors=%s.", " | ".join(errors))
    return _empty_dashboard_data("真实数据获取失败", False, " | ".join(errors))


def generate_mock_realtime_sector_data(seed: int | None = None) -> pd.DataFrame:
    """Generate simulated realtime sector rows with stable dashboard columns."""
    try:
        rng = random.Random(seed if seed is not None else int(now_china().timestamp()) // 15)
        update_time = now_china().strftime("%Y-%m-%d %H:%M:%S")
        rows = []
        all_sectors = [("行业板块", name) for name in INDUSTRY_SECTORS]
        all_sectors.extend(("概念板块", name) for name in CONCEPT_SECTORS)

        for index, (sector_type, sector_name) in enumerate(all_sectors, start=1):
            change_pct = round(rng.uniform(-4.5, 6.5), 2)
            latest_price = round(rng.uniform(800, 4500), 2)
            turnover = round(rng.uniform(8, 650) * 100_000_000, 2)
            volume = round(rng.uniform(0.5, 90) * 100_000_000, 2)
            net_inflow = round(rng.uniform(-45, 55) * 100_000_000, 2)
            main_net_inflow = round(net_inflow * rng.uniform(0.35, 0.9), 2)
            super_large_net_inflow = round(main_net_inflow * rng.uniform(0.3, 0.7), 2)
            large_net_inflow = round(main_net_inflow - super_large_net_inflow, 2)
            medium_net_inflow = round(rng.uniform(-10, 12) * 100_000_000, 2)
            small_net_inflow = round(net_inflow - main_net_inflow - medium_net_inflow, 2)
            leading_name, leading_code = rng.choice(LEADING_STOCKS)
            stock_count = rng.randint(35, 180)
            rising_count = max(0, min(stock_count, int(stock_count * (0.5 + change_pct / 16))))

            rows.append(
                {
                    "rank": index,
                    "sector_code": f"RT{index:04d}",
                    "sector_name": sector_name,
                    "sector_type": sector_type,
                    "latest_price": latest_price,
                    "change_pct": change_pct,
                    "change_amount": round(latest_price * change_pct / 100, 2),
                    "turnover": turnover,
                    "volume": volume,
                    "turnover_rate": round(rng.uniform(0.8, 12.5), 2),
                    "net_inflow": net_inflow,
                    "main_net_inflow": main_net_inflow,
                    "super_large_net_inflow": super_large_net_inflow,
                    "large_net_inflow": large_net_inflow,
                    "medium_net_inflow": medium_net_inflow,
                    "small_net_inflow": small_net_inflow,
                    "rising_stock_count": rising_count,
                    "falling_stock_count": stock_count - rising_count,
                    "leading_stock_name": leading_name,
                    "leading_stock_code": leading_code,
                    "leading_stock_change_pct": round(change_pct + rng.uniform(2, 8), 2),
                    "update_time": update_time,
                    "data_source": "模拟数据",
                }
            )
        return pd.DataFrame(rows).loc[:, DISPLAY_COLUMNS]
    except Exception as exc:
        logging.exception("Mock realtime sector data generation failed: %s", exc)
        return pd.DataFrame(columns=DISPLAY_COLUMNS)


def validate_realtime_columns(data: pd.DataFrame) -> list[str]:
    """Return required dashboard columns missing from a DataFrame."""
    return [column for column in DISPLAY_COLUMNS if column not in data.columns]


def filter_and_sort_sector_data(
    data: pd.DataFrame,
    sector_type: str = "全部",
    search_text: str = "",
    sort_field: str = "change_pct",
    ascending: bool = False,
    min_turnover_yi: float = 0.0,
    min_net_inflow_yi: float = -1000.0,
    change_pct_range: tuple[float, float] = (-10.0, 10.0),
) -> pd.DataFrame:
    """Apply dashboard filters and sorting to sector data."""
    try:
        if data.empty:
            return pd.DataFrame(columns=DISPLAY_COLUMNS)
        filtered = data.copy()
        if sector_type != "全部":
            filtered = filtered[filtered["sector_type"] == sector_type]
        if search_text:
            filtered = filtered[filtered["sector_name"].astype(str).str.contains(search_text, case=False, na=False)]

        filtered["turnover"] = pd.to_numeric(filtered["turnover"], errors="coerce")
        filtered["net_inflow"] = pd.to_numeric(filtered["net_inflow"], errors="coerce")
        filtered["change_pct"] = pd.to_numeric(filtered["change_pct"], errors="coerce")
        filtered = filtered[filtered["turnover"] >= min_turnover_yi * 100_000_000]
        filtered = filtered[filtered["net_inflow"] >= min_net_inflow_yi * 100_000_000]
        filtered = filtered[(filtered["change_pct"] >= change_pct_range[0]) & (filtered["change_pct"] <= change_pct_range[1])]

        if sort_field in filtered.columns:
            filtered = filtered.sort_values(sort_field, ascending=ascending, na_position="last")
        filtered = filtered.reset_index(drop=True)
        filtered["rank"] = range(1, len(filtered) + 1)
        return filtered.loc[:, DISPLAY_COLUMNS]
    except Exception as exc:
        logging.exception("Realtime sector data filter/sort failed: %s", exc)
        return pd.DataFrame(columns=DISPLAY_COLUMNS)


def save_realtime_snapshot(data: pd.DataFrame, output_dir: Path = OUTPUT_DIR) -> tuple[Path, Path]:
    """Save current full sector data snapshot and latest snapshot."""
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = now_china().strftime("%Y-%m-%d_%H%M%S")
    snapshot_path = output_dir / f"realtime_sector_snapshot_{timestamp}.csv"
    latest_path = output_dir / "latest_realtime_sector_snapshot.csv"
    data.to_csv(snapshot_path, index=False, encoding="utf-8-sig")
    data.to_csv(latest_path, index=False, encoding="utf-8-sig")
    return snapshot_path, latest_path


def save_filtered_sector_snapshot(data: pd.DataFrame, output_dir: Path = OUTPUT_DIR) -> Path:
    """Save current filtered sector rows."""
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"realtime_sector_filtered_{now_china():%Y-%m-%d_%H%M%S}.csv"
    data.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def save_sector_components_snapshot(data: pd.DataFrame, output_dir: Path = OUTPUT_DIR) -> tuple[Path, Path]:
    """Save selected sector component rows and latest component snapshot."""
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"realtime_sector_components_{now_china():%Y-%m-%d_%H%M%S}.csv"
    latest_path = output_dir / "latest_realtime_sector_components.csv"
    data.to_csv(path, index=False, encoding="utf-8-sig")
    data.to_csv(latest_path, index=False, encoding="utf-8-sig")
    return path, latest_path


def save_page_summary(summary: str, output_dir: Path = OUTPUT_DIR) -> Path:
    """Save a plain text page summary."""
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"realtime_sector_page_summary_{now_china():%Y-%m-%d_%H%M%S}.md"
    path.write_text(summary, encoding="utf-8")
    return path


def to_csv_bytes(data: pd.DataFrame) -> bytes:
    """Convert a DataFrame to UTF-8-SIG CSV bytes for Streamlit download."""
    return data.to_csv(index=False).encode("utf-8-sig")


def _standardize_spot_table(spot: pd.DataFrame, sector_name: str, sector_code: str, sector_type: str, data_source: str) -> pd.DataFrame:
    """Convert AkShare spot item/value table to one dashboard row."""
    values = {}
    if not spot.empty and {"item", "value"}.issubset(spot.columns):
        values = dict(zip(spot["item"].astype(str), spot["value"]))
    row = {
        "rank": pd.NA,
        "sector_code": sector_code,
        "sector_name": sector_name,
        "sector_type": sector_type,
        "latest_price": values.get("最新", pd.NA),
        "change_pct": values.get("涨跌幅", pd.NA),
        "change_amount": values.get("涨跌额", pd.NA),
        "turnover": values.get("成交额", pd.NA),
        "volume": values.get("成交量", pd.NA),
        "turnover_rate": values.get("换手率", pd.NA),
        "net_inflow": pd.NA,
        "main_net_inflow": pd.NA,
        "super_large_net_inflow": pd.NA,
        "large_net_inflow": pd.NA,
        "medium_net_inflow": pd.NA,
        "small_net_inflow": pd.NA,
        "rising_stock_count": pd.NA,
        "falling_stock_count": pd.NA,
        "leading_stock_name": "",
        "leading_stock_code": "",
        "leading_stock_change_pct": pd.NA,
        "update_time": now_china().strftime("%Y-%m-%d %H:%M:%S"),
        "data_source": data_source,
    }
    return pd.DataFrame([row]).loc[:, DISPLAY_COLUMNS]


def _standardize_ths_industry_summary(raw: pd.DataFrame) -> pd.DataFrame:
    """Convert TongHuaShun industry summary rows to dashboard rows.

    TongHuaShun returns total amount and net inflow in hundred-million yuan.
    The dashboard stores amount fields in yuan, then displays them in wan.
    """
    if raw.empty:
        return pd.DataFrame(columns=DISPLAY_COLUMNS)

    update_time = now_china().strftime("%Y-%m-%d %H:%M:%S")
    rows = pd.DataFrame(
        {
            "rank": _pick(raw, ["序号"]),
            "sector_code": "",
            "sector_name": _pick(raw, ["板块"]),
            "sector_type": "行业板块",
            "latest_price": _pick(raw, ["均价"]),
            "change_pct": _pick(raw, ["涨跌幅"]),
            "change_amount": pd.NA,
            "turnover": pd.to_numeric(_pick(raw, ["总成交额"]), errors="coerce") * 100_000_000,
            "volume": pd.to_numeric(_pick(raw, ["总成交量"]), errors="coerce") * 10_000,
            "turnover_rate": pd.NA,
            "net_inflow": pd.to_numeric(_pick(raw, ["净流入"]), errors="coerce") * 100_000_000,
            "main_net_inflow": pd.to_numeric(_pick(raw, ["净流入"]), errors="coerce") * 100_000_000,
            "super_large_net_inflow": pd.NA,
            "large_net_inflow": pd.NA,
            "medium_net_inflow": pd.NA,
            "small_net_inflow": pd.NA,
            "rising_stock_count": _pick(raw, ["上涨家数"]),
            "falling_stock_count": _pick(raw, ["下跌家数"]),
            "leading_stock_name": _pick(raw, ["领涨股"]),
            "leading_stock_code": "",
            "leading_stock_change_pct": _pick(raw, ["领涨股-涨跌幅"]),
            "update_time": update_time,
            "data_source": "akshare.stock_board_industry_summary_ths",
        }
    )
    return standardize_sector_columns(rows)


def _standardize_fund_flow_rank(raw: pd.DataFrame, sector_type: str) -> pd.DataFrame:
    """Convert AkShare sector fund-flow ranking data to dashboard rows."""
    if raw.empty:
        return pd.DataFrame(columns=DISPLAY_COLUMNS)
    update_time = now_china().strftime("%Y-%m-%d %H:%M:%S")
    rows = pd.DataFrame(
        {
            "rank": raw.get("序号", pd.Series(range(1, len(raw) + 1))),
            "sector_code": "",
            "sector_name": _pick(raw, ["名称"]),
            "sector_type": sector_type,
            "latest_price": pd.NA,
            "change_pct": _pick(raw, ["今日涨跌幅"]),
            "change_amount": pd.NA,
            "turnover": pd.NA,
            "volume": pd.NA,
            "turnover_rate": pd.NA,
            "net_inflow": _pick(raw, ["今日主力净流入-净额"]),
            "main_net_inflow": _pick(raw, ["今日主力净流入-净额"]),
            "super_large_net_inflow": _pick(raw, ["今日超大单净流入-净额"]),
            "large_net_inflow": _pick(raw, ["今日大单净流入-净额"]),
            "medium_net_inflow": _pick(raw, ["今日中单净流入-净额"]),
            "small_net_inflow": _pick(raw, ["今日小单净流入-净额"]),
            "rising_stock_count": pd.NA,
            "falling_stock_count": pd.NA,
            "leading_stock_name": _pick(raw, ["今日主力净流入最大股"]),
            "leading_stock_code": "",
            "leading_stock_change_pct": pd.NA,
            "update_time": update_time,
            "data_source": "akshare.stock_sector_fund_flow_rank",
        }
    )
    return standardize_sector_columns(rows)


def _standardize_component_data(raw: pd.DataFrame, sector_name: str, sector_type: str, data_source: str) -> pd.DataFrame:
    """Standardize AkShare sector component rows."""
    if raw.empty:
        return _empty_components()
    rows = pd.DataFrame(
        {
            "rank": range(1, len(raw) + 1),
            "stock_code": _pick(raw, ["代码"]).map(_normalize_code),
            "stock_name": _pick(raw, ["名称"]).astype(str),
            "latest_price": _pick(raw, ["最新价"]),
            "change_pct": _pick(raw, ["涨跌幅"]),
            "change_amount": _pick(raw, ["涨跌额"]),
            "turnover": _pick(raw, ["成交额"]),
            "volume": _pick(raw, ["成交量"]),
            "turnover_rate": _pick(raw, ["换手率"]),
            "net_inflow": pd.NA,
            "main_net_inflow": pd.NA,
            "sector_name": sector_name,
            "sector_type": sector_type,
            "update_time": now_china().strftime("%Y-%m-%d %H:%M:%S"),
            "data_source": data_source,
        }
    )
    for column in ["latest_price", "change_pct", "change_amount", "turnover", "volume", "turnover_rate", "net_inflow", "main_net_inflow"]:
        rows[column] = pd.to_numeric(rows[column], errors="coerce")
    rows = rows.sort_values("change_pct", ascending=False, na_position="last").reset_index(drop=True)
    rows["rank"] = range(1, len(rows) + 1)
    return rows.loc[:, COMPONENT_COLUMNS]


def _empty_components() -> pd.DataFrame:
    """Return empty component DataFrame."""
    return pd.DataFrame(columns=COMPONENT_COLUMNS)


def _pick(data: pd.DataFrame, names: list[str]) -> pd.Series:
    """Return the first existing column from names or an NA series."""
    for name in names:
        if name in data.columns:
            return data[name]
    return pd.Series([pd.NA] * len(data), index=data.index)


def _attach_status(data: pd.DataFrame, data_status: str, used_fallback: bool, error_message: str, real_update_time: str) -> pd.DataFrame:
    """Attach dashboard status columns and attrs."""
    result = standardize_sector_columns(data)
    result["data_status"] = data_status
    result["used_fallback"] = used_fallback
    result["error_message"] = error_message
    result["real_update_time"] = real_update_time
    result.attrs["data_status"] = data_status
    result.attrs["used_fallback"] = used_fallback
    result.attrs["error_message"] = error_message
    result.attrs["real_update_time"] = real_update_time
    return result


def _empty_dashboard_data(data_status: str, used_fallback: bool, error_message: str) -> pd.DataFrame:
    """Return an empty dashboard DataFrame carrying status metadata."""
    data = pd.DataFrame(columns=DISPLAY_COLUMNS)
    data.attrs["data_status"] = data_status
    data.attrs["used_fallback"] = used_fallback
    data.attrs["error_message"] = error_message
    data.attrs["real_update_time"] = ""
    return data


def _latest_update_time(data: pd.DataFrame) -> str:
    """Return latest update time from data rows."""
    if data.empty or "update_time" not in data.columns:
        return ""
    values = data["update_time"].dropna().astype(str)
    values = values[values != ""]
    return values.max() if not values.empty else ""


def _normalize_code(value: object) -> str:
    """Normalize stock code text."""
    if pd.isna(value):
        return ""
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    return text.zfill(6) if text.isdigit() else text


def _sector_numeric_columns() -> list[str]:
    """Return numeric dashboard columns."""
    return [
        "rank",
        "latest_price",
        "change_pct",
        "change_amount",
        "turnover",
        "volume",
        "turnover_rate",
        "net_inflow",
        "main_net_inflow",
        "super_large_net_inflow",
        "large_net_inflow",
        "medium_net_inflow",
        "small_net_inflow",
        "rising_stock_count",
        "falling_stock_count",
        "leading_stock_change_pct",
    ]
