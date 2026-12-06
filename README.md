# mtf-finder-x

**X（Twitter）「关注关系滚雪球」爬虫 · GraphQL 接口版 · 自带网页面板**

从少量种子账号出发，沿着「谁关注了谁」做广度优先遍历，抓取公开简介里的年龄、身高、体重、精神疾病自述，并统计关键词。

> 仅用于个人数据整理，只抓公开信息。请遵守平台条款、控制频率。

---

## 中文说明

### 原理

```
种子账号（你关注的 / 搜索到的）
      │  GraphQL: Following(userId, cursor)
      ▼
   一批账号 ──► 中文 + 简介像药娘 ? 入队继续扩展
                        │
                        ▼
                  滚雪球直到队列空
```

- 调用 X 网页端自己的 GraphQL 接口（`UserByScreenName` / `Following`）
- 请求在你本机浏览器上下文里发出，自动带上登录态
- 每抓到一个账号就落盘，可断点续跑

### 安装
### 环境准备（国内网络 / 缺系统库时）

```bash
bash scripts/setup_env.sh
```

脚本会：把 apt 源换成阿里云 → 装 Chromium 依赖 → 用阿里云 PyPI 装 Playwright → 从 npmmirror 下浏览器 → 自检。


需要 **Python 3.9+** 和 **Playwright**：

```bash
git clone https://github.com/<you>/mtf-finder-x.git
cd mtf-finder-x
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
```

### 准备 cookie

1. 浏览器登录 <https://x.com>
2. `F12` → **Application** → **Cookies** → `https://x.com`
3. 复制 `auth_token` 和 `ct0`：

```json
{
  "auth_token": "...",
  "ct0": "..."
}
```

4. 保存为 `cookies/x.json`

### 使用

```bash
python run_panel.py                                  # 面板：http://127.0.0.1:8788
python run_x.py --cookie cookies/x.json --pages 2    # 命令行
python run_x.py --pages 2 --max-expand 300
```

参数：`--pages` 每个账号翻几页关注；`--max-expand` 最多扩展多少个账号；`--no-headless` 显示浏览器窗口。


### Windows 说明

本项目原先在 Linux 上开发，以下几处已改为跨平台：

- `search_crawl.py` / `star_expand.py` / `harvest_followers.py` 中硬编码的 Chromium 路径
  改为使用 Playwright 自带浏览器；如需指定其他浏览器，设环境变量 `MFX_CHROME`。
- `star_expand.py` 的 `features` 文件路径由 `/tmp/feat_sidebar.json` 改为 `data/feat_sidebar.json`。
- 面板「停止」在 Windows 下改用 `taskkill /T /F`，会连 Chromium 子进程一起结束
  （Windows 没有 POSIX 进程组，原来只杀主进程会留下孤儿浏览器）。

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
python run_panel.py
```

`search_crawl.py` 用的是有头模式（会真的弹出浏览器窗口），Windows 下直接运行即可，
不需要 `xvfb-run`。


### 发现更多账号（关注图抓干之后）

关注关系抓饱和后，用这三个脚本继续挖（都只用 `config.py` 里的判定关键词）：

```bash
# 1. 搜索页深翻（最有效）：每种关键词往下翻 70 屏
xvfb-run -a python3 -u search_crawl.py              # 或指定关键词

# 2. 相似账号推荐 BFS：对药娘账号调 SidebarUserRecommendations
python3 -u star_expand.py 2000

# 3. 关注者页（页面侧请求，规避签名限制）
python3 -u harvest_followers.py 40
```

实测（31,155 → 32,364）：搜索「药娘」深翻贡献了绝大部分新增药娘，其余关键词基本饱和。


### 离世 / 自杀未遂信号（新增）

```bash
python3 mortality_scan.py --limit 200 --workers 6   # 扫最近帖子回复里的 RIP/节哀
```

- 只做**聚合统计**，报告不含昵称与链接
- 「疑似离世」与「自述未遂」分字段统计，不合并
- 方法只到粗类别（药物/窒息/坠落/切割/吸入），不细分物质
- 结果写 `data/mortality_posts.jsonl`，支持断点续跑


### 常驻守护进程（跨平台）

```bash
python daemon.py --task mortality --engine hybrid     # 扫描离世信号（HTTP 优先，失败用浏览器）
python daemon.py --task expand    --engine http       # 滚雪球扩账号
python daemon.py --task mortality --engine playwright --limit 50 --once   # 只跑一轮
```

特点：

- **一个浏览器实例反复用**，不随任务开关；浏览器崩溃自动重启，进程本身不退
- **断点续跑**：每处理完一条立即落盘，重启从断点继续
- **自适应等待**：等元素出现而不是固定 sleep
- **三引擎**：`playwright`（稳）/ `http`（快、省内存，实测 5 秒/账号）/ `hybrid`（HTTP 优先，失败降级浏览器）
- 状态写入 `data/daemon_status.json`，面板可直接读

平台差异：

| 平台 | 说明 |
|---|---|
| Windows | 直接 `python daemon.py`，脚本已处理事件循环策略 |
| Linux / 手机 PRoot | 同上；无显示器时 `xvfb-run -a python daemon.py ...` |
| 后台常驻 | Linux: `nohup ... &` 或 systemd；Windows: 任务计划程序 |

### 输出

| 文件 | 内容 |
|---|---|
| `data/x_users.jsonl` | 原始数据 |
| `data/x_report.txt` | 统计报告 |
| `data/x_report.csv` | 逐人明细 |

### 已知限制

- X 的 GraphQL `queryId` 会随前端发版轮换，失效时接口返回 404（改 `config.py` 里的 ID）
- 只能看到**公开**的关注列表
- 简介是自述信息，统计只能看趋势

---

## English

**X (Twitter) "following-graph snowball" scraper — GraphQL API, with a web panel.**

Starts from a few seed accounts and walks the follow graph breadth-first, collecting public bio info (age / height / weight / mental-health mentions) plus keyword stats.

> For personal data organization only. Public information only. Respect platform terms and rate limits.

### How it works

```
seed accounts
      │  GraphQL: Following(userId, cursor)
      ▼
  batch ──► Chinese bio + looks like mtf ? enqueue and expand
                    │
                    ▼
              snowball until the queue is empty
```

- Calls the same GraphQL endpoints the X web app uses
- Requests run inside a real browser context, so your session signs them
- Every account is persisted as it is found — resumable

### Install

Requires **Python 3.9+** and **Playwright**:

```bash
git clone https://github.com/<you>/mtf-finder-x.git
cd mtf-finder-x
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
```

### Cookies

Log in at <https://x.com>, open DevTools → **Application → Cookies → https://x.com**, copy `auth_token` and `ct0` into `cookies/x.json`.

### Usage

```bash
python run_panel.py                                 # panel at http://127.0.0.1:8788
python run_x.py --cookie cookies/x.json --pages 2
```


### Finding more accounts (after the follow graph saturates)

```bash
xvfb-run -a python3 -u search_crawl.py     # deep search pagination (most effective)
python3 -u star_expand.py 2000             # similar-account BFS
python3 -u harvest_followers.py 40         # followers page capture
```
All three use only the keywords defined in `config.py`.

### Output

`data/x_users.jsonl`, `data/x_report.txt`, `data/x_report.csv`

### Limitations

- GraphQL `queryId`s rotate with X releases (update `config.py` if you get 404s)
- Only **public** following lists are visible
- Bios are self-reported; treat numbers as trends

---

MIT License
