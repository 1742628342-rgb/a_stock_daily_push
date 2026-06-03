"""Rule-based news analyzer for the optional news module.

This module does not call any large model API. The score is only a news-impact
reference and must not be used as a direct buy decision.
"""

from pathlib import Path
import csv
import shutil


OUTPUT_DIR = Path(__file__).resolve().parent / "output"
GOOD_NEWS_CASH_OUT_KEYWORDS = ["再创新高", "连续上涨", "大涨", "涨停", "创新高", "强势拉升"]

NEWS_TYPE_RULES = [
    ("监管", ["监管", "处罚", "立案", "问询", "警示函", "通报批评"]),
    ("事故", ["事故", "爆炸", "火灾", "停产", "安全事件", "故障"]),
    ("制裁", ["制裁", "出口管制", "实体清单", "限制出口", "海外限制"]),
    ("减持", ["减持", "拟减持", "股东减持", "清仓式减持"]),
    ("增持", ["增持", "回购", "拟回购", "员工持股"]),
    ("并购", ["并购", "收购", "重组", "资产注入", "股权转让"]),
    ("业绩", ["业绩", "预增", "预减", "净利润", "营收", "亏损", "下滑"]),
    ("订单", ["订单", "中标", "合同", "采购", "供货", "框架协议"]),
    ("政策", ["政策", "支持", "补贴", "规划", "方案", "意见", "通知"]),
    ("涨价", ["涨价", "提价", "价格上涨", "报价上调"]),
]

SCORING_RULES = [
    ("政策支持", 20, ["政策支持", "支持政策", "政策", "规划", "补贴"]),
    ("业绩预增", 20, ["业绩预增", "预增", "净利润增长", "扭亏为盈"]),
    ("大额订单", 15, ["大额订单", "重大合同", "中标", "订单", "合同"]),
    ("行业涨价", 15, ["行业涨价", "涨价", "提价", "报价上调", "价格上涨"]),
    ("国产替代", 10, ["国产替代", "自主可控", "国产化"]),
    ("增持", 8, ["增持", "回购", "拟回购"]),
    ("普通合作", 5, ["合作", "战略合作", "签署合作"]),
    ("股东减持", -15, ["股东减持", "拟减持", "减持"]),
    ("业绩下滑", -20, ["业绩下滑", "预减", "净利润下降", "亏损"]),
    ("监管处罚", -25, ["监管处罚", "处罚", "立案", "警示函"]),
    ("重大事故", -30, ["重大事故", "事故", "爆炸", "火灾", "停产"]),
    ("海外制裁", -20, ["海外制裁", "制裁", "实体清单", "出口管制"]),
    ("产品降价", -15, ["产品降价", "降价", "价格下调"]),
    ("限售解禁压力", -10, ["限售解禁", "解禁压力", "解禁"]),
]

NEUTRAL_RULES = [
    ("普通调研", ["调研", "机构调研", "投资者关系活动"]),
    ("常规会议", ["会议", "论坛", "交流会", "说明会"]),
    ("重复旧闻", ["重复", "旧闻", "此前报道"]),
    ("概念性新闻", ["概念", "主题", "传闻"]),
]


def analyze_news(news_list: list[dict[str, str]]) -> list[dict[str, str | int]]:
    """Analyze news items with deterministic keyword rules."""
    analyzed_news: list[dict[str, str | int]] = []
    try:
        for news_item in news_list:
            analysis = _analyze_one_news(news_item)
            analyzed_item: dict[str, str | int] = dict(news_item)
            analyzed_item.update(analysis)
            analyzed_news.append(analyzed_item)
    except Exception as exc:
        print(f"analyze_news failed: {exc}")
    return analyzed_news


def score_news(news_item: dict[str, str]) -> int:
    """Return the rule-based news score for one item."""
    try:
        return int(_analyze_one_news(news_item)["news_score"])
    except Exception as exc:
        print(f"score_news failed: {exc}")
        return 0


def save_analyzed_news(analyzed_news: list[dict[str, str | int]], date: str) -> Path:
    """Save analyzed news CSV files for the given date and latest snapshot."""
    output_path = OUTPUT_DIR / f"news_analyzed_{date}.csv"
    latest_path = OUTPUT_DIR / "latest_news_analyzed.csv"
    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        _write_csv(output_path, analyzed_news)
        shutil.copyfile(output_path, latest_path)
    except Exception as exc:
        print(f"save_analyzed_news failed: {exc}")
    return output_path


def _analyze_one_news(news_item: dict[str, str]) -> dict[str, str | int]:
    """Analyze one normalized news item."""
    text = _news_text(news_item)
    matched_score_rules = _matched_score_rules(text)
    score = sum(rule_score for _, rule_score in matched_score_rules)
    neutral_matches = _matched_neutral_rules(text)
    news_type = _classify_news_type(text, matched_score_rules, neutral_matches)
    impact_direction = _impact_direction(score, news_type, neutral_matches)
    impact_strength = _impact_strength(score)
    impact_scope = _impact_scope(news_item)
    short_term_validity = _short_term_validity(news_type, score)
    already_reflected = _is_already_reflected(text)
    cash_out_risk = _cash_out_risk(impact_direction, already_reflected)
    basis = _basis_text(matched_score_rules, neutral_matches, news_type)

    return {
        "新闻类型": news_type,
        "影响方向": impact_direction,
        "影响强度": impact_strength,
        "影响范围": impact_scope,
        "短线有效期": short_term_validity,
        "是否可能已经被市场提前反映": "是" if already_reflected else "否",
        "是否存在利好兑现风险": cash_out_risk,
        "判断依据": basis,
        "风险提示": _risk_warning(impact_direction, cash_out_risk),
        "news_score": score,
        "score": score,
        "sentiment": impact_direction,
        "analysis": basis,
    }


