# A股短线观察池系统

本项目包含两个互不影响的入口：

1. 每日收盘报告系统：收盘后生成观察池 Markdown/CSV，并通过 PushPlus 邮件推送。
2. 实时板块看板：本地 Streamlit 页面，用于按需查看板块行情、资金流、板块详情和成分股。

系统不提供自动下单，不接入券商交易接口，不输出买入指令。

## 每日收盘报告

运行命令：

```powershell
python main.py
```

输出目录：

- `reports/`
- `output/`

GitHub Actions 仍按原流程运行每日收盘报告，不依赖 Streamlit 看板。

## 实时板块看板

启动命令：

```powershell
streamlit run realtime_sector_dashboard.py
```

如果 `streamlit` 命令不可用，可以使用：

```powershell
python -m streamlit run realtime_sector_dashboard.py
```

看板功能：

- 实时板块总览
- 行业板块 / 概念板块 / 全部切换
- 排序、搜索、成交额过滤、资金净流入过滤、涨跌幅区间过滤
- 强势板块和弱势板块
- 板块详情区
- 选中板块后按需获取成分股
- 板块和成分股图表
- 全市场快照、筛选快照、成分股快照、页面摘要导出

## 依赖安装

```powershell
pip install -r requirements.txt
```

核心依赖：

- `akshare`
- `pandas`
- `requests`
- `streamlit`

Plotly 不是必需依赖。页面会优先使用 Plotly；如果不可用，则使用 Streamlit 原生图表 fallback。

## 数据源说明

实时看板优先使用 AkShare：

- 行业板块实时行情
- 概念板块实时行情
- 板块资金流
- 选中板块成分股

如果真实接口失败、为空、过慢或字段变化，页面会自动显示 fallback 或“暂无数据”，不会影响看板运行。

金额字段单位：

- 成交额：元
- 资金净流入：元
- 主力/超大单/大单/中单/小单净流入：元
- 成交量：股
- 涨跌幅、换手率：百分比数值

## 刷新间隔

默认刷新间隔为 60 秒。

可选：

- 15 秒
- 30 秒
- 60 秒
- 120 秒

非交易时段建议关闭自动刷新或使用较长间隔。页面不使用 `while True` 无限循环。

## 快照文件

实时看板可能生成：

- `output/realtime_sector_snapshot_YYYY-MM-DD_HHMMSS.csv`
- `output/latest_realtime_sector_snapshot.csv`
- `output/realtime_sector_filtered_YYYY-MM-DD_HHMMSS.csv`
- `output/realtime_sector_components_YYYY-MM-DD_HHMMSS.csv`
- `output/latest_realtime_sector_components.csv`
- `output/realtime_sector_page_summary_YYYY-MM-DD_HHMMSS.md`

## 与每日报告系统的区别

每日收盘报告：

- 入口：`python main.py`
- 用途：收盘后复盘和推送
- 输出：Markdown、CSV、PushPlus 邮件
- 自动化：GitHub Actions

实时板块看板：

- 入口：`streamlit run realtime_sector_dashboard.py`
- 用途：本地按需查看实时板块数据
- 输出：网页和手动快照
- 自动化：无，不参与每日推送

## 常见问题

页面空白：

1. 确认依赖已安装：`pip install -r requirements.txt`
2. 换端口运行：`streamlit run realtime_sector_dashboard.py --server.port 8502`
3. 查看日志：`logs/realtime_sector_dashboard_YYYY-MM-DD.log`

真实数据为空：

1. 检查网络和代理
2. 查看日志中的接口错误
3. 单独打印 AkShare 接口返回字段
4. 若字段变化，调整 `realtime_sector_data.py` 中的字段映射

资金流为空：

1. 查看日志中的 `Fund-flow interface failed`
2. 检查东方财富接口是否可访问
3. 等待一段时间后手动刷新

成分股为空：

1. 确认已选择具体板块
2. 查看日志中的 `Sector components interface failed`
3. 接口不可用时页面会显示“暂无成分股数据”

## 风险提示

- 数据来自公开财经数据源，可能存在延迟。
- 本页面仅用于个人观察和复盘。
- 不构成投资建议。
- 不提供自动下单。
- 不保证数据实时性和准确性。
- 交易前请以交易所、券商终端或官方数据为准。
