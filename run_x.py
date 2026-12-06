# -*- coding: utf-8 -*-
"""X 抓取入口"""
import argparse

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--cookie", default="cookies/x.json")
    ap.add_argument("--pages", type=int, default=2)
    ap.add_argument("--max-expand", type=int, default=300)
    ap.add_argument("--browser-path", default=None)
    ap.add_argument("--no-headless", action="store_true")
    ap.add_argument("--backend", choices=["http", "browser"], default="http")
    a = ap.parse_args()
    if a.backend == "http":
        from scrapers.x_crawl_http import crawl as crawl_http
        crawl_http(a.cookie, pages=a.pages, max_expand=a.max_expand)
    else:
        from scrapers.x_crawl import crawl
        crawl(a.cookie, pages=a.pages, max_expand=a.max_expand,
              headless=not a.no_headless, browser_path=a.browser_path)
