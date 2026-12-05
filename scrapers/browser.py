# -*- coding: utf-8 -*-
"""跨平台启动 Chromium

优先级：
  1. MFX_CHROME 环境变量指定的可执行文件
  2. Playwright 自带的 Chromium（python -m playwright install chromium）
  3. 本机已安装的 Google Chrome / Microsoft Edge（channel）

代理：
  MFX_PROXY=http://host:port 时所有浏览器流量走该代理。
  Chromium 不读 HTTPS_PROXY 环境变量，必须通过 launch(proxy=...) 显式指定。

Windows 上用 channel 可以省掉 200MB 的 Chromium 下载。
"""
import os

DEFAULT_ARGS = ["--no-sandbox", "--disable-dev-shm-usage"]


def _proxy():
    return os.environ.get("MFX_PROXY") or os.environ.get("HTTPS_PROXY") or ""


def _kwargs(headless, args, proxy):
    kw = dict(headless=headless, args=args)
    if proxy:
        kw["proxy"] = {"server": proxy}
    return kw


def launch_browser(p, headless=True, args=None, executable=None):
    args = list(args or DEFAULT_ARGS)
    exe = executable or os.environ.get("MFX_CHROME") or None
    proxy = _proxy()
    base = _kwargs(headless, args, proxy)

    if exe:
        return p.chromium.launch(executable_path=exe, **base)

    errors = []
    try:
        return p.chromium.launch(**base)
    except Exception as e:
        errors.append("bundled: %s" % e)

    for ch in ("chrome", "msedge"):
        try:
            return p.chromium.launch(channel=ch, **base)
        except Exception as e:
            errors.append("%s: %s" % (ch, e))

    raise RuntimeError(
        "无法启动浏览器。请执行 `python -m playwright install chromium`，"
        "或安装 Chrome/Edge，或用环境变量 MFX_CHROME 指定浏览器路径。\n"
        + "\n".join("  - " + x for x in errors)
    )
