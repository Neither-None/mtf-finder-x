# -*- coding: utf-8 -*-
"""HTTP 版滚雪球：以已抓到的账号为种子，抓他们的关注列表

不依赖浏览器；受 X 限流影响，页间默认间隔 1.2s。
状态存 data/state_http.json，支持断点续跑。
"""
import json
import os
import random
import time

from config import DATA
from scrapers.analyze import is_yaoniang
from scrapers.store import Store
from scrapers.x_http import XHTTP

STATE = os.path.join(DATA, "state_http.json")


def _load_state():
    if os.path.exists(STATE):
        try:
            return json.load(open(STATE, encoding="utf-8"))
        except Exception:
            pass
    return {"expanded": []}


def _save_state(st):
    os.makedirs(DATA, exist_ok=True)
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)


def crawl(cookie_path="cookies/x.json", pages=2, max_expand=200, seeds_limit=None, log=print):
    store = Store(os.path.join(DATA, "x_users.jsonl"))
    users = store.load()
    st = _load_state()
    expanded = set(st.get("expanded", []))
    log("已有 %d 条 | 已扩展 %d" % (len(users), len(expanded)))

    # 种子：库里的药娘，按粉丝排序；也允许全量
    seeds = [u for u in users.values() if u.get("screen_name") or u.get("id", "").isdigit()]
    if seeds_limit:
        seeds.sort(key=lambda x: -(x.get("followers") or 0))
        seeds = seeds[:seeds_limit]
    queue = []
    for u in seeds:
        key = u.get("screen_name") or u.get("id")
        if key and key not in expanded:
            queue.append(key)
    log("种子 %d 个（未扩展 %d）" % (len(seeds), len(queue)))

    api = XHTTP(cookie_path, log=log)
    added_total = 0
    done = 0
    while queue and done < max_expand:
        key = queue.pop(0)
        uid = key if str(key).isdigit() else None
        try:
            if uid is None:
                uid = api.user_id(str(key).lstrip("@"))
            got = api.following_all(uid, pages=pages)
        except Exception as e:
            log("  %s 失败: %s" % (str(key)[-12:], str(e)[:40]))
            time.sleep(5)
            continue
        added = 0
        for u in got:
            if store.add(u):
                added += 1
        added_total += added
        expanded.add(key)
        st["expanded"] = sorted(expanded)
        _save_state(st)
        done += 1
        if done % 10 == 0:
            log("  %d/%d | +%d 累计 +%d | 库 %d" % (done, max_expand, added, added_total, store.count()))
        time.sleep(random.uniform(1.0, 2.0))

    log("完成：扩展 %d 个，新增 %d，总计 %d" % (done, added_total, store.count()))
    return added_total
