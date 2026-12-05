# -*- coding: utf-8 -*-
"""把某个账号的关注列表灌进库，作为「滚雪球」的种子

run_x.py 本身没有种子入口：它只从 data/x_users.jsonl 读已有账号建队列。
这个脚本补上那一步。

用法：
    python seed_from_following.py <handle> [每页数量]
"""
import json
import os
import sys

from config import DATA
from scrapers.store import Store
from scrapers.x_crawl import XClient


def main(handle, limit=100):
    store = Store(os.path.join(DATA, "x_users.jsonl"))
    print("库内现有 %d 条" % store.count(), flush=True)

    cli = XClient("cookies/x.json", headless=True)
    try:
        me = cli.profile(handle)
        if not me:
            print("拿不到 @%s 的资料（可能被保护或不存在）" % handle, flush=True)
            return 1
        print("@%s  following=%s  followers=%s"
              % (me["screen_name"], me["following"], me["followers"]), flush=True)

        added = 0
        got, cursor = cli.following(me["id"], count=limit)
        print("关注列表返回 %d 个账号" % len(got or []), flush=True)
        for g in got or []:
            if store.add(g):
                added += 1
        print("种子入库 %d 条，库内共 %d 条" % (added, store.count()), flush=True)
        return 0
    finally:
        cli.close()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python seed_from_following.py <handle> [limit]")
        sys.exit(2)
    h = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 100
    sys.exit(main(h, n))
