"""Local Streamlit dashboard for realtime A-share sector data."""

from __future__ import annotations

import pandas as pd
import streamlit as st

try:
    import plotly.express as px
except Exception:
    px = None

from realtime_config import (
    AMOUNT_UNIT_TEXT,
    DEFAULT_REFRESH_INTERVAL_SECONDS,
    REALTIME_CACHE_TTL_SECONDS,
    REFRESH_INTERVAL_OPTIONS,
    SECTOR_TYPE_OPTIONS,
    SORT_FIELD_OPTIONS,
    SORT_ORDER_OPTIONS,
    is_a_share_trading_time,
    now_china,
)
from realtime_sector_data import (
    COMPONENT_COLUMNS,
    fetch_sector_components_realtime,
    filter_and_sort_sector_data,
    get_realtime_sector_dashboard_data,
    save_filtered_sector_snapshot,
    save_page_summary,
    save_realtime_snapshot,
    save_sector_components_snapshot,
    setup_logging,
    to_csv_bytes,
    validate_realtime_columns,
)


st.set_page_config(page_title="A股实时板块数据看板", layout="wide")
setup_logging()

AMOUNT_COLUMNS = {
    "turnover",
    "net_inflow",
    "main_net_inflow",
    "super_large_net_inflow",
    "large_net_inflow",
    "medium_net_inflow",
    "small_net_inflow",
}


@st.cache_data(ttl=REALTIME_CACHE_TTL_SECONDS, show_spinner=False)
def _cached_dashboard_data(refresh_bucket: int) -> pd.DataFrame:
    """Fetch dashboard data with Streamlit cache protection."""
    return get_realtime_sector_dashboard_data(use_mock_fallback=False)


@st.cache_data(ttl=REALTIME_CACHE_TTL_SECONDS, show_spinner=False)
def _cached_components(sector_name: str, sector_code: str) -> pd.DataFrame:
    """Fetch selected sector components with cache protection."""
    return fetch_sector_components_realtime(sector_name=sector_name, sector_code=sector_code)


def main() -> None:
    """Render the Streamlit dashboard."""
    _init_state()
    st.title("A股实时板块数据看板")

    controls = _render_controls()
    _render_status_bar(controls["auto_refresh"], controls["refresh_interval"])

    if not is_a_share_trading_time():
        st.warning("当前非 A股连续竞价时段，数据可能不是实时更新。建议关闭自动刷新或使用较长间隔。")
    st.caption(AMOUNT_UNIT_TEXT)

    if controls["auto_refresh"]:

        @st.fragment(run_every=f"{controls['refresh_interval']}s")
        def auto_refresh_region() -> None:
            _render_data_region(controls)

        auto_refresh_region()
    else:
        _render_data_region(controls)

    _render_footer()


