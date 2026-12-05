# -*- coding: utf-8 -*-
"""用「相似账号推荐」接口扩展药娘网络

对每个药娘账号调用 SidebarUserRecommendations（页面侧栏的「推荐关注」），
它返回的往往就是同类账号 —— 这是抓干关注图之后最有效的扩展方式。
"""
import json, os, random, sys, time, urllib.parse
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
BEARER = "AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"

JS = """async ([url]) => {
  const ct0 = (document.cookie.match(/ct0=([^;]+)/) || [])[1] || '';
  const res = await fetch(url, {headers: {
    authorization: "Bearer """ + BEARER + """",
    "x-csrf-token": ct0, "x-twitter-auth-type": "OAuth2Session", "x-twitter-active-user": "yes"
  }});
  return {status: res.status, text: await res.text()};
}"""

def walk_users(node, out, depth=0):
    if not node or depth > 8 or len(out) > 200:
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

DONE = os.path.join(DATA, "star_done.json")

def _load_done():
    try:
        return set(json.load(open(DONE, encoding="utf-8")))
    except Exception:
        return set()

def _save_done(d):
    json.dump(sorted(d), open(DONE, "w", encoding="utf-8"))


def main(limit=80):
    store = Store(os.path.join(DATA, "x_users.jsonl"))
    users = store.load()
    done = _load_done()
    print("已有 %d 条" % len(users), flush=True)
    # 取药娘、按粉丝排序，取前 limit 个做种子
    seeds = [u for u in users.values() if is_yaoniang(u) and str(u.get("id", "")).isdigit()]
    seeds.sort(key=lambda x: -(x.get("followers") or 0))
    queue = [u["id"] for u in seeds if str(u["id"]) not in done]
    seen = set(queue)
    print("种子 %d 个，BFS 模式" % len(queue), flush=True)

    # 从抓到的请求里取 features（保证和线上一致）
    # 该文件需自行抓取：浏览器打开任意用户主页 → 找到 SidebarUserRecommendations 请求
    # → 复制 URL 里 features= 的 JSON，存成 data/feat_sidebar.json
    feat_path = os.path.join(DATA, "feat_sidebar.json")
    if not os.path.exists(feat_path):
        print("缺少 %s\n"
              "  需要从浏览器抓一次 SidebarUserRecommendations 请求的 features 参数，\n"
              "  存成 JSON 后放到该路径。" % feat_path, flush=True)
        return
    feat = json.load(open(feat_path, encoding="utf-8"))

    ck = json.load(open("cookies/x.json"))
    with sync_playwright() as p:
        b = launch_browser(p, headless=True, executable=CHROME)
        ctx = b.new_context(user_agent=UA, viewport={"width": 1280, "height": 900})
        ctx.add_cookies([
            {"name": "auth_token", "value": ck["auth_token"], "domain": ".x.com", "path": "/",
             "httpOnly": True, "secure": True, "sameSite": "None"},
            {"name": "ct0", "value": ck["ct0"], "domain": ".x.com", "path": "/",
             "httpOnly": False, "secure": True, "sameSite": "None"},
        ])
        page = ctx.new_page()
        page.set_default_timeout(45000)
        page.goto("https://x.com/home", timeout=90000, wait_until="domcontentloaded")
        page.wait_for_timeout(4000)

        total_new = 0
        calls = 0
        while queue and calls < limit:
            uid = queue.pop(0)
            calls += 1
            s = store.load().get(uid) or {"id": uid, "screen_name": uid}
            variables = {"profileUserId": str(uid)}
            url = ("https://x.com/i/api/graphql/BSYrSirC_dVN6R9Q0Mpmvg/SidebarUserRecommendations?variables="
                   + urllib.parse.quote(json.dumps(variables, separators=(",", ":")))
                   + "&features=" + urllib.parse.quote(feat))
            try:
                r = page.evaluate(JS, [url])
            except Exception:
                continue
            if r["status"] != 200:
                print("  @%s status %s" % (s.get("screen_name"), r["status"]), flush=True)
                time.sleep(3)
                continue
            try:
                j = json.loads(r["text"])
            except Exception:
                continue
            raws = []
            walk_users(j, raws)
            added = 0
            for raw in raws:
                u = parse_user(raw)
                if u and store.add(u):
                    added += 1
            total_new += added
            # 新发现的药娘继续入队
            for raw in raws:
                u = parse_user(raw)
                if u and is_yaoniang(u) and u["id"] not in seen and str(u["id"]).isdigit():
                    seen.add(u["id"])
                    queue.append(u["id"])
            done.add(str(uid))
            if calls % 25 == 0:
                _save_done(done)
            print("  @%s → +%d（累计 %d，队列 %d）"
                  % (s.get("screen_name"), added, store.count(), len(queue)), flush=True)
            time.sleep(random.uniform(1.5, 2.8))
        b.close()
    _save_done(done)
    print("完成：新增 %d，总计 %d" % (total_new, store.count()), flush=True)

if __name__ == "__main__":
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 80
    main(limit)
