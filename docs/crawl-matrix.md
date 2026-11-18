# 能爬什么网站：1.18.1 实测记录

- 日期：2026-11-12
- 环境：Windows / Python 3.11 venv / `python -m crawler`（与打包版同一套内核）
- 方式：每个预设跑一次小样本（`--limit 2~3`，B 站 `--delay 1.2`），输出到 `.tmp/matrix/`
- 结论：**11 个内置预设全部可用、0 失败**；另外验证了 JS 渲染站点与任意静态 HTML 站点。

## 内置预设实测

| 站点 key | 类型 | 列表页 | 写入 | 失败 | 耗时* | 关键字段 |
|---|---|---|---|---|---|---|
| `quotes` | 静态 HTML + 详情页 | 1 | 3 | 0 | 12.2s | text / author / tags / born / born_location |
| `books` | 静态 HTML + 翻页 | 1（limit 3 提前停） | 3 | 0 | 15.6s | title / price / rating / availability |
| `github_search` | 公开 JSON API | 1 | 2 | 0 | 3.0s | repo / stars / language / url |
| `stackoverflow_search` | 公开 JSON API | 1 | 2 | 0 | 3.0s | question_id / title / score / answers |
| `bilibili_search` | 公开 JSON API | 1 | 2 | 0 | 0.8s | bvid / title / author / play / danmaku |
| `bilibili_ranking` | 公开 JSON API | 1 | 2 | 0 | 0.5s | bvid / title / author / play |
| `bilibili_popular` | 公开 JSON API | 1 | 2 | 0 | 0.5s | bvid / title / author / play |
| `bilibili_video` | 公开 JSON API（单对象） | 1 | 1 | 0 | 0.4s | views / likes / coins / favorites / desc |
| `bilibili_related` | 公开 JSON API | 1 | 2 | 0 | 0.5s | bvid / title / author / play |
| `bilibili_comments` | 公开 JSON API（关键词=视频号） | 1 | 2 | 0 | 0.5s | rpid / user / comment / likes / replies |
| `bilibili_comment_replies` | 公开 JSON API（楼中楼） | 1 | 2 | 0 | 0.5s | rpid / root / user / reply / likes |

\* 耗时含 Python 启动；B 站单请求不触发 `delay`，所以看起来很快。

样例（每个文件第一行）：

```json
{"text": "“The world as we have created it is a process of our thinking...”", "author": "Albert Einstein", "tags": ["change", "deep-thoughts", "thinking", "world"], "link": "https://quotes.toscrape.com/author/Albert-Einstein", "born": "March 14, 1879", "born_location": "in Ulm, Germany"}
{"title": "A Light in the Attic", "price": "£51.77", "rating": "Three", "availability": "In stock", "link": "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html"}
{"repo": "morluto/rea", "description": "Reverse engineer anything with agents, from app behavior down to native binaries.", "stars": "451939", "language": "TypeScript", "url": "https://github.com/morluto/rea"}
{"bvid": "BV1GJ411x7h7", "title": "【官方 MV】Never Gonna Give You Up - Rick Astley", "author": "索尼音乐中国", "views": "108414257", "likes": "2977075", "coins": "1293458", "favorites": "1566460", "desc": "-"}
{"rpid": "3760801399", "user": "老咸鱼A", "comment": "坏消息：被骗了 好消息：真好听", "likes": "775606", "replies": "2279", "time": "1606652805"}
{"rpid": "318676351745", "root": "318675704769", "user": "往生堂堂主的桃级客户", "reply": "人间归离复归离，借一浮生逃浮生", "likes": "2592", "time": "1793368819"}
```

## 额外能力验证

| 场景 | 配置 | 结果 |
|---|---|---|
| JS 渲染站点 | `quotes.toscrape.com/js` + `render: true`、`render_wait: 1200` | 3 条，0 失败（走系统 Edge 的 CDP，不用 Playwright） |
| 任意静态 HTML | Hacker News 首页，`tr.athing` + `span.titleline > a` | 3 条，0 失败 |

## 能爬 / 不能爬

**能：**

- 服务端渲染的静态 HTML：列表、详情、`next` 翻页、`{page}` 页码翻页
- 公开 JSON 接口：点路径取字段，单对象/数组容器都支持
- 需要浏览器执行的页面：`render: true` 用系统 Edge / Chrome 渲染后再解析
- 需要关键词的搜索站：`{keyword}` + 界面关键词行 / `--keyword`
- 多参数接口：站点变量 `{oid}` + `--var` / 界面变量行
- 需要 Cookie / Referer / UA 的站点：`headers`、`user_agent(s)`、`storage_state`（登录态 JSON）；登录 / 验证码用 `login` 助手人手过一次后复用
- 反爬基础应对：重试、UA 池、代理池、B 站匿名 buvid、412/风控码识别与降频提示
- 结果落盘：CSV / JSONL / SQLite / MySQL，跨次去重，详情失败清单与 `retry`

**不能（或需要自己扩展）：**

- 登录 / 验证码：不自动破解；用 `login` 助手在真实浏览器里手动完成一次，保存 Cookie 后复用（见 README「登录 / 验证码怎么办」）；WBI 签名 / Cloudflare 校验仍不处理
- 无限滚动、点击“加载更多”：目前只按页 / `next` 翻，需要先找到对应的接口或自行扩展
- 强依赖 WebSocket / 加密参数的接口：不在范围内
- 高频大规模采集：默认限速 + robots，B 站预设为低频演示；请自行确认授权与频率

## 复现

```powershell
# 11 个预设批量小样本
python tools\crawl_matrix.py

# 单个站点
python -m crawler run bilibili_comments --keyword BV1GJ411x7h7 --limit 2 --delay 1.2
python -m crawler run bilibili_comment_replies --keyword 318675704769 --var oid=117528072358675 --limit 2
python -m crawler run books --limit 3 --max-pages 2
```