def _init_state() -> None:
    """Initialize dashboard session state."""
    defaults = {
        "auto_refresh": False,
        "refresh_interval": DEFAULT_REFRESH_INTERVAL_SECONDS,
        "manual_refresh_count": 0,
        "last_update_time": "尚未刷新",
        "data_status": "尚未刷新",
        "real_update_time": "尚未刷新",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _render_controls() -> dict[str, object]:
    """Render dashboard controls and return selected values."""
    st.subheader("控制区")
    with st.container(border=True):
        col1, col2, col3, col4 = st.columns([1, 1, 1, 1])
        auto_refresh = col1.toggle("自动刷新", key="auto_refresh")
        refresh_interval = col2.selectbox(
            "刷新间隔",
            REFRESH_INTERVAL_OPTIONS,
            index=REFRESH_INTERVAL_OPTIONS.index(st.session_state.refresh_interval),
            format_func=lambda value: f"{value} 秒",
            key="refresh_interval",
        )
        if col3.button("手动刷新", use_container_width=True):
            st.session_state.manual_refresh_count += 1
            _cached_dashboard_data.clear()
            _cached_components.clear()
            st.session_state.last_update_time = now_china().strftime("%Y-%m-%d %H:%M:%S")
        sector_type = col4.selectbox("板块类型", SECTOR_TYPE_OPTIONS)

        col5, col6, col7 = st.columns([1, 1, 2])
        sort_label = col5.selectbox("排序字段", list(SORT_FIELD_OPTIONS.keys()))
        sort_order_label = col6.selectbox("排序方式", list(SORT_ORDER_OPTIONS.keys()))
        search_text = col7.text_input("按板块名称搜索", placeholder="例如：半导体、AI、电力")

        col8, col9, col10 = st.columns([1, 1, 2])
        min_turnover_yi = col8.number_input("最少成交额（亿元）", min_value=0.0, value=0.0, step=10.0)
        min_net_inflow_yi = col9.number_input(
            "最少资金净流入（亿元）",
            min_value=-1000.0,
            value=-1000.0,
            step=5.0,
        )
        change_pct_range = col10.slider("涨跌幅区间（%）", -10.0, 10.0, (-10.0, 10.0), 0.1)

    return {
        "auto_refresh": auto_refresh,
        "refresh_interval": refresh_interval,
        "sector_type": sector_type,
        "sort_field": SORT_FIELD_OPTIONS[sort_label],
        "ascending": SORT_ORDER_OPTIONS[sort_order_label],
        "search_text": search_text,
        "min_turnover_yi": min_turnover_yi,
        "min_net_inflow_yi": min_net_inflow_yi,
        "change_pct_range": change_pct_range,
    }


def _render_status_bar(auto_refresh: bool, refresh_interval: int) -> None:
    """Render top status metrics."""
    current = now_china()
    trading = is_a_share_trading_time(current)
    cols = st.columns(8)
    cols[0].metric("当前日期", current.strftime("%Y-%m-%d"))
    cols[1].metric("当前时间", current.strftime("%H:%M:%S"))
    cols[2].metric("交易时段", "是" if trading else "否")
    cols[3].metric("最近更新", st.session_state.last_update_time)
    cols[4].metric("真实更新时间", st.session_state.real_update_time)
    cols[5].metric("数据源状态", st.session_state.data_status)
    cols[6].metric("自动刷新", "开启" if auto_refresh else "关闭")
    cols[7].metric("刷新间隔", f"{refresh_interval} 秒")


def _render_data_region(controls: dict[str, object]) -> None:
    """Render the refreshable data area."""
    refresh_bucket = int(now_china().timestamp() // max(int(controls["refresh_interval"]), 1))
    refresh_bucket += int(st.session_state.manual_refresh_count) * 100000

    with st.spinner("正在获取板块行情和资金流数据..."):
        raw_data = _cached_dashboard_data(refresh_bucket)

    st.session_state.last_update_time = now_china().strftime("%Y-%m-%d %H:%M:%S")
    st.session_state.data_status = _data_status(raw_data)
    st.session_state.real_update_time = _real_update_time(raw_data)

    if _used_fallback(raw_data):
        st.error("配置错误：当前页面不允许使用模拟数据，请检查实时数据开关。")
    elif not raw_data.empty:
        st.success("真实板块数据已获取。")
    else:
        st.error("暂无真实板块数据。AkShare 或公开数据源可能为空、过慢或暂时不可用。")

    error_message = _error_message(raw_data)
    if error_message:
        st.warning(f"接口提示：{error_message}")

    missing_columns = validate_realtime_columns(raw_data)
    if missing_columns:
        st.error(f"字段缺失：{', '.join(missing_columns)}")
        return
    if raw_data.empty:
        st.info("暂无数据")
        return

    filtered_data = filter_and_sort_sector_data(
        raw_data,
        sector_type=str(controls["sector_type"]),
        search_text=str(controls["search_text"]),
        sort_field=str(controls["sort_field"]),
        ascending=bool(controls["ascending"]),
        min_turnover_yi=float(controls["min_turnover_yi"]),
        min_net_inflow_yi=float(controls["min_net_inflow_yi"]),
        change_pct_range=controls["change_pct_range"],
    )
    if filtered_data.empty:
        st.info("暂无数据")
        return

    st.subheader("实时板块总览")
    st.dataframe(_display_table(filtered_data), use_container_width=True, hide_index=True, column_config=_column_config())

    _render_sector_charts(raw_data)
    _render_strong_sections(raw_data)
    _render_weak_sections(raw_data)

    selected_row = _render_sector_detail(raw_data, filtered_data)
    components = _render_components_area(selected_row)
    _render_snapshot_section(raw_data, filtered_data, components)


def _render_sector_charts(data: pd.DataFrame) -> None:
    """Render sector bar charts."""
    st.subheader("板块图表")
    col1, col2 = st.columns(2)
    _bar_chart(col1, "板块涨幅前 10", _top_rows(data, "change_pct", False), "sector_name", "change_pct")
    _bar_chart(col2, "板块资金净流入前 10", _top_rows(data, "net_inflow", False), "sector_name", "net_inflow")


def _render_strong_sections(data: pd.DataFrame) -> None:
    """Render strong sector tables."""
    st.subheader("强势板块区")
    col1, col2 = st.columns(2)
    col3, col4 = st.columns(2)
    _mini_table(col1, "涨幅前 10 板块", data, "change_pct", False)
    _mini_table(col2, "成交额前 10 板块", data, "turnover", False)
    _mini_table(col3, "资金净流入前 10 板块", data, "net_inflow", False)
    _mini_table(col4, "主力净流入前 10 板块", data, "main_net_inflow", False)


def _render_weak_sections(data: pd.DataFrame) -> None:
    """Render weak sector tables."""
    st.subheader("弱势板块区")
    col1, col2 = st.columns(2)
    _mini_table(col1, "跌幅前 10 板块", data, "change_pct", True)
    _mini_table(col2, "资金净流出前 10 板块", data, "net_inflow", True)


def _render_sector_detail(raw_data: pd.DataFrame, filtered_data: pd.DataFrame) -> pd.Series:
    """Render selected sector detail panel and return selected row."""
    st.subheader("板块详情区")
    options = filtered_data["sector_name"].dropna().astype(str).tolist()
    selected_name = st.selectbox("选择板块", options)
    selected_row = filtered_data[filtered_data["sector_name"].astype(str) == selected_name].iloc[0]

    with st.container(border=True):
        cols = st.columns(6)
        cols[0].metric("板块名称", _fmt_text(selected_row.get("sector_name")))
        cols[1].metric("板块类型", _fmt_text(selected_row.get("sector_type")))
        cols[2].metric("最新价", _fmt_number(selected_row.get("latest_price")))
        cols[3].metric("涨跌幅", _fmt_percent(selected_row.get("change_pct")))
        cols[4].metric("成交额", _fmt_amount(selected_row.get("turnover")))
        cols[5].metric("成交量", _fmt_number(selected_row.get("volume")))

        cols = st.columns(6)
        cols[0].metric("换手率", _fmt_percent(selected_row.get("turnover_rate")))
        cols[1].metric("资金净流入", _fmt_amount(selected_row.get("net_inflow")))
        cols[2].metric("主力净流入", _fmt_amount(selected_row.get("main_net_inflow")))
        cols[3].metric("超大单净流入", _fmt_amount(selected_row.get("super_large_net_inflow")))
        cols[4].metric("大单净流入", _fmt_amount(selected_row.get("large_net_inflow")))
        cols[5].metric("中单净流入", _fmt_amount(selected_row.get("medium_net_inflow")))

        cols = st.columns(6)
        cols[0].metric("小单净流入", _fmt_amount(selected_row.get("small_net_inflow")))
        cols[1].metric("上涨家数", _fmt_number(selected_row.get("rising_stock_count")))
        cols[2].metric("下跌家数", _fmt_number(selected_row.get("falling_stock_count")))
        cols[3].metric("领涨股", _fmt_text(selected_row.get("leading_stock_name")))
        cols[4].metric("领涨股涨跌幅", _fmt_percent(selected_row.get("leading_stock_change_pct")))
        cols[5].metric("数据更新时间", _fmt_text(selected_row.get("update_time")))

    return selected_row


def _render_components_area(selected_row: pd.Series) -> pd.DataFrame:
    """Render selected sector component stock area."""
    st.subheader("成分股数据")
    sector_name = str(selected_row.get("sector_name", "")).strip()
    sector_code = str(selected_row.get("sector_code", "")).strip()
    with st.spinner("正在获取选中板块成分股..."):
        components = _cached_components(sector_name, sector_code)

    if components.empty:
        st.info("暂无成分股数据")
        return components

    col1, col2 = st.columns(2)
    _mini_component_table(col1, "成分股涨幅前 10", components, "change_pct", False)
    _mini_component_table(col2, "成分股跌幅前 10", components, "change_pct", True)
    col3, col4 = st.columns(2)
    _mini_component_table(col3, "成分股成交额前 10", components, "turnover", False)
    _mini_component_table(col4, "成分股资金净流入前 10", components, "net_inflow", False)

    st.subheader("成分股图表")
    chart1, chart2 = st.columns(2)
    _bar_chart(chart1, "成分股涨跌幅前 10", _top_rows(components, "change_pct", False), "stock_name", "change_pct")
    _bar_chart(chart2, "成分股成交额前 10", _top_rows(components, "turnover", False), "stock_name", "turnover")

    st.subheader("完整成分股表格")
    st.dataframe(_display_table(components), use_container_width=True, hide_index=True)
    st.download_button(
        "导出该板块成分股 CSV",
        data=to_csv_bytes(components),
        file_name=f"realtime_sector_components_{sector_name}_{now_china():%Y-%m-%d_%H%M%S}.csv",
        mime="text/csv",
        use_container_width=True,
    )
    return components


def _render_snapshot_section(raw_data: pd.DataFrame, filtered_data: pd.DataFrame, components: pd.DataFrame) -> None:
    """Render snapshot save and download actions."""
    st.subheader("数据快照区")
    col1, col2, col3, col4 = st.columns(4)
    if col1.button("保存全市场板块快照", use_container_width=True):
        path, latest_path = save_realtime_snapshot(raw_data)
        st.success(f"已保存：{path.name}；最新：{latest_path.name}")
    if col2.button("保存筛选板块快照", use_container_width=True):
        path = save_filtered_sector_snapshot(filtered_data)
        st.success(f"已保存：{path.name}")
    if col3.button("保存成分股数据", use_container_width=True):
        if components.empty:
            st.warning("暂无成分股数据")
        else:
            path, latest_path = save_sector_components_snapshot(components)
            st.success(f"已保存：{path.name}；最新：{latest_path.name}")
    if col4.button("保存页面摘要", use_container_width=True):
        path = save_page_summary(_build_page_summary(raw_data, filtered_data, components))
        st.success(f"已保存：{path.name}")

    st.download_button(
        "导出当前筛选结果 CSV",
        data=to_csv_bytes(filtered_data),
        file_name=f"realtime_sector_filtered_{now_china():%Y-%m-%d_%H%M%S}.csv",
        mime="text/csv",
        use_container_width=True,
    )


def _mini_table(container, title: str, data: pd.DataFrame, sort_field: str, ascending: bool) -> None:
    """Render a compact top-10 sector table."""
    columns = ["sector_name", "sector_type", "change_pct", "turnover", "net_inflow", "main_net_inflow", "leading_stock_name"]
    table = _top_rows(data, sort_field, ascending).head(10)
    container.markdown(f"#### {title}")
    container.dataframe(_display_table(table.loc[:, columns]), use_container_width=True, hide_index=True)


def _mini_component_table(container, title: str, data: pd.DataFrame, sort_field: str, ascending: bool) -> None:
    """Render a compact component stock table."""
    columns = ["stock_code", "stock_name", "change_pct", "turnover", "net_inflow", "update_time"]
    table = _top_rows(data, sort_field, ascending).head(10)
    container.markdown(f"#### {title}")
    container.dataframe(_display_table(table.loc[:, columns]), use_container_width=True, hide_index=True)


def _bar_chart(container, title: str, data: pd.DataFrame, x_column: str, y_column: str) -> None:
    """Render Plotly bar chart with Streamlit fallback."""
    chart_data = data[[x_column, y_column]].copy()
    chart_data[y_column] = pd.to_numeric(chart_data[y_column], errors="coerce")
    if y_column in AMOUNT_COLUMNS:
        chart_data[y_column] = chart_data[y_column] / 10_000
        title = f"{title}（万）"
    chart_data = chart_data.dropna(subset=[y_column])
    container.markdown(f"#### {title}")
    if chart_data.empty:
        container.info("暂无数据")
        return
    if px is not None:
        fig = px.bar(chart_data, x=x_column, y=y_column)
        container.plotly_chart(fig, use_container_width=True)
    else:
        container.bar_chart(chart_data.set_index(x_column)[y_column])


def _top_rows(data: pd.DataFrame, sort_field: str, ascending: bool) -> pd.DataFrame:
    """Return top rows sorted by one numeric field."""
    table = data.copy()
    table[sort_field] = pd.to_numeric(table[sort_field], errors="coerce")
    return table.sort_values(sort_field, ascending=ascending, na_position="last").head(10)


def _display_table(data: pd.DataFrame) -> pd.DataFrame:
    """Return a display copy with missing fields shown as 暂无数据."""
    display = data.copy()
    for column in AMOUNT_COLUMNS:
        if column in display.columns:
            display[column] = pd.to_numeric(display[column], errors="coerce") / 10_000
    return display.where(pd.notna(display), "暂无数据")


def _column_config() -> dict:
    """Return Streamlit column formatting configuration."""
    return {
        "turnover": st.column_config.NumberColumn("turnover（万）", format="%.2f"),
        "volume": st.column_config.NumberColumn("volume（股）", format="%.0f"),
        "net_inflow": st.column_config.NumberColumn("net_inflow（万）", format="%.2f"),
        "main_net_inflow": st.column_config.NumberColumn("main_net_inflow（万）", format="%.2f"),
        "super_large_net_inflow": st.column_config.NumberColumn("super_large_net_inflow（万）", format="%.2f"),
        "large_net_inflow": st.column_config.NumberColumn("large_net_inflow（万）", format="%.2f"),
        "medium_net_inflow": st.column_config.NumberColumn("medium_net_inflow（万）", format="%.2f"),
        "small_net_inflow": st.column_config.NumberColumn("small_net_inflow（万）", format="%.2f"),
        "change_pct": st.column_config.NumberColumn("change_pct（%）", format="%.2f"),
        "turnover_rate": st.column_config.NumberColumn("turnover_rate（%）", format="%.2f"),
    }


def _build_page_summary(raw_data: pd.DataFrame, filtered_data: pd.DataFrame, components: pd.DataFrame) -> str:
    """Build a short page summary Markdown."""
    current = now_china().strftime("%Y-%m-%d %H:%M:%S")
    return "\n".join(
        [
            f"# 实时板块看板页面摘要 - {current}",
            f"- 数据源状态：{_data_status(raw_data)}",
            f"- 全市场板块数：{len(raw_data)}",
            f"- 当前筛选板块数：{len(filtered_data)}",
            f"- 当前成分股数：{len(components)}",
            "- 说明：仅用于个人观察和复盘，不构成投资建议，不提供自动下单。",
        ]
    )


def _data_status(data: pd.DataFrame) -> str:
    """Return status text from data."""
    if data.empty:
        return str(data.attrs.get("data_status", "暂无数据"))
    if "data_status" in data.columns:
        return str(data["data_status"].dropna().astype(str).iloc[0])
    return str(data.attrs.get("data_status", "未知"))


def _used_fallback(data: pd.DataFrame) -> bool:
    """Return whether fallback is active."""
    if data.empty:
        return bool(data.attrs.get("used_fallback", False))
    if "used_fallback" in data.columns:
        return bool(data["used_fallback"].dropna().iloc[0])
    return bool(data.attrs.get("used_fallback", False))


def _error_message(data: pd.DataFrame) -> str:
    """Return interface error message from data metadata."""
    if data.empty:
        return str(data.attrs.get("error_message", ""))
    if "error_message" in data.columns:
        values = data["error_message"].dropna().astype(str)
        values = values[values != ""]
        return values.iloc[0] if not values.empty else ""
    return str(data.attrs.get("error_message", ""))


def _real_update_time(data: pd.DataFrame) -> str:
    """Return latest real update time from data."""
    if data.empty:
        return str(data.attrs.get("real_update_time", "无"))
    if "real_update_time" in data.columns:
        values = data["real_update_time"].dropna().astype(str)
        values = values[values != ""]
        return values.max() if not values.empty else "无"
    return str(data.attrs.get("real_update_time", "无"))


def _fmt_text(value: object) -> str:
    """Format text for metrics."""
    if pd.isna(value) or str(value).strip() == "":
        return "暂无数据"
    return str(value)


def _fmt_number(value: object) -> str:
    """Format plain number."""
    number = pd.to_numeric(value, errors="coerce")
    return "暂无数据" if pd.isna(number) else f"{number:,.2f}"


def _fmt_percent(value: object) -> str:
    """Format percent number."""
    number = pd.to_numeric(value, errors="coerce")
    return "暂无数据" if pd.isna(number) else f"{number:.2f}%"


def _fmt_amount(value: object) -> str:
    """Format yuan amount into ten-thousand yuan text."""
    number = pd.to_numeric(value, errors="coerce")
    return "暂无数据" if pd.isna(number) else f"{number / 10_000:.2f} 万"


def _render_footer() -> None:
    """Render required bottom notes."""
    st.divider()
    st.caption("数据来自公开财经数据源，可能存在延迟。")
    st.caption("本页面仅用于个人观察和复盘。")
    st.caption("不构成投资建议。")
    st.caption("不提供自动下单。")
    st.caption("不保证数据实时性和准确性。")
    st.caption("交易前请以交易所、券商终端或官方数据为准。")


if __name__ == "__main__":
    main()
