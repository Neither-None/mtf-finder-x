# -*- coding: utf-8 -*-
"""扫描「最后几条帖子的回复」，检测疑似离世的账号（聚合输出）

用法：
    python3 mortality_scan.py --limit 40 --priority --workers 4
    python3 mortality_scan.py --limit 1604 --workers 6

输出：
    data/mortality_posts.jsonl  每行一个账号的判定（内部用，含 @）
    终端只打印聚合数字
"""
import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import DATA
from scrapers.analyze import is_yaoniang
from scrapers.mortality import classify_bio, classify_replies
from scrapers.store import Store
from scrapers.x_timeline import XWeb

OUT = os.path.join(DATA, "mortality_posts.jsonl")
_OUT_F = None


def out_path(shard):
    """多分片各写各的文件（避免并发 append 冲突）；单进程写主文件"""
    if shard > 0:
        return os.path.join(DATA, "mortality_posts_s%d.jsonl" % shard)
    return OUT
RISK_WORDS = ("抑郁", "od", "自伤", "自残", "bpd", "双相", "焦虑", "自杀", "未遂")


def load_done():
    done = set()
    files = [OUT] + sorted(
        os.path.join(DATA, f) for f in os.listdir(DATA)
        if f.startswith("mortality_posts_s") and f.endswith(".jsonl")
    )
    for path in files:
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    try:
                        rec = json.loads(line)
                        if rec.get("id") and not rec.get("error"):
                            done.add(rec["id"])
                    except Exception:
                        pass
        except Exception:
            pass
    return done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--tweets", type=int, default=4)
    ap.add_argument("--replies", type=int, default=30)
    ap.add_argument("--sleep", type=float, default=0.8)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--priority", action="store_true")
    ap.add_argument("--backend", choices=["http", "browser", "hybrid"], default="hybrid",
                    help="hybrid 等同 http（浏览器补扫请另起一轮 --backend browser）")
    ap.add_argument("--shard", type=int, default=0, help="分片编号（0 起）")
    ap.add_argument("--shards", type=int, default=1, help="分片总数")
    a = ap.parse_args()

    users = Store(os.path.join(DATA, "x_users.jsonl")).load()
    yn = [u for u in users.values() if is_yaoniang(u)]
    if a.priority:
        yn = [u for u in yn if any(w in (u.get("bio") or "").lower() for w in RISK_WORDS)]
    yn.sort(key=lambda x: -(x.get("followers") or 0))
    done = load_done()
    todo = [u for u in yn if u["id"] not in done][: a.limit]
    if a.shards > 1:
        todo = [u for i, u in enumerate(todo) if i % a.shards == a.shard]
    print("目标 %d | 已完成 %d | 本次 %d | 后端 %s" % (len(yn), len(done), len(todo), a.backend), flush=True)

    global _OUT_F
    _OUT_F = open(out_path(a.shard), "a", encoding="utf-8", buffering=1)

    state = {"hits": 0, "strong": 0, "scanned": 0, "errors": 0}
    lock = threading.Lock()
    browser = None
    if a.backend == "browser":
        from scrapers.x_browser import XBrowser
        browser = XBrowser("cookies/x.json", headless=True,
                           profile_dir=os.path.join(DATA, "browser_profile_%d" % a.shard))

    def work(u):
        name = (u.get("screen_name") or "").lstrip("@")
        rec = {"id": u["id"], "screen_name": name, "hit": False, "strong": 0,
               "weak": 0, "replies": 0, "tweets_checked": 0}
        if name and browser is not None:
            try:
                sig = browser.account_signals(name, max_tweets=a.tweets, reply_limit=a.replies)
                texts = sig["replies"]
                rec["tweets_checked"] = sig["checked"]
                hit, strong, weak, n = classify_replies(texts)
                rec.update(hit=hit, strong=strong, weak=weak, replies=n)
            except Exception as e:
                rec["error"] = str(e)[:60]
        elif name:
            web = XWeb("cookies/x.json")
            try:
                uid = web.user_id(name)
                tweets = web.last_tweets(uid, count=a.tweets)
                texts = []
                # 只取回复最多的那条，减少请求量
                cand = [t for t in tweets if (t.get("replies") or 0) > 0]
                if cand:
                    t = max(cand, key=lambda x: x.get("replies") or 0)
                    texts = web.replies(t["id"], limit=a.replies)
                    rec["tweets_checked"] = 1
                hit, strong, weak, n = classify_replies(texts)
                rec.update(hit=hit, strong=strong, weak=weak, replies=n)
            except Exception as e:
                rec["error"] = str(e)[:60]
        bio = classify_bio(u.get("bio") or "")
        rec["bio_memorial"] = bio["memorial"]
        rec["bio_attempt"] = bio["attempt"]
        if rec.get("error"):
            with lock:
                state["errors"] += 1
            time.sleep(a.sleep)
            return
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        with lock:
            global _OUT_F
            try:
                if _OUT_F is None:
                    _OUT_F = open(out_path(a.shard), "a", encoding="utf-8", buffering=1)
                _OUT_F.write(line)
                _OUT_F.flush()
            except OSError as e:
                print("  写入失败:", str(e)[:40], flush=True)
            state["scanned"] += 1
            state["hits"] += 1 if rec["hit"] else 0
            state["strong"] += rec["strong"]
            state["errors"] += 1 if rec.get("error") else 0
            if state["scanned"] % 5 == 0:
                print("  %d/%d | 疑似 %d | 强信号 %d | 失败 %d"
                      % (state["scanned"], len(todo), state["hits"], state["strong"], state["errors"]),
                      flush=True)
        time.sleep(a.sleep)

    if browser is not None:
        for u in todo:
            work(u)
    else:
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            list(ex.map(work, todo))
    if browser is not None:
        browser.close()

    n = state["scanned"] or 1
    print("\n完成：扫描 %d | 疑似离世 %d (%.1f%%) | 强信号回复 %d | 失败 %d"
          % (state["scanned"], state["hits"], state["hits"] / n * 100,
             state["strong"], state["errors"]), flush=True)


if __name__ == "__main__":
    main()
