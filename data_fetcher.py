"""A-share market data fetcher.

Phase 2 uses AkShare to fetch market data only. This module does not contain
trading, order placement, or buy/sell recommendation logic.
"""

from pathlib import Path

import akshare as ak
import pandas as pd


RAW_MARKET_DATA_FILE = "raw_market_data.csv"
TARGET_COLUMNS = ["代码", "名称", "最新价", "涨跌幅", "成交额", "成交量", "换手率"]
CORE_COLUMNS = ["代码", "名称", "最新价", "涨跌幅", "成交额", "成交量"]
DAILY_SAMPLE_STOCKS = {
    "sz000001": ("000001", "平安银行"),
    "sh600519": ("600519", "贵州茅台"),
    "sz300750": ("300750", "宁德时代"),
}


def fetch_a_stock_market_data() -> pd.DataFrame:
    """Fetch real-time沪深京 A-share market data from AkShare.

    Eastmoney is preferred because it includes turnover rate. Sina is used as a
    fallback because it can still verify local data fetching when Eastmoney is
    unreachable from the current network.
    """
    errors: list[str] = []

    for api_name, api_func in (
        ("stock_zh_a_spot_em", ak.stock_zh_a_spot_em),
        ("stock_zh_a_spot", ak.stock_zh_a_spot),
        ("stock_zh_a_daily_sample", _fetch_sample_daily_data),
    ):
        try:
            market_data = api_func()
            market_data.attrs["source_api"] = api_name
            break
        except Exception as exc:
            errors.append(f"{api_name}: {exc}")
    else:
        message = (
            "AkShare行情接口调用失败。"
            "请检查网络连接、代理设置、AkShare版本，或稍后重试。"
            f"接口错误详情：{' | '.join(errors)}"
        )
        raise RuntimeError(message)

    if market_data.empty:
        raise RuntimeError("AkShare行情接口返回了空数据，请稍后重试。")

    missing_columns = [column for column in CORE_COLUMNS if column not in market_data.columns]
    if missing_columns:
        raise RuntimeError(f"AkShare返回字段缺失：{', '.join(missing_columns)}")

    for column in TARGET_COLUMNS:
        if column not in market_data.columns:
            market_data[column] = pd.NA

    return market_data


def _fetch_sample_daily_data() -> pd.DataFrame:
    """Fetch latest daily rows for a small fixed sample when spot APIs fail."""
    rows: list[dict[str, object]] = []

    for ak_symbol, (code, name) in DAILY_SAMPLE_STOCKS.items():
        daily_data = ak.stock_zh_a_daily(symbol=ak_symbol)
        if len(daily_data) < 2:
            raise RuntimeError(f"{ak_symbol} 日线数据不足，无法计算涨跌幅。")

        latest = daily_data.iloc[-1]
        previous = daily_data.iloc[-2]
        previous_close = float(previous["close"])
        change_percent = 0.0
        if previous_close != 0:
            change_percent = (float(latest["close"]) - previous_close) / previous_close * 100

        rows.append(
            {
                "代码": code,
                "名称": name,
                "交易日期": latest["date"],
                "最新价": float(latest["close"]),
                "涨跌幅": round(change_percent, 2),
                "成交额": float(latest["amount"]),
                "成交量": float(latest["volume"]),
                "换手率": round(float(latest["turnover"]) * 100, 2),
            }
        )

    return pd.DataFrame(rows)


def save_raw_market_data(market_data: pd.DataFrame, output_dir: Path) -> Path:
    """Save the raw AkShare result to output/raw_market_data.csv."""
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / RAW_MARKET_DATA_FILE
    market_data.to_csv(output_path, index=False, encoding="utf-8-sig")
    return output_path
