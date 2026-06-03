"""Configuration for the local realtime sector dashboard.

This file is only used by ``realtime_sector_dashboard.py`` and
``realtime_sector_data.py``. It does not affect the daily close report,
PushPlus delivery, GitHub Actions, or any trading behavior.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from pathlib import Path


# Project paths
BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
LOG_DIR = BASE_DIR / "logs"

# Beijing time, used by trading-hour checks and snapshot filenames.
CHINA_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")

# Dashboard refresh and cache settings.
REFRESH_INTERVAL_OPTIONS = [15, 30, 60, 120]
DEFAULT_REFRESH_INTERVAL_SECONDS = 60
REALTIME_CACHE_TTL_SECONDS = 60

# Limit the number of sector spot interfaces queried per type. This avoids
# frequent or excessive public data-source requests.
REALTIME_SPOT_LIMIT_PER_TYPE = 20

# Unit note shown on the dashboard. Raw data and exported CSV still keep the
# original yuan values; the dashboard display converts amount fields to wan.
AMOUNT_UNIT_TEXT = "金额字段显示单位：万；成交量单位：股；涨跌幅/换手率单位：%"

# UI options used by realtime_sector_dashboard.py.
SECTOR_TYPE_OPTIONS = ["全部", "行业板块", "概念板块"]
SORT_FIELD_OPTIONS = {
    "涨跌幅": "change_pct",
    "成交额": "turnover",
    "成交量": "volume",
    "资金净流入": "net_inflow",
    "主力净流入": "main_net_inflow",
    "换手率": "turnover_rate",
}
SORT_ORDER_OPTIONS = {"降序": False, "升序": True}

# Standard display fields for the sector overview table.
DISPLAY_COLUMNS = [
    "rank",
    "sector_code",
    "sector_name",
    "sector_type",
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
    "leading_stock_name",
    "leading_stock_code",
    "leading_stock_change_pct",
    "update_time",
    "data_source",
]


def now_china() -> datetime:
    """Return the current Beijing time."""
    return datetime.now(CHINA_TZ)


def is_a_share_trading_time(moment: datetime | None = None) -> bool:
    """Return whether Beijing time is in A-share continuous auction hours."""
    current = moment.astimezone(CHINA_TZ) if moment else now_china()
    current_time = current.time()

    morning_open = time(9, 30)
    morning_close = time(11, 30)
    afternoon_open = time(13, 0)
    afternoon_close = time(15, 0)

    return (morning_open <= current_time <= morning_close) or (
        afternoon_open <= current_time <= afternoon_close
    )
