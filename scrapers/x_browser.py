# -*- coding: utf-8 -*-
"""Playwright 版 X 抓取：读主页推文 + 帖子详情页的回复

用途：mortality_scan 的浏览器后端，也适合绕过 GraphQL 限流。
"""
import json
import os
import re
import time

from playwright.sync_api import sync_playwright

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36")

PROFILE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "browser_profile")


class XBrowser:
    def __init__(self, cookie_path, headless=True, profile_dir=None, log=print):
        ck = json.load(open(cookie_path, encoding="utf-8"))
        self.log = log
        self._pw = sync_playwright().start()
        self.ctx = self._pw.chromium.launch_persistent_context(
            profile_dir or PROFILE_DIR,
            headless=headless,
            user_agent=UA,
            viewport={"width": 1280, "height": 900},
            args=["--no-sandbox", "--disable-dev-shm-usage",
                  "--disable-blink-features=AutomationControlled",
                  "--disable-gpu", "--disable-extensions",
                  "--blink-settings=imagesEnabled=false",
                  "--js-flags=--max-old-space-size=256"],
            locale="zh-CN",
        )
        cookies = []
        for name in ("auth_token", "ct0"):
            if ck.get(name):
                cookies.append({"name": name, "value": ck[name], "domain": ".x.com", "path": "/",
                                "httpOnly": name == "auth_token", "secure": True, "sameSite": "None"})
        if cookies:
            self.ctx.add_cookies(cookies)
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        try:
            self.page.route("**/*", self._route)
        except Exception:
            pass
        self._accept_cookies()

    @staticmethod
    def _route(route):
        """屏蔽图片/视频/字体：省内存、提速（正文与回复都是文本）"""
        try:
            if route.request.resource_type in ("image", "media", "font"):
                route.abort()
            else:
                route.continue_()
        except Exception:
            try:
                route.continue_()
            except Exception:
                pass

    def _accept_cookies(self):
        """首次访问会弹 Cookie 同意框，不点掉时间线不渲染"""
        try:
            self.page.goto("https://x.com/home", wait_until="domcontentloaded", timeout=45000)
            self.page.wait_for_timeout(2500)
            for label in ("接受所有 Cookie", "接受全部 Cookie", "Accept all cookies", "Accept all"):
                try:
                    btn = self.page.get_by_role("button", name=label)
                    if btn.count():
                        btn.first.click(timeout=3000)
                        self.page.wait_for_timeout(1200)
                        break
                except Exception:
                    continue
        except Exception:
            pass

    def _wait_articles(self, timeout_ms=18000):
        """等 article 出现（自适应，不再固定 sleep）"""
        try:
            self.page.wait_for_selector("article", timeout=timeout_ms, state="attached")
        except Exception:
            return 0
        return self.page.evaluate("() => document.querySelectorAll('article').length")

    def alive(self):
        """浏览器是否还活着（供守护进程判断是否重启）"""
        try:
            return not self.ctx.browser.is_connected() is False and self.page is not None
        except Exception:
            try:
                self.page.evaluate("1+1")
                return True
            except Exception:
                return False

    def close(self):
        try:
            self.ctx.close()
        except Exception:
            pass
        try:
            self._pw.stop()
        except Exception:
            pass

    # ---------- 页面解析 ----------
    def _articles(self):
        return self.page.evaluate("""() => {
            const out = [];
            document.querySelectorAll('article[data-testid="tweet"]').forEach(e => {
                const t = e.querySelector('[data-testid="tweetText"]');
                const r = e.querySelector('[data-testid="reply"]');
                const time = e.querySelector('a[href*="/status/"]');
                out.push({
                    text: t ? t.innerText : '',
                    replyLabel: r ? (r.getAttribute('aria-label') || r.innerText || '') : '',
                    href: time ? time.getAttribute('href') : ''
                });
            });
            return out;
        }""")

    def open_profile(self, handle, wait=4500):
        url = "https://x.com/" + handle.lstrip("@")
        self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        if not self._wait_articles(15000):
            return []
        return self._articles()

    def open_status(self, href, wait=4500, scrolls=1):
        url = href if href.startswith("http") else "https://x.com" + href
        self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        self._wait_articles(12000)
        for _ in range(scrolls):
            self.page.mouse.wheel(0, 2200)
            self.page.wait_for_timeout(1800)
        return self._articles()

    # ---------- 业务 ----------
    @staticmethod
    def _reply_count(label):
        m = re.search(r"(\d[\d,\.]*)\s*(条)?\s*(回复|repl)", label, re.I)
        if m:
            return int(m.group(1).replace(",", "").replace(".", ""))
        return 0

    def account_signals(self, handle, max_tweets=6, reply_limit=30):
        """返回 {tweets: [...], replies: [...], checked: 1}"""
        arts = self.open_profile(handle)
        tweets = []
        for a in arts[:max_tweets]:
            if not a.get("href"):
                continue
            tweets.append({"href": a["href"], "text": a["text"], "replies": self._reply_count(a["replyLabel"])})
        if not tweets:
            return {"tweets": [], "replies": [], "checked": 0}
        target = max(tweets, key=lambda t: t["replies"])
        if target["replies"] <= 0:
            return {"tweets": tweets, "replies": [], "checked": 0}
        det = self.open_status(target["href"])
        replies = [x["text"] for x in det[1:1 + reply_limit] if x.get("text")]
        return {"tweets": tweets, "replies": replies, "checked": 1}
