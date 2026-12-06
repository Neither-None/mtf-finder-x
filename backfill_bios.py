# -*- coding: utf-8 -*-
"""补抓 bio：把之前因字段解析错误导致 bio 为空的账号补全

用法：python3 backfill_bios.py [--limit 5000]
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import DATA
from scrapers.x_timeline import XWeb

STORE = os.path.join(DATA, "x_users.jsonl")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5000)
    ap.add_argument("--sleep", type=float, default=1.0)
    a = ap.parse_args()

    rows = []
    with open(STORE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    todo = [r for r in rows if not (r.get("bio") or "").strip() and r.get("screen_name")]
    todo = todo[: a.limit]
    print("待补 bio：%d 个" % len(todo), flush=True)

    web = XWeb(os.path.join("cookies", "x.json"))
    ok = fail = 0
    updates = {}
    for i, r in enumerate(todo, 1):
        name = r["screen_name"].lstrip("@")
        try:
            j = web.gql("UserByScreenName", {"screen_name": name})
            u = j["data"]["user"]["result"]
            bio = ((u.get("profile_bio") or {}).get("description")
                   or (u.get("legacy") or {}).get("description") or "")
            core = u.get("core") or {}
            counts = u.get("relationship_counts") or {}
            updates[r["id"]] = {
                **r, "bio": bio,
                "name": core.get("name") or r.get("name") or "",
                "followers": counts.get("followers") or r.get("followers") or 0,
                "following": counts.get("following") or r.get("following") or 0,
            }
            ok += 1
        except Exception as e:
            fail += 1
            if i % 50 == 0:
                print("  %d/%d 成功 %d 失败 %d | 例: %s" % (i, len(todo), ok, fail, str(e)[:40]), flush=True)
        if i % 50 == 0:
            print("  %d/%d | 成功 %d 失败 %d" % (i, len(todo), ok, fail), flush=True)
        time.sleep(a.sleep)

    # 合并：用 updates 覆盖同 id 记录，重写文件
    merged = []
    seen = set()
    for r in rows:
        if r["id"] in updates:
            merged.append(updates[r["id"]])
            seen.add(r["id"])
        else:
            merged.append(r)
            seen.add(r["id"])
    with open(STORE, "w", encoding="utf-8") as f:
        for r in merged:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("完成：补 %d 条（失败 %d），库共 %d 条" % (ok, fail, len(merged)), flush=True)


if __name__ == "__main__":
    main()