def _news_text(news_item: dict[str, str]) -> str:
    """Combine title and summary for keyword matching."""
    return f"{news_item.get('title', '')} {news_item.get('summary', '')}"


def _matched_score_rules(text: str) -> list[tuple[str, int]]:
    """Return all scoring rules matched by the text."""
    matches: list[tuple[str, int]] = []
    for rule_name, rule_score, keywords in SCORING_RULES:
        if any(keyword in text for keyword in keywords):
            matches.append((rule_name, rule_score))
    return matches


def _matched_neutral_rules(text: str) -> list[str]:
    """Return neutral rule names matched by the text."""
    matches: list[str] = []
    for rule_name, keywords in NEUTRAL_RULES:
        if any(keyword in text for keyword in keywords):
            matches.append(rule_name)
    return matches


def _classify_news_type(
    text: str,
    matched_score_rules: list[tuple[str, int]],
    neutral_matches: list[str],
) -> str:
    """Classify news into the requested categories."""
    for news_type, keywords in NEWS_TYPE_RULES:
        if any(keyword in text for keyword in keywords):
            return news_type

    if neutral_matches:
        return "普通新闻"
    if matched_score_rules:
        return "普通新闻"
    if text.strip():
        return "不确定"
    return "不确定"


def _impact_direction(score: int, news_type: str, neutral_matches: list[str]) -> str:
    """Convert score and type to impact direction."""
    if score > 0:
        return "利好"
    if score < 0:
        return "利空"
    if neutral_matches or news_type == "普通新闻":
        return "中性"
    return "不确定"


def _impact_strength(score: int) -> str:
    """Convert numeric score to impact strength."""
    absolute_score = abs(score)
    if absolute_score >= 25:
        return "强"
    if absolute_score >= 10:
        return "中"
    if absolute_score > 0:
        return "弱"
    return "无明显影响"


def _impact_scope(news_item: dict[str, str]) -> str:
    """Infer whether the news affects a stock, sector, or broad market."""
    related_stock = str(news_item.get("related_stock", "")).strip()
    related_sector = str(news_item.get("related_sector", "")).strip()
    if related_stock and related_sector:
        return "个股及板块"
    if related_stock:
        return "个股"
    if related_sector:
        return "板块"
    return "市场或不确定"


def _short_term_validity(news_type: str, score: int) -> str:
    """Estimate short-term validity for observation only."""
    if news_type in {"政策", "业绩", "订单", "并购", "制裁", "事故"}:
        return "3-5个交易日"
    if news_type in {"增持", "减持", "监管", "涨价"}:
        return "1-3个交易日"
    if score == 0:
        return "不确定"
    return "1-3个交易日"


def _is_already_reflected(text: str) -> bool:
    """Detect whether the news may already be reflected by price movement."""
    return any(keyword in text for keyword in GOOD_NEWS_CASH_OUT_KEYWORDS)


def _cash_out_risk(impact_direction: str, already_reflected: bool) -> str:
    """Return cash-out risk text for positive news."""
    if impact_direction == "利好" and already_reflected:
        return "兑现风险"
    if impact_direction == "利好":
        return "无"
    return "无"


def _basis_text(
    matched_score_rules: list[tuple[str, int]],
    neutral_matches: list[str],
    news_type: str,
) -> str:
    """Build a concise basis text."""
    if matched_score_rules:
        parts = [f"{name}({score:+d})" for name, score in matched_score_rules]
        return "命中规则：" + "；".join(parts)
    if neutral_matches:
        return "命中中性规则：" + "；".join(neutral_matches)
    if news_type == "不确定":
        return "不确定"
    return "无"


def _risk_warning(impact_direction: str, cash_out_risk: str) -> str:
    """Build risk warning text."""
    base_warning = "仅参考。"
    if impact_direction == "不确定":
        return "需确认；" + base_warning
    if cash_out_risk == "兑现风险":
        return cash_out_risk + "；" + base_warning
    return base_warning


def _write_csv(output_path: Path, rows: list[dict[str, str | int]]) -> None:
    """Write analyzed news rows with a stable CSV header."""
    fieldnames = [
        "news_id",
        "title",
        "summary",
        "source",
        "publish_time",
        "url",
        "related_sector",
        "related_stock",
        "fetch_time",
        "新闻类型",
        "影响方向",
        "影响强度",
        "影响范围",
        "短线有效期",
        "是否可能已经被市场提前反映",
        "是否存在利好兑现风险",
        "判断依据",
        "风险提示",
        "news_score",
        "score",
        "sentiment",
        "analysis",
    ]
    with output_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
