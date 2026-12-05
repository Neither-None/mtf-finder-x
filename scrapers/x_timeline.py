# -*- coding: utf-8 -*-
"""X 时间线 / 推文详情（纯 HTTP GraphQL，不需要浏览器）

queryId 会随 X 前端发版轮换。取最新 id 的方法：
  1) 带 cookie 请求 https://x.com/home
  2) 抓 main.*.js，正则匹配 operationName / queryId
本模块内置了 2026-12 实测可用的 id，失效时用 refresh_query_ids() 更新。
"""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

# 全局节流：两次请求之间的最小间隔（秒）
MIN_INTERVAL = 1.8
_lock = threading.Lock()
_last = [0.0]

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36")
BEARER = ("AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs"
          "%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA")

QUERY_IDS = {
    "UserByScreenName": "AMIBMjtxEEATh4z8V9GtRg",
    "UserTweets": "D6z-FJI2pKuwEeYYxVIGbg",
    "UserTweetsAndReplies": "FmuxExUC21Xn_C2NwtX5sQ",
    "TweetDetail": "dQDdKtt882nl-Km98FJGSQ",
    "Following": "eDqlbOS46zda8jDT8dEQ_Q",
    "SearchTimeline": "vLHjqbDv7TPFMBkIIO1nOA",
}


class XWeb:
    def __init__(self, cookie_path):
        ck = json.load(open(cookie_path, encoding="utf-8"))
        self.ct0 = ck.get("ct0", "")
        self.cookie = "; ".join("%s=%s" % (k, v) for k, v in ck.items())
        if not self.ct0:
            raise SystemExit("cookie 缺少 ct0")

    def _headers(self):
        return {
            "User-Agent": UA, "Cookie": self.cookie,
            "authorization": "Bearer " + BEARER,
            "x-csrf-token": self.ct0,
            "x-twitter-auth-type": "OAuth2Session",
            "x-twitter-active-user": "yes",
        }

    def get(self, url, tries=6):
        last = None
        for i in range(tries):
            # 全局限速
            with _lock:
                wait = MIN_INTERVAL - (time.time() - _last[0])
                if wait > 0:
                    time.sleep(wait)
                _last[0] = time.time()
            try:
                req = urllib.request.Request(url, headers=self._headers())
                return json.loads(urllib.request.urlopen(req, timeout=45).read().decode())
            except urllib.error.HTTPError as e:
                last = e
                if e.code == 429:
                    time.sleep(45 + i * 30)      # 限流：长退避
                elif e.code in (401, 403):
                    time.sleep(5)
                else:
                    time.sleep(2 + i * 2)
            except Exception as e:
                last = e
                time.sleep(3 + i * 3)            # SSL / 超时
        raise RuntimeError("请求失败: %s" % str(last)[:80])

    def gql(self, op, variables):
        qid = QUERY_IDS[op]
        params = {"variables": json.dumps(variables, separators=(",", ":"))}
        url = "https://x.com/i/api/graphql/%s/%s?%s" % (qid, op, urllib.parse.urlencode(params))
        return self.get(url)

    # ---------- 业务 ----------
    def user_id(self, screen_name):
        j = self.gql("UserByScreenName", {"screen_name": screen_name.lstrip("@")})
        return j["data"]["user"]["result"]["rest_id"]

    def last_tweets(self, user_id, count=8):
        """返回 [{id, text, created_at, replies}]"""
        j = self.gql("UserTweets", {"userId": user_id, "count": count,
                                    "includePromotedContent": False, "withVoice": False})
        out = []
        u = j.get("data", {}).get("user", {}).get("result", {}) or {}
        tl = (u.get("timeline") or u.get("timeline_v2") or {}).get("timeline", {}).get("instructions", [])
        entries = []
        for ins in tl:
            if isinstance(ins.get("entries"), list):
                entries.extend(ins["entries"])
            if isinstance(ins.get("entry"), dict):
                entries.append(ins["entry"])
        for e in entries:
            for cont in _contents(e):
                r = cont.get("tweet_results", {}).get("result", {})
                if not r or r.get("__typename") != "Tweet":
                    continue
                legacy = r.get("legacy") or {}
                out.append({
                    "id": r.get("rest_id"),
                    "text": legacy.get("full_text") or "",
                    "created_at": legacy.get("created_at") or "",
                    "replies": legacy.get("reply_count") or 0,
                })
        return out

    def replies(self, tweet_id, limit=30):
        """返回该推文下的回复文本列表"""
        j = self.gql("TweetDetail", {
            "focalTweetId": tweet_id, "with_rux_injections": False,
            "includePromotedContent": False, "withCommunity": True,
            "withQuickPromoteEligibilityTweetFields": False,
            "withBirdwatchNotes": False, "withVoice": True,
        })
        texts = []
        d = j.get("data", {}) or {}
        ins = (d.get("threaded_conversation_with_injections_v2") or {}).get("instructions", [])
        for i in ins:
            ents = list(i.get("entries") or [])
            for e in ents:
                content = e.get("content", {}) or {}
                for it in content.get("items", []) or []:
                    r = ((it.get("item", {}) or {}).get("itemContent", {}) or {}).get("tweet_results", {}).get("result", {})
                    t = (r.get("legacy") or {}).get("full_text")
                    if t:
                        texts.append(t)
                r2 = (content.get("itemContent", {}) or {}).get("tweet_results", {}).get("result", {})
                t2 = (r2.get("legacy") or {}).get("full_text")
                if t2:
                    texts.append(t2)
            if len(texts) >= limit:
                break
        return texts[:limit]


def refresh_query_ids(cookie_path, out_path=None):
    """从线上 bundle 重新抓 queryId"""
    ck = json.load(open(cookie_path, encoding="utf-8"))
    cookie = "; ".join("%s=%s" % (k, v) for k, v in ck.items())
    home = urllib.request.urlopen(urllib.request.Request(
        "https://x.com/home", headers={"User-Agent": UA, "Cookie": cookie}), timeout=45).read().decode("utf-8", "ignore")
    srcs = re.findall(r'src="(https://abs\.twimg\.com/[^"]*main[^"]*\.js)"', home)
    ops = {}
    for s in srcs[:3]:
        js = urllib.request.urlopen(urllib.request.Request(s, headers={"User-Agent": UA}), timeout=90).read().decode("utf-8", "ignore")
        for m in re.finditer(r'queryId:"([A-Za-z0-9_-]{15,30})"[^}]{0,200}?operationName:"([A-Za-z0-9_]+)"', js):
            ops[m.group(2)] = m.group(1)
        for m in re.finditer(r'operationName:"([A-Za-z0-9_]+)"[^}]{0,200}?queryId:"([A-Za-z0-9_-]{15,30})"', js):
            ops.setdefault(m.group(1), m.group(2))
    if out_path:
        json.dump(ops, open(out_path, "w", encoding="utf-8"), indent=1)
    return ops


def _contents(entry):
    """从一个 entry 里取出所有 content（单条 / 会话 items / module）"""
    c = entry.get("content", {}) or {}
    if c.get("itemContent"):
        yield c
        return
    for it in c.get("items", []) or []:
        ic = (it.get("item", {}) or {}).get("itemContent")
        if ic:
            yield ic
    for mod in (c.get("items") or []):
        pass
