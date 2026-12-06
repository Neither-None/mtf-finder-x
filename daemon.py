# -*- coding: utf-8 -*-
"""常驻守护进程：跨平台（Windows / Linux / 手机 PRoot）

特点
----
- 一个浏览器实例反复用，**不随任务开关**；崩溃自动重启，进程本身不退
- 断点续跑：每处理完一条立刻落盘，重启后从断点继续
- 自适应等待（等元素出现，不固定 sleep），比固定延时快 3-5 倍
- 双引擎：playwright（稳） / http（快、省内存），可按账号自动降级
- 状态写到 data/daemon_status.json，面板可直接读

用法
----
    python daemon.py --task mortality --engine playwright
    python daemon.py --task expand    --engine http
    python daemon.py --task mortality --engine hybrid   # HTTP 优先，失败用浏览器

Windows 提示：直接 python daemon.py 即可，脚本内部已处理事件循环策略。
"""
import argparse
import json
import os
import random
import signal
import sys
import time
import traceback
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

# Windows 下 Playwright 同步 API 需要 Proactor 事件循环（默认即是，这里显式保证）
if sys.platform.startswith("win"):
    try:
        import asyncio
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    except Exception:
        pass

from config import DATA  # noqa: E402
from scrapers.analyze import is_yaoniang  # noqa: E402
from scrapers.mortality import classify_bio, classify_replies  # noqa: E402
from scrapers.store import Store  # noqa: E402

STORE_FILE = os.path.join(DATA, "x_users.jsonl")
MORT_FILE = os.path.join(DATA, "mortality_posts.jsonl")
STATUS_FILE = os.path.join(DATA, "daemon_status.json")
COOKIE = os.path.join(ROOT, "cookies", "x.json")

STOP = {"flag": False}


def log(*a):
    print(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def _on_signal(signum, frame):
    STOP["flag"] = True
    log("收到退出信号，处理完当前条后停止")


for sig in ("SIGINT", "SIGTERM"):
    if hasattr(signal, sig):
        try:
            signal.signal(getattr(signal, sig), _on_signal)
        except Exception:
            pass


def write_status(**kw):
    """给面板读的状态文件（原子写，Windows 也安全）"""
    data = {}
    try:
        if os.path.exists(STATUS_FILE):
            data = json.load(open(STATUS_FILE, encoding="utf-8"))
    except Exception:
        data = {}
    data.update(kw)
    data["updated"] = time.time()
    tmp = STATUS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, STATUS_FILE)


