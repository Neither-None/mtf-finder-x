# -*- coding: utf-8 -*-
"""对新发现的药娘账号，抓它们的关注列表（Following 接口可用）"""
import json, os, random, sys, time

from config import DATA
from scrapers.store import Store
from scrapers.analyze import is_yaoniang
from scrapers.x_crawl import XClient, parse_user

DONE = os.path.join(DATA, "follow_done.json")


def load_done():
    try:
        return set(json.load(open(DONE, encoding="utf-8")))
    except Exception:
        return set()


def save_done(d):
    json.dump(sorted(d), open(DONE, "w", encoding="utf-8"))


def main(limit=150, pages=2):
    store = Store(os.path.join(DATA, "x_users.jsonl"))
    users = store.load()
    done = load_done()
    cands = [u for u in users.values()
             if is_yaoniang(u) and str(u.get("id", "")).isdigit()
             and (u.get("following") or 0) >= 5 and str(u["id"]) not in done]
    cands.sort(key=lambda x: -(x.get("followers") or 0))
    cands = cands[:limit]
    print("待扩展 %d 个（已完成 %d）" % (len(cands), len(done)), flush=True)

    cli = XClient("cookies/x.json", headless=True)
    total = 0
    try:
        for i, u in enumerate(cands):
            added = 0
            cursor = None
            for _ in range(pages):
                users_raw, cursor = cli.following(u["id"], cursor=cursor, count=100)
                if not users_raw:
                    break
                for raw in users_raw:
                    g = parse_user(raw)
                    if g and store.add(g):
                        added += 1
                if not cursor:
                    break
                time.sleep(random.uniform(1.2, 2.2))
            done.add(str(u["id"]))
            if i % 10 == 0:
                save_done(done)
            total += added
            yn_now = sum(1 for x in store.load().values() if is_yaoniang(x))
            print("  @%s 关注%s → +%d（总 %d，药娘 %d）"
                  % (u.get("screen_name"), u.get("following"), added, store.count(), yn_now), flush=True)
            time.sleep(random.uniform(1.0, 2.0))
    finally:
        save_done(done)
        cli.close()
    print("完成：新增 %d，总计 %d" % (total, store.count()), flush=True)


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 150
    main(n)
