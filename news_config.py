"""Configuration for the optional news module.

This file only stores sector and sample leading-company names. It does not
fetch news, analyze stocks, or change the observation-pool selector.
"""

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

SECTOR_LEADERS = {
    "半导体": ["中芯国际", "北方华创", "中微公司", "韦尔股份", "兆易创新", "寒武纪"],
    "算力": ["工业富联", "中际旭创", "新易盛", "浪潮信息", "紫光股份", "寒武纪"],
    "电力": ["长江电力", "中国核电", "华能国际", "国电电力", "国投电力"],
    "机器人": ["汇川技术", "埃斯顿", "绿的谐波", "鸣志电器", "机器人"],
    "新能源": ["宁德时代", "阳光电源", "隆基绿能", "通威股份", "比亚迪"],
    "军工": ["中航沈飞", "航发动力", "中航西飞", "中国船舶", "内蒙一机"],
    "低空经济": ["万丰奥威", "中信海直", "宗申动力", "深城交", "莱斯信息"],
    "AI应用": ["科大讯飞", "金山办公", "昆仑万维", "三六零", "万兴科技"],
    "数据中心": ["数据港", "宝信软件", "光环新网", "奥飞数据", "润泽科技"],
    "光模块": ["中际旭创", "新易盛", "天孚通信", "光迅科技", "华工科技"],
}


def get_all_leader_names() -> list[str]:
    """Return unique sample leading-company names across all focus sectors."""
    names: list[str] = []
    seen: set[str] = set()
    for leaders in SECTOR_LEADERS.values():
        for name in leaders:
            if name not in seen:
                names.append(name)
                seen.add(name)
    return names
