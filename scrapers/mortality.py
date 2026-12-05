# -*- coding: utf-8 -*-
"""离世 / 自杀未遂信号检测（聚合统计，不输出个人）

设计原则
--------
1. 只做**聚合统计**，报告里不出现昵称、@、主页链接。
2. 「已离世」与「自杀未遂」分开统计，绝不合并。
3. 方法只统计**粗类别**（药物/窒息/坠落/切割/吸入/其他），
   不输出具体物质名——这是自杀报道的基本安全准则（模仿效应）。
4. 检测结果一律标记为「疑似」，需人工复核。

三类信号
--------
- memorial : 简介里出现 RIP/一路走好/安息/天堂/已故/生前 等哀悼词
- attempt  : 简介自述曾经自杀未遂（未遂/没死成/被救/抢救/洗胃/ICU…）
- rip_reply: 最近几条帖子的回复里大量出现「节哀 / RIP / 晚安」等
"""
import re

# ---------- 信号词 ----------
MEMORIAL = [
    "rip", "rest in peace", "一路走好", "安息", "节哀", "愿你在那边", "愿天堂",
    "天堂没有", "已故", "去世", "离开了我们", "生前", "悼念", "下辈子", "来世",
]
ATTEMPT = [
    "未遂", "没死成", "没死掉", "又没死", "被救回来", "救回来了", "抢救回来",
    "洗胃", "icu", "进过icu", "自杀过", "曾经自杀", "割过腕", "吞过药", "喝过药",
]
# 回复里的哀悼信号：强信号单独即可，弱信号需配合
RIP_STRONG = ["节哀", "rip", "一路走好", "安息", "走好", "愿天堂", "下辈子", "来世",
              "太突然了", "不敢相信", "走得太早", "离开我们"]
RIP_WEAK = ["晚安", "天堂", "安好", "想你", "舍不得"]

# ---------- 方法：只到粗类别 ----------
METHOD_BUCKETS = [
    ("药物/中毒", ["od", "过量", "服药", "吞药", "亚硝酸钠", "nano2", "硝酸钠", "农药",
                   "百草枯", "安眠药", "甲醇", "氰化物", "胰岛素"]),
    ("窒息/悬吊", ["上吊", "悬吊", "缢", "窒息", "塑料袋", "氮气", "氦气"]),
    ("坠落", ["跳楼", "坠楼", "跳桥", "坠桥", "高空"]),
    ("切割/失血", ["割腕", "割喉", "切腕", "放血"]),
    ("吸入/烧炭", ["烧炭", "一氧化碳", "炭火", "co中毒"]),
]

RE_CJK = re.compile(r"[\u4e00-\u9fff]")


def _hits(low, words):
    out = []
    for w in words:
        if w in low:
            out.append(w)
    return out


def classify_bio(bio):
    """返回单账号信号（内部用，不外泄）"""
    low = (bio or "").lower()
    mem = _hits(low, MEMORIAL)
    att = _hits(low, ATTEMPT)
    bucket = None
    for name, words in METHOD_BUCKETS:
        if _hits(low, words):
            bucket = name
            break
    return {
        "memorial": bool(mem),
        "attempt": bool(att),
        "method_bucket": bucket,
        "memorial_words": mem[:3],
        "attempt_words": att[:3],
    }


def classify_replies(reply_texts):
    """从「最后几条帖子的回复」判定疑似离世

    规则：
      - 强信号（节哀/RIP/一路走好/安息…）≥3 条，且占比 ≥ 25% → 疑似
      - 强信号 ≥1 且有弱信号（晚安/天堂/想你）≥2 条，占比 ≥ 20% → 疑似
    返回 (疑似离世, 强信号数, 弱信号数, 回复总数)
    """
    texts = [t or "" for t in (reply_texts or [])]
    if not texts:
        return False, 0, 0, 0
    strong = sum(1 for t in texts if _hits(t.lower(), RIP_STRONG))
    weak = sum(1 for t in texts if _hits(t.lower(), RIP_WEAK))
    ratio = strong / len(texts)
    hit = (strong >= 3 and ratio >= 0.25) or (strong >= 1 and weak >= 2 and ratio >= 0.2)
    return hit, strong, weak, len(texts)


def aggregate(users):
    """聚合统计（只返回数字，不含个人标识）"""
    from .analyze import is_yaoniang

    total = deceased = attempt = both = 0
    buckets = {}
    for u in users.values() if isinstance(users, dict) else users:
        if not is_yaoniang(u):
            continue
        total += 1
        info = classify_bio(u.get("bio") or u.get("signature") or "")
        if info["memorial"]:
            deceased += 1
        if info["attempt"]:
            attempt += 1
            if info["method_bucket"]:
                buckets[info["method_bucket"]] = buckets.get(info["method_bucket"], 0) + 1
        if info["memorial"] and info["attempt"]:
            both += 1
    return {
        "population": total,
        "deceased_signal": deceased,
        "attempt_signal": attempt,
        "both": both,
        "attempt_methods": dict(sorted(buckets.items(), key=lambda x: -x[1])),
        "note": "疑似信号，需人工复核；方法仅粗类别",
    }


def render_lines(m):
    """报告文本段落"""
    L = ["", "【离世 / 自杀未遂 信号（疑似）】",
         "  统计口径：仅简介文本 + 回复信号，聚合呈现，不含个人标识",
         "  群体基数：%d 人" % m["population"],
         "  疑似离世（简介出现哀悼词）：%d 人" % m["deceased_signal"],
         "  自述自杀未遂：%d 人" % m["attempt_signal"],
         "  两者都有：%d 人" % m["both"]]
    if m["attempt_methods"]:
        L.append("  未遂方式（粗类别，不细分物质）：")
        for k, v in m["attempt_methods"].items():
            L.append("    %s：%d 人" % (k, v))
    L.append("  说明：%s" % m["note"])
    return L
