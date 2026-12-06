# -*- coding: utf-8 -*-
"""HTTP 版 X 客户端：不依赖浏览器，用 GraphQL + cookie 抓关注列表

优点：快（~1s/页）、不占内存；缺点：受 X 接口限流，需要节流。
"""
import json
import time

from .x_timeline import XWeb


def _extract_users(node, out, depth=0):
    """递归提取 __typename == User 的对象（深度放到 30）"""
    if depth > 30 or not node:
        return
    if isinstance(node, dict):
        if node.get("__typename") == "User" and node.get("rest_id"):
            out.append(node)
            return
        for v in node.values():
            _extract_users(v, out, depth + 1)
    elif isinstance(node, list):
        for v in node:
            _extract_users(v, out, depth + 1)


def _extract_cursor(node, out, depth=0):
    if depth > 30 or not node:
        return
    if isinstance(node, dict):
        if node.get("__typename") == "TimelineTimelineCursor" and node.get("value"):
            out.append((node.get("cursorType") or "Bottom", node.get("value")))
        for v in node.values():
            _extract_cursor(v, out, depth + 1)
    elif isinstance(node, list):
        for v in node:
            _extract_cursor(v, out, depth + 1)


def to_user(raw):
    core = raw.get("core") or {}
    legacy = raw.get("legacy") or {}
    counts = raw.get("relationship_counts") or {}
    bio = ((raw.get("profile_bio") or {}).get("description")
           or legacy.get("description") or "")
    return {
        "id": raw.get("rest_id") or "",
        "screen_name": core.get("screen_name") or "",
        "name": core.get("name") or "",
        "bio": bio,
        # 关注数/粉丝数在 relationship_counts，tweet_counts 是发帖数
        "followers": counts.get("followers") or legacy.get("followers_count") or 0,
        "following": counts.get("following") or legacy.get("friends_count") or 0,
        "tweets": raw.get("tweet_counts") or legacy.get("statuses_count") or 0,
        "platform": "x",
    }


class XHTTP:
    def __init__(self, cookie_path, log=print):
        self.web = XWeb(cookie_path)
        self.log = log

    def user_id(self, screen_name):
        return self.web.user_id(screen_name)

    def following(self, user_id, cursor="", count=20):
        """返回 (users, next_cursor)"""
        j = self.web.gql("Following", {"userId": str(user_id), "count": count,
                                       "cursor": cursor, "includePromotedContent": False})
        raws = []
        _extract_users(j, raws)
        cur = []
        _extract_cursor(j, cur)
        nxt = ""
        for kind, val in cur:
            if kind == "Bottom":
                nxt = val
        return [to_user(r) for r in raws if r.get("rest_id")], nxt

    def following_all(self, user_id, pages=3, delay=1.2):
        out, cursor, seen = [], "", set()
        for _ in range(pages):
            users, nxt = self.following(user_id, cursor)
            for u in users:
                if u["id"] and u["id"] not in seen:
                    seen.add(u["id"])
                    out.append(u)
            if not nxt or nxt == cursor:
                break
            cursor = nxt
            time.sleep(delay)
        return out
