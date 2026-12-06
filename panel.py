# -*- coding: utf-8 -*-
"""网页控制面板：X / 抖音 两套爬虫的启动、停止、状态、报告

    python run_panel.py           # http://127.0.0.1:8789
"""
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import Counter

import http.server

from config import DATA, ROOT
from scrapers.analyze import analyze, is_yaoniang, render_text
from scrapers.store import Store

PORT = 8789

SOURCES = {
    "x": {"label": "X / Twitter", "script": "run_x.py", "store": os.path.join(DATA, "x_users.jsonl"),
          "report": os.path.join(DATA, "x_report.txt"), "cookie": "cookies/x.json"},
}

_state = {k: {"proc": None, "log": os.path.join(DATA, "crawl_%s.log" % k)} for k in SOURCES}
_state["scan"] = {"proc": None, "log": os.path.join(DATA, "scan.log")}
_lock = threading.Lock()
_report_state = {k: {"last": "-", "busy": False} for k in SOURCES}
_report_state["scan"] = {"last": "-", "busy": False}
_report_lock = threading.Lock()

# 统计快照：后台线程算好放这里，/api/stats 直接取，不再每次请求重算全库
_snapshot = {k: {"sig": None, "data": None} for k in SOURCES}
REFRESH_SECONDS = 4.0


def _store(key):
    return Store(SOURCES[key]["store"])


def _sig(key):
    """数据文件签名 (mtime_ns, size)：变了才需要重算"""
    try:
        st = os.stat(SOURCES[key]["store"])
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _compute(key):
    return analyze(_store(key).load())


def _refresh_loop(key, interval=REFRESH_SECONDS):
    while True:
        try:
            sig = _sig(key)
            cur = _snapshot[key]
            if sig != cur["sig"] or cur["data"] is None:
                data = _compute(key)
                cur["data"] = data
                cur["sig"] = sig
        except Exception:
            pass
        time.sleep(interval)


def _pidfile(key):
    return os.path.join(DATA, "crawl_%s.pid" % key)


def _save_pid(key, pid):
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(_pidfile(key), "w", encoding="utf-8") as f:
            f.write(str(pid))
    except Exception:
        pass


def _read_pid(key):
    try:
        with open(_pidfile(key), encoding="utf-8") as f:
            return int(f.read().strip())
    except Exception:
        return None


def _clear_pid(key):
    try:
        os.remove(_pidfile(key))
    except OSError:
        pass


def _pid_alive(pid):
    """跨平台判断进程是否存活。

    注意：Windows 上不能用 os.kill(pid, 0) —— CPython 会直接 TerminateProcess，
    等于把进程杀掉。
    """
    if not pid:
        return False
    if os.name == "nt":
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        h = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            if not ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def _running_pid(key):
    """正在运行的 pid：优先内存里的 Popen，其次磁盘 pid 文件（面板重启后仍能认领）"""
    p = _state[key]["proc"]
    if p is not None and p.poll() is None:
        return p.pid
    pid = _read_pid(key)
    if pid and _pid_alive(pid):
        return pid
    return None


SCAN_KEY = "scan"


def scan_pid():
    return _running_pid(SCAN_KEY)