def read_done():
    done = set()
    if os.path.exists(MORT_FILE):
        with open(MORT_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("id") and not r.get("error"):
                    done.add(r["id"])
    return done


def append_record(rec):
    with open(MORT_FILE, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ---------------- 引擎 ----------------
class Engines:
    """持有浏览器/HTTP 客户端，负责健康检查与自动重启"""

    def __init__(self, engine="playwright", headless=True):
        self.engine = engine
        self.headless = headless
        self.browser = None
        self.http = None

    def _get_browser(self):
        if self.browser is not None:
            try:
                if self.browser.alive():
                    return self.browser
            except Exception:
                pass
            log("浏览器失联，重启")
            try:
                self.browser.close()
            except Exception:
                pass
            self.browser = None
        from scrapers.x_browser import XBrowser
        self.browser = XBrowser(COOKIE, headless=self.headless,
                                profile_dir=os.path.join(DATA, "browser_profile"))
        log("浏览器已启动")
        return self.browser

    def _get_http(self):
        if self.http is None:
            from scrapers.x_http import XHTTP
            self.http = XHTTP(COOKIE, log=log)
        return self.http

    def account_signals(self, handle, max_tweets=6, reply_limit=30):
        """返回 (tweets_checked, replies)"""
        # hybrid：先浏览器（稳），失败降级 HTTP（快）
        if self.engine in ("playwright", "hybrid"):
            try:
                b = self._get_browser()
                sig = b.account_signals(handle, max_tweets=max_tweets, reply_limit=reply_limit)
                return sig["checked"], sig["replies"]
            except Exception as e:
                if self.engine == "playwright":
                    raise
                log("  浏览器失败，降级 HTTP:", str(e)[:50])
        # HTTP：走 GraphQL 抓时间线 + 详情
        h = self._get_http()
        uid = h.user_id(handle)
        web = h.web
        tweets = web.last_tweets(uid, count=max_tweets)
        cand = [t for t in tweets if (t.get("replies") or 0) > 0]
        if not cand:
            return 0, []
        t = max(cand, key=lambda x: x.get("replies") or 0)
        return 1, web.replies(t["id"], limit=reply_limit)

    def following(self, handle, pages=2):
        h = self._get_http()
        uid = h.user_id(handle)
        return h.following_all(uid, pages=pages)

    def close(self):
        try:
            if self.browser:
                self.browser.close()
        except Exception:
            pass


# ---------------- 任务 ----------------
def task_mortality(eng, limit=None, sleep=(0.8, 2.0)):
    users = Store(STORE_FILE).load()
    yn = [u for u in users.values() if is_yaoniang(u)]
    yn.sort(key=lambda x: -(x.get("followers") or 0))
    done = read_done()
    todo = [u for u in yn if u["id"] not in done]
    if limit:
        todo = todo[:limit]
    log("药娘 %d | 已完成 %d | 本次 %d" % (len(yn), len(done), len(todo)))

    total = len(todo)
    ok = fail = hits = 0
    for i, u in enumerate(todo, 1):
        if STOP["flag"]:
            break
        name = (u.get("screen_name") or "").lstrip("@")
        rec = {"id": u["id"], "screen_name": name, "hit": False, "strong": 0,
               "weak": 0, "replies": 0, "tweets_checked": 0}
        try:
            checked, texts = eng.account_signals(name)
            hit, strong, weak, n = classify_replies(texts)
            rec.update(hit=hit, strong=strong, weak=weak, replies=n, tweets_checked=checked)
            ok += 1
            if hit:
                hits += 1
            bio = classify_bio(u.get("bio") or "")
            rec["bio_memorial"] = bio["memorial"]
            rec["bio_attempt"] = bio["attempt"]
            append_record(rec)
        except Exception as e:
            fail += 1
            log("  @%s 失败: %s" % (name, str(e)[:60]))
        if i % 5 == 0:
            write_status(task="mortality", done=ok, failed=fail, total=total,
                         hits=hits, current="@" + name, running=True)
            log("  %d/%d | 疑似 %d | 失败 %d" % (i, total, hits, fail))
        time.sleep(random.uniform(*sleep))

    write_status(task="mortality", done=ok, failed=fail, total=total, hits=hits,
                 running=False, current="")
    log("mortality 结束：成功 %d 失败 %d 疑似 %d" % (ok, fail, hits))


def task_expand(eng, limit=None, pages=2, sleep=(1.0, 2.0)):
    store = Store(STORE_FILE)
    users = store.load()
    state_file = os.path.join(DATA, "state_daemon.json")
    expanded = set()
    if os.path.exists(state_file):
        try:
            expanded = set(json.load(open(state_file, encoding="utf-8")).get("expanded", []))
        except Exception:
            pass
    seeds = [u for u in users.values() if u.get("screen_name")]
    seeds.sort(key=lambda x: -(x.get("followers") or 0))
    todo = [u for u in seeds if u.get("screen_name") not in expanded]
    if limit:
        todo = todo[:limit]
    log("种子 %d | 已扩展 %d | 本次 %d" % (len(seeds), len(expanded), len(todo)))

    total = len(todo)
    added_total = 0
    for i, u in enumerate(todo, 1):
        if STOP["flag"]:
            break
        name = u["screen_name"]
        try:
            got = eng.following(name, pages=pages)
            added = 0
            for g in got:
                if store.add(g):
                    added += 1
            added_total += added
            expanded.add(name)
            json.dump({"expanded": sorted(expanded)},
                      open(state_file, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception as e:
            log("  @%s 失败: %s" % (name, str(e)[:60]))
        if i % 5 == 0:
            write_status(task="expand", done=i, total=total, added=added_total,
                         current="@" + name, running=True)
            log("  %d/%d | +%d | 库 %d" % (i, total, added_total, store.count()))
        time.sleep(random.uniform(*sleep))

    write_status(task="expand", done=total, total=total, added=added_total, running=False)
    log("expand 结束：新增 %d，库 %d" % (added_total, store.count()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=["mortality", "expand"], default="mortality")
    ap.add_argument("--engine", choices=["playwright", "http", "hybrid"], default="playwright")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--headful", action="store_true", help="显示浏览器窗口（调试用）")
    ap.add_argument("--once", action="store_true", help="跑完一轮就退出（默认常驻重跑）")
    a = ap.parse_args()

    eng = Engines(a.engine, headless=not a.headful)
    log("启动：task=%s engine=%s" % (a.task, a.engine))
    try:
        while not STOP["flag"]:
            try:
                if a.task == "mortality":
                    task_mortality(eng, limit=a.limit)
                else:
                    task_expand(eng, limit=a.limit, pages=a.pages)
            except Exception:
                log("任务异常，60 秒后重启：\n" + traceback.format_exc()[-800:])
                time.sleep(60)
            if a.once or STOP["flag"]:
                break
            log("一轮结束，5 分钟后进入下一轮")
            time.sleep(300)
    finally:
        eng.close()
        write_status(running=False, current="")
        log("退出")


if __name__ == "__main__":
    main()
