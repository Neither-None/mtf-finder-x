# -*- coding: utf-8 -*-
"""X (Twitter) 药娘账号抓取：GraphQL + 关注关系图 BFS

用法：
    python run_x.py --cookie cookies/x.json --pages 2
"""
import json
import os
import random
import re
import time
from urllib.parse import quote

from playwright.sync_api import sync_playwright

from config import COOKIES, DATA, X_BEARER, X_QUERY_IDS
from scrapers.analyze import has_cjk, is_yaoniang, kw_hit
from scrapers.browser import launch_browser
from scrapers.store import Store

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

JS_FETCH = """async ([url, bearer]) => {
  const ct0 = (document.cookie.match(/ct0=([^;]+)/) || [])[1] || '';
  const res = await fetch(url, {headers: {
    authorization: "Bearer " + bearer,
    "x-csrf-token": ct0,
    "x-twitter-auth-type": "OAuth2Session",
    "x-twitter-active-user": "yes"
  }});
  return {status: res.status, text: await res.text()};
}"""


def parse_user(u):
    if not isinstance(u, dict):
        return None
    rid = u.get("rest_id")
    core = u.get("core") or {}
    if not rid or not core.get("screen_name"):
        return None
    bio = (u.get("profile_bio") or {}).get("description") or ""
    rel = u.get("relationship_counts") or {}
    tc = u.get("tweet_counts") or {}
    return {
        "id": str(rid),
        "screen_name": core.get("screen_name") or "",
        "name": core.get("name") or "",
        "bio": bio,
        "followers": rel.get("followers") or 0,
        "following": rel.get("following") or 0,
        "tweets": tc.get("tweets") or 0,
        "created_at": core.get("created_at") or "",
        "platform": "x",
    }


class XClient:
    def __init__(self, cookie_path, headless=True, browser_path=None):
        c = json.load(open(cookie_path, encoding="utf-8"))
        self.p = sync_playwright().start()
        self.b = launch_browser(self.p, headless=headless, executable=browser_path)
        self.ctx = self.b.new_context(user_agent=UA, viewport={"width": 1280, "height": 900})
        self.ctx.add_cookies([
            {"name": "auth_token", "value": c["auth_token"], "domain": ".x.com", "path": "/",
             "httpOnly": True, "secure": True, "sameSite": "None"},
            {"name": "ct0", "value": c["ct0"], "domain": ".x.com", "path": "/",
             "httpOnly": False, "secure": True, "sameSite": "None"},
        ])
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(45000)
        self.page.goto("https://x.com/home", timeout=90000, wait_until="domcontentloaded")
        self.page.wait_for_timeout(3000)

    def call(self, op, variables):
        url = ("https://x.com/i/api/graphql/%s/%s?variables=%s"
               % (X_QUERY_IDS[op], op,
                  quote(json.dumps(variables, separators=(",", ":"), ensure_ascii=False))))
        try:
            r = self.page.evaluate(JS_FETCH, [url, X_BEARER])
        except Exception:
            try:
                self.page.close()
            except Exception:
                pass
            self.page = self.ctx.new_page()
            try:
                self.page.goto("https://x.com/home", timeout=60000, wait_until="domcontentloaded")
            except Exception:
                pass
            return {"error": "timeout"}
        if r["status"] == 429:
            return {"error": "429"}
        try:
            return json.loads(r["text"])
        except Exception:
            return {"error": r["status"]}

    def profile(self, handle):
        j = self.call("UserByScreenName", {"screen_name": handle})
        try:
            return parse_user(j["data"]["user"]["result"])
        except Exception:
            return None

    def following(self, user_id, cursor=None, count=100):
        j = self.call("Following", {"userId": str(user_id), "count": count, "cursor": cursor,
                                    "withGutenbergEnabled": False, "includePromotedContent": False})
        users, nxt = [], None
        try:
            instr = j["data"]["user"]["result"]["timeline"]["timeline"]["instructions"]
        except Exception:
            return users, None
        for ins in instr:
            if not ins.get("entries"):
                continue
            for e in ins["entries"]:
                c = e.get("content") or {}
                if c.get("cursorType") == "Bottom":
                    nxt = c.get("value")
                    continue
                # 新版 X：用户对象在 content.itemContent.user_results
                # 旧版则在 content.user_results，两种都兼容
                ic = c.get("itemContent") or {}
                u = (ic.get("user_results") or c.get("user_results") or {}).get("result")
                pu = parse_user(u) if u else None
                if pu:
                    users.append(pu)
        return users, nxt

    def close(self):
        try:
            self.b.close()
        finally:
            self.p.stop()


def crawl(cookie_path, pages=2, max_expand=300, headless=True, browser_path=None, log=print):
    os.makedirs(DATA, exist_ok=True)
    store = Store(os.path.join(DATA, "x_users.jsonl"))
    users = store.load()
    log("已有 %d 条记录" % len(users))

    # 队列：药娘优先，其次关注数多的中文账号
    hi, lo = [], []
    for u in users.values():
        if (u.get("following") or 0) < 20 or not has_cjk((u.get("name") or "") + (u.get("bio") or "")):
            continue
        (hi if is_yaoniang(u) else lo).append((u.get("following") or 0, u["screen_name"]))
    hi.sort(key=lambda x: -x[0])
    lo.sort(key=lambda x: -x[0])
    queue = [n for _, n in hi] + [n for _, n in lo]
    log("队列 %d 个账号" % len(queue))

    client = XClient(cookie_path, headless=headless, browser_path=browser_path)
    visited = set()
    expanded = 0
    try:
        while queue and expanded < max_expand:
            handle = queue.pop(0)
            if handle.lower() in visited:
                continue
            visited.add(handle.lower())
            u = client.profile(handle)
            time.sleep(random.uniform(1.5, 2.8))
            if not u:
                continue
            if store.add(u):
                log("  + 新账号 @%s" % handle)
            if (u.get("following") or 0) < 20 or not has_cjk(u["name"] + u["bio"]):
                continue
            cursor = None
            for p in range(pages):
                got, cursor = client.following(u["id"], cursor=cursor)
                if not got:
                    time.sleep(20)
                    got, cursor = client.following(u["id"], cursor=cursor)
                added = 0
                for g in got or []:
                    if store.add(g):
                        added += 1
                    if (is_yaoniang(g) and g["screen_name"].lower() not in visited
                            and g["screen_name"] not in queue):
                        queue.insert(0, g["screen_name"])
                log("  @%s p%d +%d 总 %d 队列 %d"
                    % (handle, p + 1, added, store.count(), len(queue)))
                time.sleep(random.uniform(2.0, 3.5))
                if not cursor:
                    break
            expanded += 1
            if expanded % 10 == 0:
                log("== 已扩展 %d 个，总计 %d 条" % (expanded, store.count()))
    finally:
        client.close()
    log("完成，共 %d 条" % store.count())
    return store.count()