def scan_start():
    if scan_pid():
        return "扫描已在运行"
    logf = open(os.path.join(DATA, "scan.log"), "a", encoding="utf-8")
    logf.write("\n=== 启动扫描 %s ===\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
    logf.flush()
    try:
        proc = subprocess.Popen(
            [sys.executable, "daemon.py", "--task", "mortality", "--engine", "hybrid"],
            cwd=ROOT, stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=True, env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
    finally:
        logf.close()
    _state[SCAN_KEY]["proc"] = proc
    _save_pid(SCAN_KEY, proc.pid)
    return "扫描已启动（pid %d）" % proc.pid


def scan_stop():
    pid = scan_pid()
    if not pid:
        return "扫描未在运行"
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.kill(pid, signal.SIGTERM)
            time.sleep(1)
            if _pid_alive(pid):
                os.kill(pid, signal.SIGKILL)
    except Exception as e:
        return "停止失败：%s" % str(e)[:60]
    _clear_pid(SCAN_KEY)
    return "扫描已停止"


def scan_status():
    """读扫描进度：记录数 / 疑似数 / 运行状态"""
    out = {"scan_running": scan_pid() is not None, "scan_done": 0, "scan_hits": 0, "scan_total": 0}
    try:
        path = os.path.join(DATA, "mortality_posts.jsonl")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        r = json.loads(line)
                    except Exception:
                        continue
                    if r.get("id") and not r.get("error"):
                        out["scan_done"] += 1
                        if r.get("hit"):
                            out["scan_hits"] += 1
    except Exception:
        pass
    return out


def stats(key):
    cur = _snapshot[key]
    data = cur["data"]
    if data is None:                       # 首次请求，同步算一次
        data = _compute(key)
        cur["data"] = data
        cur["sig"] = _sig(key)
    s = dict(data)
    s["platform"] = key
    s["label"] = SOURCES[key]["label"]
    s["running"] = _running_pid(key) is not None
    s["last_report"] = _report_state[key]["last"]
    tail = []
    try:
        with open(_state[key]["log"], encoding="utf-8", errors="replace") as f:
            tail = [l.rstrip() for l in f.readlines()[-10:]]
    except Exception:
        pass
    s["log"] = tail
    s.update(scan_status())
    try:
        p2 = os.path.join(DATA, "mortality_posts.jsonl")
        if os.path.exists(p2):
            n = sum(1 for _ in open(p2, encoding="utf-8"))
            s["mortality_scan"] = n
    except Exception:
        pass
    return s


def _is_running(key):
    return _running_pid(key) is not None


def start(key):
    with _lock:
        if _is_running(key):
            return "已经在运行"
        ck = os.path.join(ROOT, SOURCES[key]["cookie"])
        if not os.path.exists(ck):
            return "缺少 cookie 文件：%s（见 README）" % SOURCES[key]["cookie"]
        log = open(_state[key]["log"], "a", encoding="utf-8")
        log.write("\n=== 启动 %s %s ===\n" % (key, time.strftime("%Y-%m-%d %H:%M:%S")))
        log.flush()
        try:
            proc = subprocess.Popen(
                [sys.executable, SOURCES[key]["script"], "--cookie", SOURCES[key]["cookie"]],
                cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                start_new_session=True, env={**os.environ, "PYTHONUNBUFFERED": "1"},
            )
        finally:
            log.close()          # 子进程已继承句柄；父进程不关闭会漏句柄
        _state[key]["proc"] = proc
        _save_pid(key, proc.pid)
        return "已启动（pid %d）" % proc.pid


def stop(key):
    with _lock:
        pid = _running_pid(key)
        if not pid:
            _clear_pid(key)
            return "没有在运行"
        ok = False
        if os.name == "nt":
            # Windows 没有进程组：用 taskkill /T 把 Chromium 子进程一起结束
            try:
                r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
                ok = (r.returncode == 0)
            except Exception:
                ok = False
        else:
            try:
                os.killpg(os.getpgid(pid), signal.SIGTERM)
                ok = True
            except Exception:
                try:
                    os.kill(pid, signal.SIGTERM)
                    ok = True
                except Exception:
                    ok = False
        if not ok:
            p = _state[key]["proc"]
            if p is not None:
                try:
                    p.terminate()
                    ok = True
                except Exception:
                    ok = False
        if not ok:
            return "停止失败（pid %s 仍在运行）" % pid
        _clear_pid(key)
        return "已停止"


def make_report(key):
    with _report_lock:
        if _report_state[key]["busy"]:
            return "正在生成"
        _report_state[key]["busy"] = True

    def work():
        try:
            store = _store(key)
            users = store.load()
            s = analyze(users)
            title = "X 中文药娘账号统计" if key == "x" else "抖音关注分类结果"
            text = render_text(s, users, title=title)
            path = SOURCES[key]["report"]
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            # csv
            import csv
            csv_path = path.replace(".txt", ".csv")
            from scrapers.analyze import parse_profile
            rows = []
            for u in users.values():
                if not is_yaoniang(u):
                    continue
                bio = u.get("bio") or u.get("signature") or ""
                info = parse_profile(bio)
                low = bio.lower()
                from config import MENTAL
                mental = [lab for lab, kws in MENTAL if any(k in low for k in kws)]
                rows.append({
                    "screen_name": u.get("screen_name", ""),
                    "name": u.get("name", ""),
                    "followers": u.get("followers", 0),
                    "age": info.get("年龄", ""),
                    "height_cm": info.get("身高", ""),
                    "weight_kg": info.get("体重", ""),
                    "mental": ";".join(mental),
                    "bio": bio.replace("\n", " "),
                })
            if rows:
                with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                    w.writeheader()
                    w.writerows(rows)
            _report_state[key]["last"] = time.strftime("%H:%M:%S")
        except Exception as e:
            _report_state[key]["last"] = "失败: %s" % str(e)[:40]
        finally:
            _report_state[key]["busy"] = False

    threading.Thread(target=work, daemon=True).start()
    return "开始生成报告"


HTML = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>社媒抓取面板</title>
<style>
:root{--bg:#0b0f16;--card:#141b26;--line:#233044;--fg:#e8eef7;--mut:#8fa0b8;--blue:#5BCEFA;--pink:#F5A9B8;--ok:#35d07f;--bad:#ff6b6b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font-family:-apple-system,"Noto Sans SC",sans-serif;padding:14px}
h1{font-size:17px;margin:0 0 12px}
.tabs{display:flex;gap:8px;margin-bottom:12px}
.tab{flex:1;text-align:center;padding:10px;border-radius:10px;background:#141b26;border:1px solid var(--line);color:var(--mut);font-size:14px}
.tab.on{background:#1b2a3d;color:var(--fg);border-color:#2f5f8a}
.row{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;flex:1;min-width:110px}
.k{font-size:12px;color:var(--mut)}.v{font-size:25px;font-weight:600;margin-top:4px}
.v.blue{color:var(--blue)}
.btn{flex:1;padding:12px;border-radius:12px;border:1px solid var(--line);background:#1b2534;color:var(--fg);font-size:14px;font-weight:600}
.btn.start{border-color:#2f7d55;background:#12351f;color:#7fe3ab}
.btn.stop{border-color:#7d2f2f;background:#351212;color:#ff9c9c}
.dot{display:inline-block;width:9px;height:9px;border-radius:5px;margin-right:6px}
.bars{display:flex;align-items:flex-end;gap:3px;height:80px;margin-top:8px}
.bar{flex:1;background:linear-gradient(180deg,var(--blue),#2b6f92);border-radius:3px 3px 0 0;min-height:2px}
.barlbl{font-size:9px;color:var(--mut);text-align:center;margin-top:2px}
table{width:100%;border-collapse:collapse;font-size:13px}td{padding:3px 0;border-bottom:1px solid #1b2534;color:var(--mut)}
td:last-child{text-align:right;color:var(--fg)}
pre{background:#0e1420;border:1px solid var(--line);border-radius:10px;padding:10px;font-size:11px;line-height:1.5;overflow:auto;max-height:160px;color:#9fb2c9;white-space:pre-wrap}
</style></head><body>
<h1>社媒抓取面板</h1>
<div class="tabs">
  <div class="tab on" id="tab-x" onclick="pick('x')">X / Twitter</div>
</div>
<div class="row">
  <div class="card"><div class="k">状态</div><div class="v" id="st" style="font-size:18px">-</div></div>
  <div class="card"><div class="k">总账号</div><div class="v" id="total">-</div></div>
  <div class="card"><div class="k">药娘</div><div class="v blue" id="yn">-</div></div>
</div>
<div class="row">
  <div class="card" style="min-width:100%"><div class="k">扫描死亡人数 <span id="scanst" style="float:right"></span></div>
    <div id="scanbody" style="font-size:13px;line-height:1.9;margin-top:6px;color:var(--mut)"></div>
    <div style="display:flex;gap:10px;margin-top:10px">
      <button class="btn start" onclick="sc('start')">开启扫描</button>
      <button class="btn stop" onclick="sc('stop')">停止扫描</button>
    </div>
  </div>
</div>
<div class="row">
  <button class="btn start" onclick="ctl('start')">开始抓取</button>
  <button class="btn stop" onclick="ctl('stop')">停止</button>
  <button class="btn" onclick="ctl('report')">生成报告</button>
</div>
<div class="row">
  <div class="card"><div class="k">年龄中位</div><div class="v" id="amed">-</div></div>
  <div class="card"><div class="k">体重中位</div><div class="v" id="wmed">-</div></div>
  <div class="card"><div class="k">身高中位</div><div class="v" id="hmed">-</div></div>
</div>
<div class="card" style="margin-bottom:10px"><div class="k">年龄分布</div><div class="bars" id="bars"></div><div id="barlbls" style="display:flex;gap:3px"></div></div>
<div class="row">
  <div class="card"><div class="k">数据样本</div><div id="body" style="font-size:13px;line-height:1.8;margin-top:6px"></div></div>
  <div class="card"><div class="k">精神疾病自述</div><div id="mental" style="font-size:13px;line-height:1.8;margin-top:6px"></div></div>
  <div class="card"><div class="k">离世 / 未遂信号（疑似）</div><div id="mort" style="font-size:13px;line-height:1.9;margin-top:6px;color:var(--mut)"></div></div>
</div>
<div class="card" style="margin-bottom:10px"><div class="k">关键词命中</div><table id="kw"></table></div>
<div class="card"><div class="k">最近日志 <span id="lastrep" style="float:right"></span></div><pre id="log"></pre></div>
<script>
let cur='x';
function pick(k){cur=k;document.querySelectorAll('.tab').forEach(e=>e.classList.remove('on'));document.getElementById('tab-'+k).classList.add('on');load();}
async function sc(a){const r=await fetch('/api/scan/'+a,{method:'POST'});alert(await r.text());load();}
async function ctl(a){const r=await fetch('/api/'+a+'?src='+cur,{method:'POST'});alert(await r.text());load();}
const set=(id,v)=>document.getElementById(id).textContent=v;
async function load(){
  try{
    const d=await (await fetch('/api/stats?src='+cur)).json();
    document.getElementById('st').innerHTML='<span class="dot" style="background:'+(d.running?'var(--ok)':'var(--bad)')+'"></span>'+(d.running?'运行中':'已停止');
    set('total',d.total);set('yn',d.yaoniang);
    set('amed',d.age_n?d.age_med+' 岁':'-');set('wmed',d.w_n?d.w_med+' kg':'-');set('hmed',d.h_n?d.h_med+' cm':'-');
    set('lastrep','报告：'+(d.last_report||'-'));
    const dist=d.age_dist||{},ks=Object.keys(dist),mx=Math.max(1,...ks.map(k=>dist[k]));
    document.getElementById('bars').innerHTML=ks.map(k=>'<div class="bar" style="height:'+Math.max(2,dist[k]/mx*76)+'px" title="'+k+'岁 '+dist[k]+'人"></div>').join('');
    document.getElementById('barlbls').innerHTML=ks.map(k=>'<div class="barlbl" style="flex:1">'+k+'</div>').join('');
    const seg=(n,t)=>n?t:'无样本';
    document.getElementById('body').innerHTML=seg(d.age_n,'年龄 '+d.age_n+' 样本 · '+d.age_min+'-'+d.age_max+' 岁 · 中位 '+d.age_med)+'<br>'+seg(d.w_n,'体重 '+d.w_n+' 样本 · 中位 '+d.w_med+'kg')+'<br>'+seg(d.h_n,'身高 '+d.h_n+' 样本 · 中位 '+d.h_med+'cm');
    document.getElementById('mental').innerHTML=Object.entries(d.mental||{}).map(([k,v])=>k+' <b style="float:right;color:var(--fg)">'+v+'</b>').join('<br>');
    var scRun=d.scan_running;
    document.getElementById('scanst').innerHTML='<span class="dot" style="background:'+(scRun?'var(--ok)':'var(--bad)')+'"></span>'+(scRun?'扫描中':'已停止');
    document.getElementById('scanbody').innerHTML='已扫 <b style="color:var(--fg)">'+(d.scan_done||0)+'</b> / '+(d.yaoniang||0)
      +' 个药娘<br>疑似离世 <b style="color:var(--pink)">'+(d.scan_hits||0)+'</b> 个';
    var mo=d.mortality||{};
    document.getElementById('mort').innerHTML='疑似离世 <b style="float:right;color:var(--pink)">'+(mo.deceased_signal||0)+'</b><br>'
      +'自述未遂 <b style="float:right;color:var(--fg)">'+(mo.attempt_signal||0)+'</b><br>'
      +'两者都有 <b style="float:right;color:var(--mut)">'+(mo.both||0)+'</b>';
    document.getElementById('kw').innerHTML=Object.entries(d.keywords||{}).slice(0,14).map(([k,v])=>'<tr><td>'+k+'</td><td>'+v+'</td></tr>').join('');
    document.getElementById('log').textContent=(d.log||[]).join('\\n');
  }catch(e){set('st','连接失败');}
}
load();setInterval(load,4000);
</script></body></html>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="text/html; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        q = self.path.split("?")[0]
        src = "x"
        if q.startswith("/api/stats"):
            self._send(200, json.dumps(stats(src), ensure_ascii=False), "application/json; charset=utf-8")
        elif q == "/" or q.startswith("/index"):
            self._send(200, HTML)
        else:
            self._send(404, "not found")

    def do_POST(self):
        src = "x"
        if "/api/start" in self.path:
            self._send(200, start(src), "text/plain; charset=utf-8")
        elif "/api/stop" in self.path:
            self._send(200, stop(src), "text/plain; charset=utf-8")
        elif "/api/scan/start" in self.path:
            self._send(200, scan_start(), "text/plain; charset=utf-8")
        elif "/api/scan/stop" in self.path:
            self._send(200, scan_stop(), "text/plain; charset=utf-8")
        elif "/api/report" in self.path:
            self._send(200, make_report(src), "text/plain; charset=utf-8")
        else:
            self._send(404, "not found")

    def log_message(self, *a):
        pass


def serve(port=PORT):
    # 后台线程定期重算统计，/api/stats 只读快照 —— 数据再大也不会卡住面板
    for k in SOURCES:
        threading.Thread(target=_refresh_loop, args=(k,), daemon=True).start()
    print("panel: http://127.0.0.1:%d" % port, flush=True)
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    serve()
