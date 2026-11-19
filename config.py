# -*- coding: utf-8 -*-
"""公共配置：关键词、标记、路径"""
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
COOKIES = os.path.join(ROOT, "cookies")

# ---------- 药娘判定 ----------
# 简介命中任意一个，即视为药娘
YN_KEYWORDS = [
    "药娘", "木桶饭", "木桶", "吃糖", "含糖", "xyn", "yn", "hrt", "gaht", "mtf",
]
# 昵称里的符号标记（只作辅助线索，不单独算药娘）
NAME_MARKERS = ["🍥", "🏳️‍⚧️", "⚧"]

# ---------- 分词统计（详情页用） ----------
KEYWORDS = [
    "药娘", "木桶饭", "木桶", "吃糖", "含糖", "xyn", "yn", "hrt", "gaht", "mtf",
    "跨性别", "跨", "炸柜", "出柜", "深柜", "家长党", "地下党", "家暴党",
    "有证", "无证", "小证", "大证", "术后", "补佳乐", "性别焦虑", "易性症", "trans",
]

CATEGORIES = [
    ("第一类（是药娘）", ["药娘", "mtf", "xyn", "yn", "木桶饭", "木桶", "跨", "跨性别", "trans"]),
    ("第二类（正在吃激素）", ["hrt", "gaht", "吃糖", "含糖"]),
    ("第三类（取得证明）", ["有证", "无证", "小证", "大证"]),
    ("第四类（没有证明）", ["无证"]),
    ("第五类（告知周围人）", ["炸柜", "出柜"]),
    ("第六类（深度隐藏）", ["深柜"]),
    ("第七类（家长支持）", ["家长党"]),
    ("第八类（家长不支持）", ["地下党", "家暴党"]),
]

MENTAL = [
    ("抑郁", ["抑郁", "重抑", "mdd", "玉玉", "情绪低落", "depress"]),
    ("焦虑", ["焦虑", "重焦", "惊恐", "anxiety"]),
    ("双相", ["双相", "躁郁", "躁狂", "bipolar"]),
    ("ADHD", ["adhd", "多动", "注意力缺陷"]),
    ("ASD", ["asd", "自闭", "孤独症", "阿斯伯格", "asperger"]),
    ("强迫", ["强迫", "ocd"]),
    ("精分", ["精分", "精神分裂", "幻听", "妄想"]),
    ("解离", ["did", "解离", "多重人格"]),
    ("创伤", ["ptsd", "创伤", "应激"]),
    ("睡眠", ["睡眠障碍", "失眠"]),
    ("进食障碍", ["进食障碍", "厌食", "暴食", "anorexia", "bulimia"]),
    ("自伤/OD", ["自伤", "自残", "割腕", "自杀", "轻生", "想死", "od"]),
]

# ---------- X ----------
X_QUERY_IDS = {
    "UserByScreenName": "AMIBMjtxEEATh4z8V9GtRg",
    "Following": "eDqlbOS46zda8jDT8dEQ_Q",
}
X_BEARER = (
    "AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"
)

# ---------- 抖音 ----------
DOUYIN_FOLLOW_API = "/aweme/v1/web/following/list/"
