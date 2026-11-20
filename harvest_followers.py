# -*- coding: utf-8 -*-
"""抓「药娘账号的关注者」：页面自己发请求，我们只捕获响应（绕开签名/事务头问题）"""
import json, os, random, sys, time
from playwright.sync_api import sync_playwright

from config import DATA
from scrapers.store import Store
from scrapers.analyze import is_yaoniang, has_cjk
from scrapers.x_crawl import parse_user

CHROME = "/root/.cache/ms-playwright/chromium-1255/chrome-linux-arm64/chrome"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36")


def main(limit=40, scrolls=3):
    store = Store(os.path.join(DATA, "x_users.jsonl"))
    users = store.load()
    print("已有 %d 条" % len(users), flush=True)
    # 挑「药娘 且 粉丝多」的账号去翻关注者
    targets = [u for u in users.values() if is_yaoniang(u) and u.get("screen_name")]
    targets.sort(key=lambda x: -(x.get("followers") or 0))
    targets = targets[:limit]
    print("目标账号 %d 个" % len(targets), flush=True)

    ck = json.load(open("cookies/x.json"))
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME, headless=True,
                              args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = b.new_context(user_agent=UA, viewport={"width": 1280, "height": 900})
        ctx.add_cookies([
            {"name": "auth_token", "value": ck["auth_token"], "domain": ".x.com", "path": "/",
             "httpOnly": True, "secure": True, "sameSite": "None"},
            {"name": "ct0", "value": ck["ct0"], "domain": ".x.com", "path": "/",
             "httpOnly": False, "secure": True, "sameSite": "None"},
        ])
        page = ctx.new_page()
        page.set_default_timeout(45000)
        captured = []

        def on_resp(resp):
            if "/Followers" not in resp.url:
                return
            try:
                captured.append(resp.json())
            except Exception:
                pass

        page.on("response", on_resp)
        total_new = 0
        for i, t in enumerate(targets):
            captured.clear()
            url = "https://x.com/%s/followers" % t["screen_name"]
            try:
                page.goto(url, timeout=90000, wait_until="domcontentloaded")
            except Exception:
                continue
            page.wait_for_timeout(5000)
            for _ in range(scrolls):
                page.mouse.wheel(0, 2600)
                page.wait_for_timeout(random.randint(1800, 2800))
            added = 0
            seen = set()
            for payload in captured:
                s = json.dumps(payload)
                import re
                for m in re.finditer(r'"result":\{"__typename":"User","rest_id":"(\d+)"', s):
                    pass
                # 直接递归找 user 对象
                from scrapers.x_crawl import parse_user as pu
                def walk(node, depth=0):
                    out = []
                    if depth > 10 or node is None:
                        return out
                    if isinstance(node, list):
                        for x in node:
                            out += walk(x, depth + 1)
                        return out
                    if isinstance(node, dict):
                        if node.get("__typename") == "User" and node.get("rest_id"):
                            out.append(node)
                            return out
                        for v in node.values():
                            out += walk(v, depth + 1)
                    return out
                for raw in walk(payload):
                    u = parse_user(raw)
                    if u and u["id"] not in seen:
                        seen.add(u["id"])
                        if store.add(u):
                            added += 1
            total_new += added
            print("  @%s 粉丝 %d → +%d（累计 %d）" % (t["screen_name"], t.get("followers") or 0, added, store.count()), flush=True)
            time.sleep(random.uniform(2.5, 4.5))
        b.close()
    print("完成：新增 %d，总计 %d" % (total_new, store.count()), flush=True)


if __name__ == "__main__":
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    main(limit=limit)
