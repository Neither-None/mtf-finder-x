# -*- coding: utf-8 -*-
"""用搜索页批量找药娘账号（有头模式，页面自己发请求，我们只收响应）

默认搜「帖子」，把发帖人（作者）抓下来 —— 这样能捞到简介里只写 mtf/hrt/含糖
而不写「药娘」二字的人，用户搜索抓不到他们。

用法：
    python -u search_crawl.py [关键词...]        # 搜帖子（默认）
    python -u search_crawl.py --users [关键词...]  # 搜账号（旧模式）
"""
import json, os, random, sys, time
from playwright.sync_api import sync_playwright

from config import DATA
from scrapers.store import Store
from scrapers.analyze import is_yaoniang
from scrapers.browser import launch_browser
from scrapers.x_crawl import parse_user

# Chromium 路径：None = 用 Playwright 自带的浏览器（跨平台）；可用环境变量 MFX_CHROME 覆盖
CHROME = os.environ.get("MFX_CHROME") or None
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36")
# 只用 config 里那套判定关键词，不要临时加宽泛词（糖/药/跨 会带进大量无关账号）
from config import YN_KEYWORDS
KEYS = list(YN_KEYWORDS)


def walk_users(node, out, depth=0):
    if not node or depth > 12 or len(out) > 400:
        return
    if isinstance(node, list):
        for x in node:
            walk_users(x, out, depth + 1)
        return
    if isinstance(node, dict):
        if node.get("__typename") == "User" and node.get("rest_id"):
            out.append(node)
            return
        for v in node.values():
            walk_users(v, out, depth + 1)


def main(keys, scrolls=70, mode="posts"):
    store = Store(os.path.join(DATA, "x_users.jsonl"))
    print("已有 %d 条 | 模式 %s" % (len(store.load()), mode), flush=True)
    ck = json.load(open("cookies/x.json"))
    captured = []
    with sync_playwright() as p:
        b = launch_browser(p, headless=False, executable=CHROME,
                           args=["--no-sandbox", "--disable-dev-shm-usage",
                                 "--disable-blink-features=AutomationControlled"])
        ctx = b.new_context(user_agent=UA, viewport={"width": 1280, "height": 860})
        ctx.add_cookies([
            {"name": "auth_token", "value": ck["auth_token"], "domain": ".x.com", "path": "/",
             "httpOnly": True, "secure": True, "sameSite": "None"},
            {"name": "ct0", "value": ck["ct0"], "domain": ".x.com", "path": "/",
             "httpOnly": False, "secure": True, "sameSite": "None"},
        ])
        page = ctx.new_page()
        page.on("response", lambda r: captured.append(r) if "SearchTimeline" in r.url else None)

        total = 0
        for kw in keys:
            captured.clear()
            import urllib.parse
            f = "live" if mode == "posts" else "user"
            url = "https://x.com/search?q=%s&f=%s" % (urllib.parse.quote(kw), f)
            try:
                page.goto(url, timeout=90000, wait_until="domcontentloaded")
            except Exception:
                continue
            page.wait_for_timeout(7000)
            for _ in range(scrolls):
                page.mouse.wheel(0, 2400)
                page.wait_for_timeout(random.randint(1800, 2600))
            added = 0
            seen = set()
            for resp in captured:
                try:
                    j = resp.json()
                except Exception:
                    continue
                raws = []
                walk_users(j, raws)
                for raw in raws:
                    u = parse_user(raw)
                    if u and u["id"] not in seen:
                        seen.add(u["id"])
                        if store.add(u):
                            added += 1
            total += added
            yn_now = sum(1 for u in store.load().values() if is_yaoniang(u))
            print("  「%s」+%d（累计 %d，药娘 %d）" % (kw, added, store.count(), yn_now), flush=True)
            time.sleep(random.uniform(3, 5))
        b.close()
    print("完成：新增 %d，总计 %d" % (total, store.count()), flush=True)


if __name__ == "__main__":
    argv = sys.argv[1:]
    mode = "posts"
    if argv and argv[0] in ("--users", "--posts"):
        mode = argv[0][2:]
        argv = argv[1:]
    keys = argv or KEYS
    main(keys, mode=mode)
