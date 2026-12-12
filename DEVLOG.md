# 开发日志

记录每个工作会话的目标、决定与验证，供**上下文被压缩、换新会话、发版或交接**时快速接手。
平时的小改动不用翻；每轮结束时追加一条，旧条目原则上不改，纠错时在条目末尾注明。

与 `CHANGELOG.md` 的分工：

- `CHANGELOG.md`：给使用者看的结果，按版本写「新增 / 变更 / 修复 / 验证」。
- 本文件：给开发者看的过程，写「为什么这么做、放弃了什么、下一步从哪进」。

## 0. 怎么用

- **开始**：先读 §1 当前基线，再读最近 1–2 条会话记录；需要细节时再查对应版本的 CHANGELOG。
- **结束**：追加一条会话记录，至少写清目标、决定、验证、未决。
- **发版**：把会话记录归纳进 CHANGELOG，按 §2 规则给出建议版本号；**最终由项目负责人敲定**，更新三处版本文件。
- **不要**：凭记忆改配置格式或落盘格式；先确认 §2 和当前基线里的约束；不要自行升版本号。

## 1. 当前基线（2026-11-22）

- 版本：`1.38.5`（2026-11-22），补齐 Sitemap 站点省略 `start_urls` 时的界面、选择器检查、登录态与失败重跑流程。
- 入口：`launcher_gui.py`（统一入口：默认图形界面，`--cli` 命令行）；成品在 `WebCrawler/`。
- 内核：`crawler/config.py` → `fetcher.py` → `parser.py` → `spider.py` → `pipeline.py` / `storage.py` / `storage_mysql.py`；界面在 `crawler/ui/`，只调用内核 API。
- B 站：`crawler/bilibili.py` 负责匿名 buvid 获取与风控识别，`Fetcher` 在首次请求
  `api.bilibili.com` 前注入 Cookie，412 / 风控码时刷新并退避重试一次；
  搜索走 `/x/web-interface/search/type`（匿名可用），不使用需要 WBI 签名的接口。
- 浏览器：`crawler/cdp.py` 直接启动系统 Edge / Chrome，用 DevTools 协议完成
  `render: true` 的 JS 渲染与点选；浏览器按需启动，`WEBCRAWLER_BROWSER` 可指定路径。
  不再安装 Playwright，也没有 `picker_deps`。
- 页面动作：`crawler/actions.py` 解析一行式 DSL（`click` / `hover` / `type` /
  `press` / `scroll` / `wait`，尾部 `xN` 重复与 `wait 秒` 等待）；
  `CDPBrowser.navigate(actions=...)` 在渲染完成、取 HTML 之前执行。
  列表页用 `actions`，详情页用 `detail_actions`（走 `Fetcher.get_detail`）。
  找不到元素只记警告并跳过剩余重复，不中断整页；按键走 CDP `Input.dispatchKeyEvent`。
- 登录接管：`crawler/account_login.takeover_login` 打开可见浏览器，靠
  成功标记 / 离开登录页 / 手动「已完成」/ 取消 Event 结束，再把 Cookie 与
  localStorage 写进该账号的 storage_state；界面 `crawler/ui/login_takeover.py`，
  CLI 用 `accounts login --takeover`。不识别、不绕过验证码。
- 可观测：`crawler/history.py` 写 `data/run-history.jsonl`（CLI / GUI / 计划任务 /
  API 都记）；`crawler/task_health.py` 把任务描述与最近运行拼成健康表，
  界面 `crawler/ui/health_dialog.py` 与 CLI `tasks` / API `/tasks` 共用。
  界面运行历史窗口是 `crawler/ui/history_dialog.py`，近 7 天汇总来自
  `history.summarize_history`。
- 告警：`crawler/alerts.py` 除运行结果告警外，新增 `send_text_alert`（纯文本，
  飞书 / 企业微信 / 自定义端点）；任务健康告警条件在 `task_health.should_alert_tasks`，
  CLI `tasks --webhook --alert-on` 使用。
- 本地 API：`crawler/api.py` 只用标准库 `ThreadingHTTPServer`，Bearer 令牌在
  `data/api-token.txt`；抓取以子进程执行，任务记录在 `data/api-jobs.json`；
  内嵌启动用 `start_embedded_api` / `stop_embedded_api`（设置面板控制）。
- 变更历史：`crawler/snapshot.py` 每轮追加 `.changes.history.jsonl`（保留 100 轮），
  界面变更窗口左侧时间线读取。
- 配置迁移：`crawler/config_io.py` 导出 / 导入 `defaults + sites`，
  `--keep-existing` / `--replace` 两种策略，写回前用临时目录跑 `load_config` 验证。
- 接口识别：`crawler/har.py` 负责「JSON 响应 → 站点配置」的结构推断
  （条目数组 / 点路径字段 / 分页参数 / 请求头过滤 / `$` 根容器），
  HAR 与 probe 共用；`crawler/cdp.py` 的 `navigate(capture=True)` 记录
  XHR / fetch 响应并通过 `Network.getResponseBody` 取正文。
  CLI 是 `har` / `probe`，界面入口在站点编辑器「识别接口（XHR）」。
- 抓取增强：`crawler/parser.py` 的 `xpath:` 前缀（字段 / 容器 / next，
  lxml 解析，与 CSS 可混用）；`crawler/cdp.py` 的 `include_frames` /
  `include_shadow` 把 iframe 与 Shadow DOM 内容拼进主文档；
  `crawler/download.py` 负责附件下载与命名；`Fetcher` 支持
  `header_preset`、`strict_delay` 与 `get_bytes`；`Spider` 的
  `max_consecutive_errors` 触发熔断（`CrawlAborted`）。
- 模板市场：`crawler/templates.py` 定义模板格式（id / 名称 / 分类 / 标签 /
  requires / site）与加载 / 过滤 / 安装 / 导入导出；内置模板在
  `assets/templates/*.yaml`，用户模板在 `data/templates/`（同名覆盖）；
  界面 `crawler/ui/template_market.py`，入口在站点库头部「模板市场」。
- 附件下载：`crawler/download.py` 的 `Downloader(concurrency=1..4)` 用线程池
  并行下载，路径预订 + 唯一后缀避免同名覆盖；`Fetcher.download_to` 写 `.part`
  并按 `Range` 续传（206 追加 / 200 重写），摘要里 `download_resumed` 记录续传数。
- 任务巡检：`scheduler.TASK_KINDS` 多了 `health`（`tasks --create-task --webhook`，
  界面任务类型同名），巡检任务没有站点，跑的是 `tasks --check-system --webhook`；
  告警条件在 `HEALTH_ALERT_MODES`，不要和抓取任务的 `alert_on` 混用。
- CI：`.github/workflows/ci.yml`（ruff + 644 测试 + 模板校验）与
  `release.yml`（`v*` tag 打 exe 发 Release）；工作流结构有测试兜底
  （`tests/test_patrol_download.py`）。
- 一句话建任务：`crawler/task_intent.py` 用本地规则解析频率 / 时间 / 站点 / 关键词 / 告警，
  `crawler/ui/task_confirm.py` 负责预填确认；创建仍走 `crawler/scheduler.py`，不调用大模型。
- 一键抓：`crawler/ui/quick_crawl.py` 负责 URL 输入、自动识别与候选选择；识别逻辑复用
  `crawler/autodetect.py`，临时站点只进内存，勾选「保存为站点」才写 `sites.yaml`。
- 详情并发：`Spider(concurrency=1..4)` 按批提交详情请求、按列表顺序合并；`Fetcher` 同实例多线程安全
  （线程独立 Session、缓存/代理/robots 加锁、robots Crawl-delay 全局时间槽），`render: true` 强制串行。
  界面在详细模式参数行与定时任务面板，CLI 用 `--concurrency`。
- 定时与告警：`crawler/scheduler.py` 用 PowerShell `ScheduledTasks` 注册 / 注销任务，
  打包版执行 `WebCrawler.exe --cli run ...`，源码执行 `python -m crawler run ...`，并写入工作目录；
  `crawler/alerts.py` 负责告警判定与消息格式，CLI 与计划任务共用。界面面板在 `crawler/ui/schedule_dialog.py`。
- 数据源：`source: html`（CSS 选择器）与 `source: json`（点路径）；两者都支持
  `start_urls` 里的 `{keyword}` / `{page}` 占位符，JSON 源暂不支持详情页。
  JSON 接口返回 `code` 且不是 `0/200`、又没取到条目时按失败处理（日志 / 诊断条带 code 与 message）。
- 关键词搜索：`start_urls` 写 `{keyword}` 即视为搜索类站点，界面显示关键词输入行、
  CLI 用 `--keyword`；字段规则的 `template` 可派生标准网址。内置 `bilibili_search` 预设
  （关键词 → BV 号 → `https://www.bilibili.com/video/{bvid}`）。
- 智能搜索：站点配置可写 `aliases`；简单模式「智能搜索」用 `crawler/smart_search.py`
  本地规则识别站点、剥掉口语并填关键词，回车直接开始。规则没把握且用户在设置里
  启用了 DeepSeek 时，才调用 `crawler/llm.py` 兜底；只发一句话与站点名称/别名，
  Key 用 DPAPI 加密存本机，默认关闭。
- 省流量：`Fetcher` 默认开启条件缓存（`<输出前缀>.cache.sqlite`），发
  `If-None-Match` / `If-Modified-Since`，304 时复用本地正文；`--no-cache` 可关闭。
  上游不返回验证器时自动退化为普通抓取。
- 落盘：CSV（UTF-8 BOM）、JSONL、SQLite、MySQL；CSV / JSONL 每次运行重写，跨次去重只在 SQLite / MySQL。
- MySQL：本机服务 `MySQL80`（8.0.46），库 `webcrawler`，表 `crawler_items`；连接信息存本机 `settings.json`，不随包发布。
- 网络：可选代理池（设置面板一行一个，按请求轮换）与 UA 池随机切换；默认关闭，不改变 robots / 限速。
  CLI `run` / `check` 也支持可重复的 `--proxy-pool` / `--ua-pool`。
- 界面：左侧索引栏「原理」打开内置代码导读（7 章：HTML → 数据、请求链路、配置、解析、
  调度、落盘、常见改动）；内容在 `crawler/ui/guide_content.py`，不联网、不改抓取逻辑。
- 已验证：292 个离线测试通过、ruff 全绿；`WebCrawler.exe --smoke` 退出码 0、
  `WebCrawler.exe --cli --version` 输出 `1.15.3`；MySQL 实写与跨次去重通过（含打包版命令行）。
- 实测：B 站匿名评论 3 条热评 + 1 条置顶；无 `buvid3/buvid4` 返回 `-352`；`sort=0` 返回 0 条；
  B 站关键词搜索 `猫` 抓 2 页得 39 条（40 条中 1 条重复），无需 Jina / Playwright。
- 体积：图形 + 命令行合并后 `WebCrawler\` 约 22.30 MB（单 exe 21.06 MB），
  无 `picker_deps`；点选 / 渲染改用系统 Edge / Chrome 的 CDP，不再打包 Node。
- 环境：Windows 11 + Python 3.12；本机未安装 git，版本标签暂不落地。

## 2. 版本号规则（SemVer 2.0.0）

参考 [Semantic Versioning](https://semver.org/lang/zh-CN/) 与 Keep a Changelog 的常见做法：

| 位 | 何时加 | 例子 |
| --- | --- | --- |
| MAJOR | 不兼容变更：`sites.yaml` 结构改动、旧配置必须手工迁移、落盘格式不兼容 | `2.0.0` |
| MINOR | 向后兼容的新能力：新数据源、新命令、新字段规则、新站点示例 | `1.8.0` |
| PATCH | 向后兼容的修复：解析 / 翻页 / 落盘 bug、性能、文档、构建脚本 | `1.7.1` |

补充约定：

- 送审 / 预发布用后缀：`1.8.0-rc.1`；同一版本不同构建用 `1.7.1+build.20261102`。
- 版本号唯一来源是 [crawler/__init__.py](file:///d:/ForUse/use/code/web-crawler/crawler/__init__.py) 的 `__version__`；改版时必须同步：
  `version_gui.txt`、`installer.iss`、`CHANGELOG.md`。
- **版本号由项目负责人最终敲定**；开发过程中只给出建议，不自行升版。
- 不跳号、不重用已发布过的版本号；`1.8.0` 已发布，后续修复从 `1.8.1` 起。
- 安装 git 后按 `v1.8.0` 打标签，标签与 CHANGELOG 的版本标题一一对应。
- 新增功能前先判断是否破坏旧配置；会破坏就进 MAJOR，不要藏在 MINOR 里。

## 3. 会话记录

### 2026-11-02 · 交付打包与工程收口

- **目标**：把程序、源码、日志与问题清单整理成一个包，交给老师审阅和后续修改。
- **做了什么**：
  - 版本对齐 `1.7.0`：`crawler/__init__.py`、两个版本资源文件、`installer.iss`。
  - `CHANGELOG.md` 改为交付版，补第 18 轮（B 站实测）与第 19 轮（暂停更新、整理交付）。
  - 生成 `docs/配置化网页爬虫-技术说明.docx`（一页技术说明）与 `docs/待解决问题清单.docx`（现状、10 个问题、5 个待拍板项）。
  - 重新构建 `WebCrawler/`，组装 `01-程序 / 02-源代码 / 03-文档`，写 `先看这里.md`，打成单个 zip。
- **关键决定**：
  - 程序保留 `picker_deps`（106 MB），换取老师可直接试点选与 JS 渲染；zip 因此约 74.8 MB。
  - 包内不放 `design/`（11.5 MB 设计原图）与个人 `data/`、`settings.json`；素材脚本单独跑会缺输入，但不影响运行与构建。
  - 问题清单按「问题 / 影响 / 建议方向」列 10 项，不写成待办清单，方便老师判断方向。
- **排掉的坑**：交付目录由本机工具创建时带了 Low 完整性级别，单文件 exe 无法向 Medium 的 TEMP 解压，报
  `Could not create temporary directory`；用 `icacls /setintegritylevel Medium /T` 修正后，副本与解压后的 exe 均正常启动。
- **验证**：158 个离线测试通过；zip 408 文件、CRC 通过；解压后 CLI 与 GUI `--smoke` 退出码 0；
  `02-源代码` 与工作区源码逐文件比对，缺失 0。
- **未决 / 下次入口**：
  - 等老师反馈方向：通用框架（多数据源、多站点）还是单站点深度（B 站全量）。
  - 已知问题见 `docs/待解决问题清单.docx`；优先候选：弹幕 XML 源、JSON 分页 / 游标、CSV 增量追加。
  - 恢复开发时先读本文件 §1；版本号从 `1.8.0` 起，只有确实新增功能才升 `1.9.0`。

### 2026-11-02 · MySQL 输出接入（1.7.1，版本号由用户敲定）

- **目标**：抓取结果直接写进本机 MySQL，作为文件落盘之外的长期存储。
- **做了什么**：
  - 新增 `crawler/storage_mysql.py`：固定表 `id / site / unique_key / data(JSON) / fetched_at`，
    `(site, unique_key)` 唯一索引跨次去重；自动建库建表，错误翻成可读中文。
  - `pipeline.py` 新增 `mysql` 格式与 `mysql` 连接参数；CLI 新增 `--mysql-*` 参数与
    `CRAWLER_MYSQL_*` 环境变量；GUI 格式下拉与设置面板新增「MySQL 输出」+「测试连接」。
  - `requirements.txt` 加 `PyMySQL>=1.1,<2`；版本号按用户决定记为 `1.7.1`。
  - 收尾修复：关闭输出时读累计条数失败不再覆盖原始错误；`CRAWLER_MYSQL_PORT`
    非数字回退默认端口；首次运行没有 `settings.json` 时用内置默认连接参数；
    补 3 个 CLI 测试。
- **关键决定 / 放弃的方案**：
  - 版本号由用户敲定：MySQL 属于新能力，SemVer 建议 `1.8.0`，但用户决定按 `1.7.1` 发布；
    今后开发中不自行升版，只给建议。
  - 不按站点建表：固定窄表 + JSON 列，新增站点不改表结构，代价是不能直接按字段建索引。
  - `unique_key` 保持可读；超过 512 字符时改存 `sha256:` 摘要，避免唯一索引超长。
  - 没有 `unique_by` 时 `unique_key` 为 NULL，MySQL 唯一索引允许多行，和 SQLite 语义一致。
  - 密码存本机 `settings.json`，不写进源码与交付包；共享环境建议单独建受限账号，不用 root。
- **验证**：
  - 本机 MySQL 8.0.46：`quotes` 写入 3 条，`SELECT data->>'$.author'` 可取字段；
    再次运行跳过 3 条重复，表内按预期增长。
  - 错误密码返回「用户名或密码不正确（错误码 1045）」；170 个离线测试通过；
    `launcher_gui.py --smoke` 退出码 0；设置窗口可构建。
  - 最终重建（21:05）：`crawler-cli.exe 1.7.1` 实跑 `run quotes -f mysql --limit 1` 成功，
    写入 1 条、跳过 7 条重复、库内累计 8 条，确认 PyMySQL 已打进 exe；
    `WebCrawler.exe --smoke` 退出码 0，Windows 版本资源显示 `1.7.1`。
- **未决 / 下次入口**：
  - 「测试连接」按钮只验证了构建与后台线程路径，未在界面上实拍点击；下次开界面时补一张。
  - 批量写入仍是一条一提交，大流量站点可能偏慢；需要时改成 `executemany` 分批提交。
  - 交付 zip 仍是 1.7.0，未包含 MySQL 代码；用户要求暂不重打。

### 2026-11-02 · 备用网络选项（代理池 / UA 轮换，版本待定）

- **目标**：把代理池轮换、随机 UA / 常用请求头作为**可选备用方法**接入，
  默认关闭，仍受 robots.txt 与限速约束。
- **做了什么**：
  - `Settings` 新增 `proxies`（最多 10 个），设置面板「网络覆盖」改为代理池多行输入；
    首行同时写回旧的 `proxy` 字段，旧 `settings.json` 无需迁移。
  - `Fetcher` 新增 `proxies` 参数：requests 模式按请求轮换代理；UA 池配多个时
    每次请求随机 UA + `Accept-Language`；显式单个 `user_agent` 时保持固定。
  - 选择器检查与正式抓取共用同一套覆盖；日志显示池大小。
- **关键决定 / 放弃的方案**：
  - 不做高频重试压接口、TLS 指纹伪造；这些与 robots、限速和站点条款冲突。
  - `render: true` 的浏览器上下文只创建一次，代理池固定用第一个，不每页重启浏览器。
  - 版本号不动，仍为 `1.7.1`；最终版本由用户敲定。
- **验证**：176 个离线测试通过（新增 4 个 Fetcher、2 个 Settings 用例）；
  `launcher_gui.py --smoke` 退出码 0；设置面板可构建；代理轮换顺序与 UA 切换有单元测试。
- **未决 / 下次入口**：
  - 命令行暂未暴露代理池参数，目前只在 GUI 设置里配置；需要时再加 `--proxy-pool`。
  - 代理失败不会自动换下一个（下一次请求才轮换）；如需失败重试可再加。
  - 成品已重建（21:26，版本仍 `1.7.1`）；`WebCrawler.exe --smoke` 退出码 0。

### 2026-11-02 · B 站反爬复查与 JSON 业务码收尾

- **目标**：复查 B 站配置里的反爬 / 频率控制，并把“风控返回 0 条却算成功”的静默失败补掉。
- **复查结论**：
  - 生效参数：`delay 1.0` + `jitter 0.3`、`timeout 20`、`retries 2`、`max_pages 1`；
    站点显式 `respect_robots: false`，Cookie 里用 `buvid3/buvid4` 过匿名风控。
  - 频率控制按 host 生效；429/5xx 重试在 urllib3 adapter 内部，不经过 `_throttle`，
    但尊重 `Retry-After`。
  - UA 池 / 代理池默认关闭；B 站实测可用（UA 池真实请求 1 次，代理池用两个本地
    CONNECT 代理各命中 1 次，均返回 code 0、3 条评论）。
- **做了什么**：
  - `parser.json_status` 读取接口 `code` / `message`；`spider` 在 JSON 源 0 条且
    code 不是 `0/200` 时计入 `errors`、上报失败诊断并停止本页。
  - `selector_check` 同步识别业务错误，`check` 显示「失败」并给出 code/message；
    有错误时不再用通用提示覆盖已生成的提示。
  - `Fetcher` 在 robots 关闭时统一打 warning，移除 CLI `check` 里的重复提示。
  - 新增 fixtures `reply_error.json` / `reply_empty.json` 与 4 个测试。
- **关键决定 / 放弃的方案**：
  - 只在“0 条命中”时读 `code`，正常有数据时不做额外约束，避免把 `code: 200` 的
    接口误判为错误。
  - 成功码按 `0` / `200` 两种常见约定处理，不新增配置项。
  - 不改重试结构：手动重试才能让每次重试也走 `_throttle`，但会牵动核心请求路径，
    收益低于风险，先记录。
- **验证**：180 个离线测试通过；B 站 `check` / `run` 仍正常（code 0、3 条评论）；
  成品已重建（22:32），`WebCrawler.exe --smoke` 退出码 0，`crawler-cli.exe --version` 输出 `1.7.1`。
- **未决 / 下次入口**：
  - 重试仍绕过 `_throttle`（仅靠 `Retry-After` 兜底）。——已于同日下一节修复。
  - Cookie 仍明文在 `config/sites.yaml`，会随交付包发布；失效时靠新的业务码提示排查。
  - CLI 仍未暴露代理池 / UA 池参数，只在设置面板配置。——已于同日下一节补上。

### 2026-11-02 · 重试限速化与 CLI 网络池

- **目标**：补掉“重试绕过 `_throttle`”的缺口，并让命令行也能用代理池 / UA 池。
- **做了什么**：
  - `Fetcher` 移除 urllib3 `Retry`；`_get_static` 内手动重试，每次重试前重新
    `_throttle`、重新 `_next_proxy`。`Retry-After` 优先，最长 60 秒；否则
    `0.8 × 2^(n-1)` 退避。连接 / 读取错误也走同一套重试。
  - CLI `run` / `check` 新增可重复的 `--ua-pool` / `--proxy-pool`；
    单个 `--user-agent` 仍然优先。
  - 新增 5 个测试：重试恢复且每次尝试都过 `_throttle`、`Retry-After` 实测 ≥1 秒、
    重试耗尽抛 `FetchError`、CLI 参数解析与默认值。
- **关键决定 / 放弃的方案**：
  - 不在 adapter 里保留重试，避免两套重试逻辑并存。
  - SSL 证书错误不重试：通常是系统证书或企业代理问题，重试没有意义。
  - `Retry-After` 上限 60 秒，避免服务端给出超长等待把一次抓取卡死。
- **验证**：185 个离线测试通过；B 站 `check --ua-pool` 实跑 code 0、3 条评论；
  成品已重建（23:13），`WebCrawler.exe --smoke` 退出码 0，`crawler-cli.exe run --help`
  已列出 `--ua-pool` / `--proxy-pool`。
- **未决 / 下次入口**：
  - Cookie 仍明文在 `config/sites.yaml`。
  - JSON 业务成功码只认 `0/200`，遇到用其它成功码的接口需要再调。
  - 命令行池参数只覆盖 `run` / `check`，界面仍走设置面板。

### 2026-11-04 · 内置「原理 · 代码导读」（7 章）

- **目标**：不熟代码时，能在软件里直接看到最基础的代码在做什么，而不是翻外部文档。
- **做了什么**：
  - 左栏新增 `guide` 导航项（书本图标），打开独立 Toplevel：左章节索引、右滚动正文。
  - `guide_content.py` 放章节数据，共 7 章、约 17 段代码：
    ① HTML → 数据；② `Fetcher.get` / `_get_static` / `_throttle`；
    ③ `load_config` / `FieldRule` / YAML 简写；④ `extract_items` / `_value` / `find_next_url`；
    ⑤ `run` / `_crawl` / `_fetch_detail`；⑥ `add` / `_key` / CSV 打开；⑦ 常见改动的 YAML 片段。
  - 代码块用只读 `tk.Text`，注释置灰、可选中复制；每段标题右侧「复制」按钮；
    超宽时自动出现横向滚动条，窄窗口下不会被裁切。
  - 章节底部「用内置示例跑一遍」复用 `_quick_demo`；源码环境可「打开源码」定位文件；
    新增「上一章 / 下一章」按钮与 `Ctrl+↑` / `Ctrl+↓` 快捷键。
  - 左侧索引改为短标题（`Chapter.nav_title`），200px 栏宽下不再折行拥挤。
  - Ctrl+K 命令面板与 `?` 快捷键窗口加入口；新增 `tests/test_guide.py`。
- **关键决定 / 放弃的方案**：
  - 不把导读做成第五个主视图，避免改动现有四视图的 grid 与最小尺寸逻辑；
    独立窗口更宽，也方便边看边跑。
  - 讲解代码用「节选 + 中文注释」，不是逐字复制整文件；用 symbol + anchor
    做源码同步测试，改函数名或关键行会直接失败，避免文档悄悄过期。
  - 打包版没有 `.py` 源码，「打开源码」改为提示去交付包 / 源码目录查看。
  - 章节内容全部写成不依赖 Tkinter 的 dataclass，测试可以只校验数据、不开窗口。
- **验证**：187 个离线测试通过（含导读结构与源码同步 2 个用例）；
  窗口在 940×680 与 780×560 下实拍检查（7 章导航、换行、横向滚动条、复制与
  上一章 / 下一章均正常）。
- **未决 / 下次入口**：导读内容仍是「教学向节选」，不覆盖 MySQL / 浏览器渲染细节；
  若后续新增输出格式或站点字段，记得同步补一条 `test_guide` 的锚点断言。

### 2026-11-04 · 导读易用性收尾 + 全量检查，归档到 1.7.1

- **目标**：7 章内容完成后做最后一轮易用性优化，跑一遍全量检查，把积累的改动归档进 `1.7.1`。
- **做了什么**：
  - 导读状态栏常驻「第 n / 7 章 · 章节标题」；复制成功 / 失败等临时提示 2.5 秒后自动退回。
  - 点「复制」后按钮短暂变成「已复制」（1.5 秒），并捕获剪贴板被其它程序占用时的 `TclError`。
  - `test_guide` 新增索引短标题长度断言（≤ 10 字），防止以后加章又出现两行挤压。
  - `CHANGELOG` 把原「未发布」合并进 `[1.7.1] - 2026-11-04`，同时保留 MySQL、网络池、重试、导读条目。
  - `DEVLOG` 基线与 `README` 功能描述同步为 7 章与新增交互。
- **关键决定 / 放弃的方案**：
  - 不再加搜索框 / 章节收藏：7 章规模用左侧索引 + `Ctrl+↑` / `Ctrl+↓` 已够，避免把导读做成文档系统。
  - 版本号保持 `1.7.1`，不升 `1.7.2`：这轮是归档已完成改动，不是新增能力。
- **验证**：187 个离线测试通过；`compileall` 退出码 0；`launcher_gui.py --smoke` 退出码 0；
  导读运行时检查（状态栏、复制反馈、第 7 章 / 上一章切换、780×560 横向滚动条）全部正常；
  成品重建后 `WebCrawler.exe --smoke` 退出码 0、`crawler-cli.exe --version` 输出 `1.7.1`。
- **未决 / 下次入口**：导读仍不覆盖 MySQL / 浏览器渲染细节；
  日常迭代以 `WebCrawler\` 成品为准，不再维护交付压缩包。

### 2026-11-04 · 通用关键词搜索（热门网站方向）

- **目标**：不再为单个网站写死脚本，让「选一个站点 + 输入关键词」就能抓搜索结果的
  通用能力落地；B 站搜索作为第一个预设验证。
- **做了什么**：
  - `spider.py`：`start_urls` 支持 `{keyword}`（`quote_plus` 编码）与 `{page}`
    （按 `max_pages` 从 1 递增）；HTML / JSON 两条分支都按模板续页。
  - `config.py`：新增 `SiteConfig.needs_keyword / paged_by_template`；JSON 源翻页
    校验放宽为「有 `{page}` 即可」；`FieldRule` 新增 `template`，允许只写模板不写选择器。
  - `parser.py`：新增 `_apply_templates` 派生字段；JSON 字符串做 `html.unescape`。
  - `sites.yaml`：新增 `bilibili_search` 预设（B 站搜索接口 → `bvid/title/author/play/url`）。
  - `cli.py`：`run --keyword`，缺关键词退出码 2；`list` 标注「· 关键词」。
  - `ui/app.py`：关键词输入行按站点显隐，开始前校验，预览 URL 与蜘蛛同样编码；
    批量队列跳过缺关键词的站点；`guide_content.py` 第 5 章同步 `run` 的源码节选。
- **关键决定 / 放弃的方案**：
  - 不引入 Jina / Playwright / Selenium：B 站搜索接口匿名可直接请求，现有 `requests`
    链路足够；浏览器渲染只在页面真的动态加载时才需要。
  - 不做「站点市场 / 在线订阅」：先把通用占位符 + `template` 做好，热门站点继续以
    YAML 预设形式逐个验证后加入。
  - 关键词编码放在内核（`Spider._fill_keyword`），界面预览复用同一规则，
    避免「界面显示中文、实际请求编码」的错位。
- **验证**：189 个离线测试通过（新增关键词翻页 + 派生网址、缺关键词两个用例）；
  `compileall` 0；UI 临时脚本确认关键词行显隐 / 空值拦截 / 预览编码；
  `run bilibili_search --keyword 猫 --max-pages 2` 实测 2 页 39 条、耗时 1.6s。
- **未决 / 下次入口**：
  - 用户已确定随 `1.8.0` 发布。
  - 更多「热门网站」需要逐个确认接口/选择器后再加进 `sites.yaml`；
    `quote_plus` 只适合查询参数，路径型关键词若出现要另加编码策略。

### 2026-11-04 · 简单 / 详细双模式（1.8.0）

- **目标**：把日常操作压到「选站点 → 输关键词 → 开始」，同时保留原有全部参数与诊断
  能力，不拆成两套界面。
- **做了什么**：
  - `ui/settings.py`：新增 `simple_mode`（默认 `True`，随 `settings.json` 持久化）。
  - `ui/app.py`：任务卡右上角常驻「详细模式 / 简单模式」切换；简单模式收起参数框、
    阶段轨、站点 chip、检查 / 新建 / 编辑站点与批量 / 示例入口，只留站点、关键词、开始。
  - 简单模式开始时不读隐藏参数：页数取站点配置、间隔取站点配置、条数不限、格式固定
    CSV+JSONL；预算行与阶段说明同步按这套默认值显示。
  - 运行中禁用模式按钮；运行结束按当前模式恢复控件，避免简单模式被重新撑开。
  - 历史参数载入、站点切换在简单模式下跳过参数校验，避免隐藏输入框冒出红字。
- **关键决定 / 放弃的方案**：
  - 默认简单模式：新用户第一眼就只剩三个动作；老用户点右上角一次即可回到详细模式。
  - 不隐藏左侧视图索引与右侧「本次运行」：站点库 / 导读 / 历史仍需要入口，指标面板
    本身不增加操作步骤。
  - 不做「一键自动猜测站点」：避免在用户没确认前发起网络请求。
- **验证**：191 个离线测试通过（新增 `simple_mode` 往返、`max_items` 提前停止用例）；
  UI 截图确认默认隐藏、切换恢复、关键词行、预算与页数一致。
- **自主测试发现的修复**：
  - `--limit` 会多抓一条详情页 → `Spider.max_items` 在 `_handle_item` 之前停止；
  - 简单模式预览 / 空闲 / 失败文案仍提隐藏入口 → 统一按模式生成；
  - 详细模式页数被旧默认值 1 覆盖 → `settings.max_pages` 改为 0 表示跟随站点；
  - CLI `list` 中文表格错位 → 按显示宽度补齐。
- **未决 / 下次入口**：
  - 简单模式固定 `both`，如需 MySQL 仍要切详细模式；后续可考虑在简单模式增加一个
    「保存到 MySQL」开关。
  - 更成熟产品普遍具备的「本地定时 + 失败告警 + 预设库 + XLSX/Webhook」尚未实现，
    见本轮对标结论。
  - 更多热门站点继续按 `sites.yaml` 预设扩展。

### 2026-11-05 · 更快 / 省流量 / 一句话搜索（1.8.1）

- **目标**：在不牺牲礼貌抓取的前提下，让重复抓取更省流量、更快；把「选站点 → 输关键词」
  进一步压成一句话输入。
- **做了什么**：
  - 新增 `crawler/http_cache.py`：SQLite 按 URL 存 `ETag` / `Last-Modified` / 编码 / 正文，
    路径为 `<输出前缀>.cache.sqlite`；读坏或打不开自动降级。
  - `Fetcher` 接入条件请求：有验证器就带 `If-None-Match` / `If-Modified-Since`，
    304 时复用本地正文并累计 `cache_hits`；只缓存 200 且带验证器的响应。
  - CLI `run` 默认开启缓存并新增 `--no-cache`；摘要显示缓存命中页数。
  - 站点配置新增 `aliases`，内置站点补齐常用叫法。
  - 新增 `crawler/smart_search.py`：NFKC 归一化、别名最长匹配、口语前后缀剥离。
  - 简单模式新增「智能搜索」行，回车自动选站点 / 填关键词 / 开始。
- **关键决定 / 放弃的方案**：
  - 不做完整页面缓存或短 TTL 缓存：内容是否变化交给服务器裁决，避免抓到旧数据。
  - 不做模型语义解析：本地规则零延迟、离线可用，也不会把用户输入发到外部。
  - 没认出站点时不擅自换站点：沿用当前站点填关键词，避免意外跑到别的网站。
- **验证**：204 个离线测试通过（缓存 4 个、智能搜索 7 个）；`compileall` 0；
  CLI 连续两次 `run quotes` 正常，缓存文件按预期生成（上游无 ETag 时退化为普通抓取）；
  GUI 截图确认智能搜索行只出现在简单模式。
- **未决 / 下次入口**：
  - 上游不提供 `ETag` / `Last-Modified` 时缓存不会命中；可评估按站点配置
    `cache_ttl`，但需先确认「新鲜度 vs 省流量」的取舍。
  - 智能搜索目前只覆盖站点识别与关键词清洗；同义词扩展、拼写纠错留给后续。

### 2026-11-06 · 图形 / 命令行合并为单 exe（1.8.2）

- **目标**：在保留浏览器点选功能的前提下减少成品文件数量与体积；命令行继续可用。
- **做了什么**：
  - `launcher_gui.py` 变为统一入口：检测到 `--cli` 时去掉该参数并把剩余参数交给
    `crawler.cli.main`；未指定 `-c/--config` 时自动使用 exe 旁的 `config/sites.yaml`。
  - 打包从“图形 windowed + 命令行 console 两个 exe”改为“单个 console exe +
    `--hide-console hide-early`”：双击时 bootloader 只隐藏自己新开的控制台，
    从命令行调用时保留父控制台，stdout 与退出码正常。
  - 删除 `launcher_cli.py`、`version_cli.txt`；安装包与 README 同步改为 `WebCrawler.exe --cli`。
  - `list` 的用法提示按是否打包显示 `WebCrawler.exe --cli` 或 `python -m crawler`。
- **关键决定 / 放弃的方案**：
  - 不用 windowed exe + `AttachConsole`：GUI 子系统 exe 从 PowerShell 调用时父 shell 不等待，
    退出码也不可靠，脚本化使用会出问题。
  - 不用 `--hide-console hide-early` 之外的自定义隐藏逻辑：PyInstaller 会判断控制台是否
    由自己创建，避免误隐藏用户的命令行窗口。
  - 点选组件（106 MB）保持原样，不压缩、不拆分，功能优先。
- **验证**：208 个测试通过（新增 4 个启动分流用例）；打包版 `--cli --version` 为 `1.8.2`，
  `--cli list` 正常，缺关键词退出码 2，`--cli run quotes --limit 3` 落盘成功；
  模拟双击启动后主窗口出现且无可视控制台窗口；成品合计 127.8 MB，比合并前少 16.9 MB。
- **未决 / 下次入口**：DeepSeek 兜底解析仍待接入；点选组件压缩 + 按需解压可作为后续
  减小分发体积的方案，但需先确认是否需要保持“双击即用点选”。

### 2026-11-06 · DeepSeek 兜底解析（1.9.0）

- **目标**：让一句话搜索覆盖规则认不出的长尾表达，同时不让云端调用变成默认依赖。
- **做了什么**：
  - 新增 `crawler/llm.py`：OpenAI 兼容 `/chat/completions`，10 秒超时、`temperature=0`、
    `max_tokens=200`、只接受 JSON；站点必须存在，关键词超长截断，异常统一抛 LlmError。
  - 简单模式改为「规则优先」：本地规则能确定站点 / 关键词时不联网；只有站点缺失或
    关键词缺失才调用 DeepSeek；失败自动退回规则，不阻断抓取。
  - 首次调用弹一次确认，讲清发送内容；发送前对手机号、邮箱、身份证号脱敏，输入截断 500 字。
  - 设置面板新增启用开关、API Key、接口地址、模型；默认关闭，Key 留空不调用；
    每次启动最多 200 次。
  - 新增 `crawler/secret_store.py`：Windows DPAPI 加密 Key 后写入 `settings.json`；
    换用户 / 换机器解不开时按空 Key 处理。
- **关键决定 / 放弃的方案**：
  - 不把 LLM 放在每一次搜索前：规则命中时不产生费用，也不会把普通输入发出去。
  - 不让 LLM 读网页：只发一句话 + 站点名称/别名，避免评论、用户名等个人信息出境。
  - 不做自动重试与长时间等待：失败就退回规则，界面不卡；异步线程 + 队列回主线程。
  - 不把 Key 放配置模板或代码里：只存在用户自己的 settings.json，且加密。
- **验证**：224 个测试通过（新增 10 个 LLM mock、4 个密钥存储、2 个设置）；
  DPAPI 往返与文件不含明文通过；GUI 用 mock 验证规则失败后调用一次 LLM 并正确落站点/关键词；
  设置面板截图确认字段完整。**真实 DeepSeek Key 尚未实测**，填入后即可验证。
- **未决 / 下次入口**：真实服务商返回的模型名 / 限流需实测；可考虑加「测试连接」按钮；
  按日预算与失败告警仍属于后续「无人值守」方向。

### 2026-11-06 · 详情页预检查（1.9.1）

- **目标**：重复运行同一站点时，不再为已经抓过的条目重新请求详情页。
- **做了什么**：
  - `SqliteStore.exists()` / `MysqlStore.exists()` / `Pipeline.contains()`：只读查唯一键；
    CSV / JSONL 用本次已见集合做同样判断。
  - `Spider` 新增 `should_skip`：列表行字段齐全且唯一键已存在时，直接跳过详情抓取，
    计为重复并累计 `skipped_details`；命令行摘要与日志会显示跳过条数。
  - CLI / GUI 创建 `Spider` 时传入 `pipeline.contains`，默认格式也能享受本次内去重。
  - 唯一键若包含详情字段，禁用预检查，避免详情补值改变去重结果。
- **关键决定 / 放弃的方案**：
  - 不做详情页并发：Fetcher 的 Session / 限速状态不是线程安全的；若共享限速，
    并发也主要被请求间隔限制，收益有限，却增加被封与调试风险。
  - 不把 CSV / JSONL 的 flush 改成批量：项目刻意选择逐条 flush，保证 Ctrl+C 不丢数据。
- **验证**：226 个测试通过；本地夹具第二次运行详情页 0 次、跳过 4 条；
  唯一键来自详情页的站点仍正常抓详情。
- **未决 / 下次入口**：默认简单模式仍是 CSV+JSONL，跨次预检查只在 SQLite / MySQL
  格式下生效；是否让简单模式默认再写一份 SQLite，留给后续决定。

### 2026-11-06 · 热门站点预设与 check 关键词（1.10.0）

- **目标**：让简单模式能直接选几个真实、公开、无需登录的热门接口，不用自己写 YAML。
- **做了什么**：
  - 新增 `bilibili_ranking`（B站热门榜）、`github_search`、`stackoverflow_search` 三个 JSON 预设，
    都配了 `aliases`，简单模式可直接说「B站热门」「GitHub python」。
  - `check` 新增 `--keyword`，并修复 `{keyword}` / `{page}` 占位符：检查时关键词替换、
    页码固定 1；以前关键词站点检查会把占位符原样发出去。
  - GUI「检查选择器」同样带当前关键词，关键词站点未填时先提示。
- **关键决定 / 放弃的方案**：
  - 只选公开、无需登录的 API；知乎/微博/小红书需要登录或强反爬，不硬塞。
  - 不新增站点配置能力，三个预设都用现有的 JSON 点路径 + `template`。
  - 去掉 `gh` / `so` 这类过短别名，避免在英文句子里误命中。
- **验证**：232 个测试通过；真实接口实测 B站排行 100 条、GitHub 2 页 21 条、
  Stack Overflow 2 页 21 条，字段填充率均 100%，check/run 均正常。
- **未决 / 下次入口**：GitHub 匿名搜索 10 次/分钟、Stack Overflow 约 300 次/天，
  页数调大前需确认额度；需要登录的站点仍由用户自己配 Cookie。

### 2026-11-06 · 自动去重开关（1.11.0）

- **目标**：让简单模式默认享受跨次去重，不必先切到 SQLite / MySQL 格式。
- **做了什么**：
  - `Settings` 新增 `auto_dedupe`，默认开启；设置面板新增复选框，旧设置文件缺字段按开启处理。
  - `crawler/pipeline.py` 新增 `with_auto_dedupe()`：有 `unique_by` 且没选 sqlite/mysql/all 时，
    给格式列表补一个 `sqlite`；无唯一键的站点不加。
  - 简单模式与详细模式都走同一套判定；预算行与阶段轨显示「CSV+JSONL+SQLite 去重」。
  - 关闭开关后回到原来的 CSV+JSONL，仅保留本次运行内去重。
- **关键决定 / 放弃的方案**：
  - 不默认把详细模式格式改成 `all`：`all` 会写三种格式，语义太重；只按需要补 SQLite。
  - 不对没有 `unique_by` 的站点写 SQLite：没有唯一键时库只会变大，不会去重。
  - 不新增 CLI 参数：命令行已经可以用 `-f all` / `-f sqlite` 明确选择；GUI 才需要“少一步”。
- **验证**：236 个测试通过；UI 接线检查开启时 `["both", "sqlite"]`、关闭时 `["both"]`；
  预算行正确显示；设置面板开关状态正确。
- **未决 / 下次入口**：简单模式现在会多一个 `.sqlite3` 文件；如果后续觉得目录太杂，
  可以把它收进 `data/.meta/` 隐藏目录。定时运行 + 失败告警仍是下一步的大块。

### 2026-11-07 · 定时运行与失败告警（1.12.0）

- **目标**：关闭程序后仍能按计划抓取；失败或没有新数据时不用一直盯着界面。
- **做了什么**：
  - `Settings` 新增 `scheduled_tasks`（最多 20 条），保存任务描述、频率、时间、星期、
    Webhook 与告警条件；旧设置文件缺字段时按空列表处理。
  - 新增 `crawler/scheduler.py`：把任务拼成 CLI 参数，用 PowerShell `ScheduledTasks`
    注册 / 注销计划任务；打包版执行 `WebCrawler.exe --cli run ...`，源码执行
    `python -m crawler run ...`，并显式写入工作目录，相对输出路径与界面一致。
  - 新增 `crawler/alerts.py`：`fail` / `error` / `empty` / `always` / `never` 五种条件，
    按 Webhook 主机名自动生成飞书 / 企业微信 / 自定义 JSON；只发统计，不发条目内容。
  - CLI `run` 新增 `--webhook`、`--alert-on`、`--auto-dedupe`，告警判定与界面共用。
  - 新增 `crawler/ui/schedule_dialog.py`，详细模式任务卡与命令面板均可打开；
    「保存并创建」注册系统任务，「仅保存」只写设置，删除时同步注销。
- **关键决定 / 放弃的方案**：
  - 不做常驻调度线程：交给 Windows 计划任务，程序关掉也能跑；默认要求当前用户已登录。
  - 中文任务名不直接交给 `schtasks`：任务名限制为 `WebCrawler_` + 白名单字符，
    PowerShell 脚本用 UTF-16LE `-EncodedCommand`，避免中文参数被命令行截断。
  - 告警只发统计与输出文件，不发抓取内容：Webhook 常在群聊里，避免把数据带出去。
  - 「全是重复」不算失败：自动去重默认开启后，否则每天都会误报。
  - 保存与创建分离：允许用户先攒任务、稍后统一注册；创建失败时面板显示 PowerShell 错误尾部。
  - 不新增依赖：告警用已有的 `requests`，计划任务用系统 PowerShell。
- **验证**：254 个测试通过；真实计划任务创建 / 触发 / 输出 / 删除全部通过（源码与打包版各一轮，
  输出 3184 字节）；本地 mock Webhook 收到 CLI payload；面板截图布局正常；
  打包版 `--cli --version` 为 `1.12.0`、`--smoke` 退出码 0。
- **未决 / 下次入口**：
  - 计划任务默认要求当前用户已登录；机器未登录时不执行，暂不做「不管用户是否登录」的凭据存储。
  - 告警失败只记 warning，没有重试队列；需要可靠送达时可在下一步加重试与本地待发队列。
  - 面板还没有读取系统任务的「上次运行时间 / 结果」，后续可用 `Get-ScheduledTaskInfo` 补上。

### 2026-11-07 · 详情页并发（1.13.0）

- **目标**：详情页是耗时大头，在不破坏列表顺序、robots 与限速的前提下把等待重叠起来。
- **做了什么**：
  - `Spider` 新增 `concurrency=1..4`：只对详情页生效，按批提交、按列表顺序收集；
    同一批重复地址共用 future，详情结果只统计一次；条数上限与停止指令在批边界检查。
  - `Fetcher` 从“线程不安全”改为同实例多线程可用：
    - 线程独立 `requests.Session`，复制站点 headers / Cookie / 代理；
    - 每个线程各自维护基础 `delay`，并发只重叠网络等待；
    - robots 的 `Crawl-delay` 用 `_crawl_next` 全局预约时间槽，多线程也不能突破；
    - `HttpCache` 加锁并允许连接跨线程；代理轮换、robots 缓存、304 计数加锁；
    - `render: true` 在 `Spider` 里强制回到 1，`Fetcher` 的渲染路径再加一把串行锁。
  - CLI `--concurrency`、详细模式「并发」输入、定时任务面板「详情并发」三处接线；
    `settings.json` 与 `scheduled_tasks` 都保存该值，旧文件缺字段按 1 处理。
  - 原理导读里 `_throttle` 的代码节选同步改为线程化版本。
- **关键决定 / 放弃的方案**：
  - 不给列表页开并发：翻页依赖上一页结果，且顺序请求最容易解释；收益主要在详情页。
  - `delay` 按线程计算，而不是全局限速：用户显式选择并发时才提高同域频率；
    默认 1 保持原来的串行行为。robots 的 Crawl-delay 始终全局限速，不随并发放宽。
  - 分批而不是整页提交：避免一次把整页详情塞进线程池，内存与请求突增都更可控。
  - 不以“输出乱序”换吞吐：按列表顺序收集，CSV / JSONL 行序与串行完全一致。
  - 不在工作线程更新 `Stats` / 回调 / 详情缓存：统计与写盘全部回主线程，避免 Tk 回调跨线程。
- **验证**：268 个测试通过；`quotes` 实测 8 个详情页串行 23.3s、并发 4 为 15.1s，
  写入 10 条与详情 8 条完全一致；打包版 5 条输出顺序与页面顺序一致；
  详细模式与定时任务面板截图检查通过。
- **未决 / 下次入口**：
  - 并发只重叠网络等待；如果站点响应很快、`delay` 又大，提升有限。要更快需要用户主动调小间隔。
  - 每批等待最慢的请求，单个超时会把该批拖到超时上限；后续可改成有序滑动窗口。
  - 目前上限固定 1–4；若后续要 8 路以上，需要重新评估同域礼貌策略与内存占用。

### 2026-11-08 · 网址一键抓（1.14.0）

- **目标**：把“第一次用一个新网站”从填站点表单降到粘贴一个地址；不建站点也能先抓一页看看。
- **做了什么**：
  - 新增 `crawler/ui/quick_crawl.py`：URL + 页数 + 保存开关 + JS 渲染开关；
    读取一次页面后复用 `AutoDetectDialog` 展示候选，选中即回调应用层。
  - 简单模式「智能搜索」右侧加「粘贴网址」，详细模式站点行与 `Ctrl+K` 命令面板也加入口。
  - 不保存时把识别结果做成内存里的临时 `SiteConfig`，直接走现有抓取流程；
    勾选保存才 `upsert_site` 写入 `sites.yaml`。key 由域名生成（`quick_<host>`），冲突自动加序号。
  - 识别结果自动挑 `link` 或 `title` 作为 `unique_by`，配合默认自动去重。
  - `AutoDetectDialog` 支持自定义标题 / 说明 / 主按钮文案，一键抓复用同一套候选卡片。
  - 修复自动识别漏掉“列表项直接挂在 `<body>` 下”的问题：父节点遍历不再跳过 `body`。
- **关键决定 / 放弃的方案**：
  - 复用现有 `autodetect`，不另写识别逻辑：候选质量、排序与站点向导保持一致。
  - 默认不写 `sites.yaml`：一键抓是探索行为，显式勾选才污染配置。
  - 默认只抓 1 页、顺序并发：先拿到结果；要翻页/并发可保存为站点后在详细模式调。
  - 默认遵守 robots，不在这个入口提供关闭开关；需要关闭时走站点表单。
  - 识别是同步的一次请求（带 watch 光标），与新建站点的自动识别行为一致；
    后续若嫌卡顿再改成后台线程。
- **验证**：274 个测试通过；本地演示页识别出 1 个候选（`div.quote`，5 条），
  临时站点抓取落盘 5 条（JSONL 309 字节）；勾选保存后 YAML 正确新增；
  简单模式入口、一键抓面板、候选窗口截图检查通过。
- **未决 / 下次入口**：
  - 识别时主窗口会短暂无响应（最多一个请求超时）；可改成后台线程 + 进度。
  - 一键抓暂不识别详情页字段；需要详情字段时保存为站点后用站点编辑器补。
  - 临时站点只活到本次会话；关闭前没勾选保存就消失，考虑在结果区提示“保存为站点”。

### 2026-11-08 · 一句话建任务（1.15.0）

- **目标**：把创建定时任务从「打开面板、填站点/关键词/页数/时间/告警」降成说一句话。
- **做了什么**：
  - 新增 `crawler/task_intent.py`：纯本地规则解析每天 / 每周几 / 工作日 / 周末、
    `9点` / `早上8点` / `晚上8点` / `9:30` / `9点半`，并复用 `smart_search` 识别站点与关键词。
  - 新增 `crawler/ui/task_confirm.py`：预填站点、关键词、页数、频率、星期、时间、
    Webhook 与告警条件；支持「创建定时任务」和「现在抓一次」。
  - 简单模式智能搜索先判断定时意图；没有频率词时保持原来的立即搜索行为。
  - 句子里的飞书 / 企业微信 Webhook 地址会抽出来；没有地址时确认卡里可粘贴。
  - 创建成功后写 `settings.json`；失败保留确认卡并显示 PowerShell 错误尾部。
- **关键决定 / 放弃的方案**：
  - 只用本地规则，不把「每天几点」交给大模型：调度参数错一次的代价比关键词错一次高。
  - 必须出现频率词才视为定时意图，避免把「每天」当普通关键词时误弹任务卡。
  - 一定先确认再创建：自然语言有歧义，自动注册系统任务风险太高。
  - 告警必须落到具体 Webhook 地址；只说「发飞书」而没有地址时，确认卡提示先粘贴。
  - 不支持的「每月 / 每小时」不静默降级成每天，仍按普通搜索处理。
- **修复的隐藏问题**：`CrawlerApp._collect_settings()` 之前重建 `Settings` 时没有复制
  `scheduled_tasks` 与 `llm_*` 字段，任何一次设置保存都会把已保存的定时任务和 DeepSeek 配置清空；
  已改为从上一份设置原样保留，并用真实任务创建 + settings 落盘验证。
- **验证**：284 个测试通过（含设置保存回归用例）；本地确认卡解析
  「每周一和周四晚上8点抓B站猫，抓完发飞书 + 地址」得到
  `weekly / 20:00 / MON+THU / Webhook / fail`；真实 Windows 任务创建 → settings 写入 →
  删除 → 不存在；一句话入口与确认卡截图检查通过。
- **未决 / 下次入口**：
  - 只支持每天 / 每周；「每月」「每小时」需要先扩展 scheduler 的频率模型。
  - 只说「发飞书」但没有地址时仍需手动粘贴；后续可加一个默认 Webhook 设置。
  - 一句话里只有裸网址时还不能直接建任务；需要先用「网址一键抓」保存成站点。

### 2026-11-08 · 全量检查与小优化（1.15.1）

- **目标**：把最近几轮功能整体过一遍，修掉明显的状态丢失与解析浪费，不引入新功能。
- **做了什么**：
  - 对照 `Settings` 字段清单检查 `_collect_settings()`，发现 `auto_dedupe` 也未被复制：
    用户在设置面板关闭自动去重后，下一次任何保存都会把它重新打开；已补上。
  - 设置保存回归用例扩展到 `auto_dedupe`，避免以后新增字段再次漏复制。
  - `Parser.extract` 的单值回退改为找到第一个非空就停，不再为后面的节点逐个取值。
  - 一句话任务的时间解析先剥离 URL，避免端口数字被误判成时间。
  - 计划任务创建成功后若 settings 写入失败，撤销刚注册的系统任务，避免孤儿任务。
  - 清理未使用的导入；原理导读的解析器节选同步到新实现，避免 test_guide 失败。
- **关键决定 / 放弃的方案**：
  - 不改 CSV / JSONL 的逐条 flush：实测 1000 条 CSV+JSONL+SQLite 写入约 0.06 秒，
    落盘不是瓶颈，保留“中断最多丢一条”的语义。
  - 不把 SQLite 改成批量 commit：唯一键冲突需要 rollback，批量提交会让回滚范围变大，
    当前吞吐已经足够。
  - 不做大范围 UI 重构；这轮只做低风险、可验证的小修。
- **验证**：285 个测试通过（新增 URL 端口用例）；`compileall` 通过；
  落盘基准 1000 条约 0.06 秒；1.15.1 打包后 `--cli --version` 与 `--smoke` 均正常。
- **未决 / 下次入口**：
  - 「网址一键抓」的自动识别仍是同步请求，慢站会短暂冻结界面；可改后台线程。
  - 定时任务列表上限 20 条只在读取时截断，新增时未提示；后续可在创建时提示清理。
  - 需要更系统的静态检查；本机没有 ruff / pyflakes，暂靠 compileall + 测试。

### 2026-11-08 · 后台识别、任务上限与静态检查（1.15.2）

- **目标**：收掉上一轮列出的三个尾巴，同时用静态检查再扫一遍真实缺陷。
- **做了什么**：
  - 网址一键抓的 `detect_from_url` 移到后台线程，结果经 `queue.Queue` 回到 Tk 主线程；
    识别期间禁用按钮，完成后恢复；窗口关闭后自动停止轮询。
  - 定时任务上限提取为 `MAX_SCHEDULED_TASKS`；一句话建任务和定时任务面板在新增前检查，
    满 20 条时直接提示先删除，避免先创建系统任务再被设置截断。
  - 新增 `ruff.toml`、`requirements-dev.txt`、`tools/check.ps1`，ruff 只保留高信号规则
    （E4 / E7 / E9 / F），检查脚本依次跑 compileall、ruff、unittest。
  - 跑 ruff 发现 `launcher_gui._show_console()` 使用未导入的 `ctypes`，异常被兜底吞掉，
    导致打包版从资源管理器启动 `--cli` 时控制台不显示；已补上 `import ctypes`。
  - 清理 4 处未使用导入 / 空 f-string 与 1 处测试无用变量。
- **关键决定 / 放弃的方案**：
  - 用 `queue.Queue + after(100)` 而不是 `root.after` 调度后台任务，避免在子线程碰 Tk。
  - 静态检查只选 F/E9 类高信号规则，不启用会制造大量风格噪音的规则集。
  - 任务上限在“创建前”检查，而不是保存后截断：系统任务与 settings 必须一致。
- **验证**：286 个测试通过、ruff 全绿；后台识别实测 `_detect()` 11ms 返回，
  随后拿到 1 个候选；1.15.2 打包后版本与冒烟正常。
- **未决 / 下次入口**：
  - `check.ps1` 依赖 `.venv` 路径，CI 或别的机器需要先建虚拟环境。
  - 任务满 20 条时还没有“批量清理”入口；后续可在面板加多选删除。
  - ruff 目前只查高信号规则，若想统一风格再逐步启用 E501 / I / UP 等。

### 2026-11-08 · 用 CDP 替换 Playwright，成品 128 MB → 22 MB（1.15.3）

- **目标**：在不删点选 / JS 渲染的前提下把成品体积降下来，并把“为什么这么打包、怎么用浏览器”的说明补详细。
- **做了什么**：
  - 排查体积：`picker_deps` 106 MB，其中 `playwright\driver\node.exe` 约 90 MB，
    Playwright 自带的 driver package 约 13 MB；只删 `.map/.md/.ts` 最多省 2 MB，无法解决。
  - 新增 `crawler/cdp.py`：启动系统 Edge / Chrome 的 `--remote-debugging-port=0`，
    用 `websocket-client` 连接页面调试端口；实现导航、`domcontentloaded/load/networkidle` 等待、
    `wait_selector`、取 HTML、HTTP 状态、cookies / localStorage 登录态与点选 binding。
  - `crawler/fetcher.py` 的 `render: true` 路径改走 `CDPBrowser.navigate()`；
    `crawler/ui/picker.py` 改走 CDP，PICKER_JS 的回调改为传 JSON 字符串。
  - `build_exe.ps1` 删除 Playwright 安装与 `picker_deps` 复制；`installer.iss` 同步移除该目录；
    `requirements.txt` 增加 `websocket-client`；`launcher_gui.py` 删除 `picker_deps` 挂载。
- **关键决定**：
  - 不把 `picker_deps` 改成“可选下载包”：用户明确要求保留功能，缺目录时点选 / 渲染会不可用，
    体验不完整。直接控制系统浏览器既保功能又真正减小体积。
  - 不自己实现 WebSocket，也不引入 Selenium / msedgedriver：`websocket-client` 纯 Python、
    体积约 0.2 MB，Edge / Chrome 都支持同一套 CDP，不需要版本匹配的 driver。
  - `render: true` 仍强制串行；浏览器实例一个页面，Fetcher 已有的渲染锁继续生效。
- **排掉的坑**：
  - `Runtime.addBinding` 的回调参数按 JSON 字符串传，PICKER_JS 里先 `JSON.stringify`，
    否则对象会变成 `[object Object]`。
  - CDP 的 `Page.navigate` 对 HTTP 404 不抛错，必须读 `Network.responseReceived(Document)` 的
    status 再判断；已在 fetcher 层保留 `status >= 400` 的失败处理。
  - `networkidle` 的 `Page.loadEventFired` 可能先于等待调用到达，事件必须先入队；
    `CDPSession` 用按方法名的事件缓冲，等待时先查缓冲再收新消息。
  - 关闭浏览器用 `taskkill /F /T` 杀掉页面与子进程，再删临时 `user-data-dir`，
    避免残留 Edge 进程占用临时目录。
- **验证**：
  - 292 个离线测试通过；ruff 全绿；`compileall` 通过。
  - 本地 HTTP 实测：200 页面取到 JS 渲染后的 HTML；302 跟随到最终地址；404 按失败处理。
  - 点选实测：headed Edge + 自动点击列表项，收到 `div.item`（命中 2 处），关闭后进程退出。
  - 打包：`WebCrawler\` 22.30 MB（exe 21.06 MB），`--cli --version` 与 `--smoke` 均正常。
- **未决 / 下次入口**：
  - 企业环境若禁用浏览器远程调试，点选 / 渲染会失败，已在 README 排错表写明；
    需要时可增加 `--remote-debugging-pipe` 的备用通道（当前未实现）。
  - 下一轮可继续看：包体已不再是瓶颈，优先补使用说明、测试或功能。

### 2026-11-09 · 定时任务扩展与 app.py 拆分（1.16.0）

- **目标**：按顺序收掉三件事——清理旧交付包与文档顺序、补定时任务的频率/批量/默认
  Webhook、把 4.2k 行的 `ui/app.py` 拆开，同时保持行为不变。
- **做了什么**：
  - 删除根目录 `网页爬虫-交付版-1.7.0.zip`（78 MB，11/02 的旧交付物）。
  - 把 DEVLOG 里误插在会话记录开头的 1.15.3 条目挪回末尾，恢复按时间追加的顺序。
  - `scheduler.py`：新增 `monthly`（`days_of_month` 1–31，可多选）与 `hourly`
    （`interval_hours` 1–23，`time` 作为起始锚点），补充 `describe_frequency`、
    `normalize_days_of_month`、`normalize_interval_hours` 与 `delete_tasks` 批量注销。
  - `task_intent.py`：识别「每月 1 号和 15 号」「每 2 小时 / 每隔 3 小时」，
    频率优先级 每小时 > 每月 > 每周 > 每天；解析时间前先摘掉频率短语，避免「2 小时」被当成 02:00。
  - `schedule_dialog.py`：频率下拉扩到四项，按频率显示星期 / 每月几号 / 间隔行；
    列表改多选（Ctrl / Shift / Delete），「删除选中」一次注销多条，单条失败只提示不中断；
    新建任务预填默认 Webhook；列表行改用 `describe_frequency` 显示；
    底部新增「立即运行」，用当前参数先跑一次（不创建计划任务）。
  - `task_confirm.py`：确认卡同步支持每月 / 每小时，预填默认 Webhook，摘要用统一频率描述。
  - `settings.py`：新增 `default_webhook`；`scheduled_tasks` 增加 `days_of_month` /
    `interval_hours`，旧任务缺字段时按每天兼容；`settings_dialog.py` 新增默认 Webhook 输入。
  - `ui/app.py` 拆分：卡片构建、抓取流程、站点视图、运行历史、设置持久化、仪表盘
    六块移到 `ui/panels/`，`CrawlerApp` 改为六个 mixin 组合；`clip_url` / 数字解析 /
    `open_path` 移到 `ui/common.py`，app 与面板共用。主文件 4.2k → 2.6k 行。
- **关键决定 / 放弃的方案**：
  - 面板用 mixin 而不是独立 Widget 组件：这些面板大量读写窗口状态（变量、队列、指标），
    改成独立组件要传几十个回调，风险远大于收益；mixin 只搬家不改逻辑，调用方零改动。
  - 每小时不建 24 条每日触发器，而是 `-Once` + `RepetitionInterval`；重复时长用 10 年
    而不是无限，避免 Task Scheduler 不收 `TimeSpan.MaxValue`。
  - 每月不自动把 29–31 号补成月末：跨月行为交给系统，文档写明，避免自作主张。
  - 批量删除串行调用 `Unregister-ScheduledTask`，单条失败继续处理其余，最后统一提示。
- **验证**：
  - 315 个离线测试通过（新增 19 个：每月/每小时校验与触发器、批量删除、频率描述、
    一句话解析、设置往返与默认 Webhook、面板「立即运行」）；ruff 全绿；`--smoke` 退出码 0。
  - 拆分后用离线示例跑通一轮：状态「完成：5 条」、历史 1 条、吞吐 40 条/s、错误率 0%，
    站点字段表 4 行；确认历史 / 仪表盘 / 站点视图三个 mixin 正常。
  - 定时任务面板实拍：切到每月显示「每月几号 1,15」，每小时显示「间隔 3 小时」；
    批量删除 2 条后剩 1 条且保存成功。
- **未决 / 下次入口**：
  - 已按项目负责人确认发 `1.16.0`；发版时一并修正 `version_gui.txt` 里 filevers 停留在
    `1.12.0`、与字符串版本不一致的问题。
  - `app.py` 仍有约 2.6k 行（队列轮询 / 诊断条 / 响应式等），下一轮可继续拆
    「队列轮询」与「诊断条」。
  - 每月 29–31 号的短月行为、每小时任务 10 年后到期，暂由文档说明，未做自动续期。

### 2026-11-09 · B 站匿名访问与风控处理（1.17.0 前半）

- **目标**：让 B 站预设更好用、更抗风控：不再依赖写死的 Cookie，搜索能真正返回数据，
  并补上热门 / 视频详情 / 相关推荐这类公开接口。
- **做了什么**：
  - 新增 `crawler/bilibili.py`：`finger/spi` 匿名 buvid 获取、Cookie 头合并 / 覆盖、
    风控识别（HTTP 412、`code=-352/-403/-412/-799`、只返回 `v_voucher` 占位）与分级提示。
  - `Fetcher`：首次请求 B 站前自动注入 buvid（用户自带 Cookie 优先保留）；识别到风控时
    刷新 Cookie、退避 1–5 秒重试一次；需要签名的 `v_voucher` 不重试，直接给出换接口提示。
  - `parser.extract_items_json` 支持 `container` 指向单个对象，视频详情接口可直接当站点。
  - 预设：`bilibili_search` 改用 `/x/web-interface/search/type`；新增 `bilibili_popular`、
    `bilibili_video`、`bilibili_related`；`bilibili_comments` 去掉写死的过期 Cookie。
  - README 新增「B 站公开接口怎么用」，写清 6 个预设、限速建议与不做的边界。
- **关键决定 / 放弃的方案**：
  - **不实现 WBI 签名**：它是 B 站对接口的访问控制；缺签名时改用匿名可用的旧版搜索接口，
    而不是自己算签名去绕过。同理不做登录、验证码与 Cookie 池。
  - 不把 buvid 写进 `sites.yaml` 或设置文件：每次运行现取，避免过期后整站 `-352`。
  - 风控只退避重试一次：高频重试会加重风控，一次不成就把原因和建议交给用户。
  - 不新增 CLI 参数：B 站支持放在 Fetcher 内部自动完成，配置与命令保持通用。
- **验证**：
  - 335 个离线测试通过（新增 20 个）；ruff 全绿。
  - 真实接口实测（`--limit 3`）：搜索 20 条/页、综合热门 20、视频详情 1、相关推荐 40、
    评论 20；`check bilibili_search --keyword 猫` 正常。
  - 打包版 `--cli run bilibili_search --keyword 猫 --limit 2`：日志出现
    「已自动获取匿名 Cookie」，写入 2 条、字段完整；`--smoke` 退出码 0。
- **未决 / 下次入口**：
  - 搜索接口是旧版公开接口，B 站若下线需改用其他公开来源；不要用 WBI 签名兜底。
  - 评论只取第一页（`pn=1`）；要做多页评论可把 `pn` 改成 `{page}` 并自行确认授权与频率。
  - 版本号待负责人敲定；建议 `1.17.0`（新增预设与匿名访问能力）。

### 2026-11-09 · 评论楼中楼、风控观测与失败重跑（1.17.0）

- **目标**：把「全部」四项一次做完：评论多页 + 楼中楼、风控观测、失败重跑，并发布 1.17.0。
- **做了什么**：
  - `bilibili_comments` 改用 `pn={page}` 翻页、默认 2 页，补 `rpid` / `rcount` 字段；
    新增 `bilibili_comment_replies`（关键词填主评论 rpid）抓楼中楼。
  - `Fetcher` 增加风控计数：`risk_hits` / `cookie_refreshes` / `risk_notes` 与
    `risk_summary()`；命令行摘要新增「风控 : N 次（刷新 Cookie M 次）」，
    界面写日志并弹 Toast。
  - 新增 `crawler/failures.py`：失败清单 SQLite（站点/阶段/URL/原因/列表行快照/attempts），
    同一 URL 反复失败累加次数。
  - 新增 `crawler/retry.py`：只补跑详情页失败，成功即标记 resolved；CSV / JSONL 按
    `unique_by` 重写（不产生重复行），SQLite 用 upsert；`storage.SqliteStore.upsert` 同步补上。
  - `Spider.on_page_error` 详情失败时多传列表行快照（四参数），旧三参数回调自动兼容。
  - CLI 新增 `retry <站点>`；`run` 结束打印待重跑条数；GUI 诊断条新增
    「重跑失败项（N）」，后台线程补跑并回写，完成后刷新计数与提示。
  - 版本升到 `1.17.0`：`__init__.py`、`version_gui.txt`、`installer.iss`、CHANGELOG 同步。
- **关键决定 / 放弃的方案**：
  - 只重跑详情页失败；列表页失败需要整轮重跑（补列表页会重新翻页，语义不同）。
  - CSV / JSONL 用"重写"而不是"追加"：追加会产生同一行的第二份，重写才能保证结果干净；
    SQLite 用 upsert 原地更新。
  - MySQL 暂不参与重跑回写：连接信息在设置里，命令行/面板不总能拿到，不做猜测。
  - 失败清单单独一个 SQLite 文件，不混进 CSV / JSONL，避免污染结果。
- **验证**：
  - 348 个离线测试通过（新增 11 个失败清单 / 重跑用例、2 个 SQLite upsert 用例）；ruff 全绿。
  - 真实接口：评论 2 页、楼中楼 20 条、搜索 / 热门 / 详情 / 相关均正常。
  - 失败重跑端到端（CLI）：详情页先 500 → 2 条入清单；`retry` 后 2 条补齐，
    CSV / JSONL 各 2 行且 `born` 已填。
  - 界面链路：跑一轮失败 → 诊断条计数 1 → 点「重跑失败项」→ 补全、计数归零。
- **未决 / 下次入口**：
  - 列表页失败的重跑、MySQL 回写、失败清单的清理入口还没做。
  - 评论 / 楼中楼的 `oid` 是预设里写死的视频，换视频需要手动改 URL。
  - 打包版需在发版时重新构建并做一次 CLI 冒烟。

### 2026-11-09 · 站点变量：评论 oid 变成参数（1.18.0）

- **目标**：评论接口的 `oid` 不再写死在 URL 里，换视频只改输入。
- **做了什么**：
  - `SiteConfig.variables`：站点可声明自定义占位符（如 `oid`），`start_urls` 写 `{oid}`；
    `Spider` 在填 `{keyword}` 后按同样规则编码替换变量，界面 / `--var` 覆盖默认值。
  - 配置解析新增校验：未定义占位符、保留名（keyword / page）、非法变量名直接报错。
  - `bilibili_comments`：`oid={keyword}`，关键词填 BV 号或 aid（实测 BV 可直接用）。
  - `bilibili_comment_replies`：`oid={oid}` + `root={keyword}`，视频号放进 variables，
    界面自动出现「变量 oid」输入行，命令行 `--var oid=...`。
  - `selector_check.fill_check_url` 与 CLI `check` 同步支持变量。
  - 后续优化：占位符替换收敛到 `crawler/urlfill.py`（Spider / check / 界面预览共用）；
    已有 `buvid3` Cookie 时跳过 `finger/spi`；界面在会话内记住各站点的变量输入；
    `check` 对未知名变量给提示；评论默认页数从 2 改回 1，少发一次空请求。
  - README / 配置示例 / 原理导读节选同步。
- **关键决定 / 放弃的方案**：
  - 不做 B 站专用参数，而是做成通用的站点变量：`{oid}` 只是占位符，其他站点也能用。
  - 变量值按 `quote_plus` 编码，和 `{keyword}` 一致；空值不覆盖配置默认值。
  - 楼中楼必须同时有视频号和 root，所以一个做关键词、一个做变量；不把两个 ID 拼成一个字符串
    （拆分规则会把配置复杂度转嫁给用户）。
  - 不把变量写进定时任务描述：定时任务用配置里的默认值，需要别的值就改配置或新增任务预设。
- **验证**：
  - 368 个离线测试通过（新增 12 个：变量解析、占位符校验、URL 替换、check 替换、
    `--var`、Cookie 检测 / 跳过 buvid、界面变量记忆）。
  - 真实接口：`bilibili_comments --keyword BV1GJ411x7h7` 2 条；
    `bilibili_comment_replies --keyword 318675704769 --var oid=...` 2 条。
  - 界面实拍：楼中楼显示「变量 oid」行，切到评论后自动隐藏；变量值随站点重置为默认。
- **未决 / 下次入口**：
  - 定时任务 / 一句话建任务目前不带变量值，只能用配置默认值；要支持需扩展任务结构。
  - 变量名冲突（不同站点同名）不是问题，但调度时只认当前站点。
  - 版本号待负责人敲定；建议 `1.18.0`（新增通用能力）。

### 2026-11-09 · 界面密度与矮窗口布局（1.18.1）

- **目标**：把 820 / 900 高窗口里“结果预览完全看不见”的问题修掉，
  同时收紧任务卡、给右栏补内容。
- **做了什么**：
  - 根因：任务卡 332px + 日志自然高度 178px 超过工作区，预览行被挤成 1px。
  - 任务卡：简单模式隐藏参数分隔线；输入框 ttk padding 7→5；关键词 / 变量 /
    智能搜索行留白 6→4；任务卡高度 332→285。
  - 日志与预览：两行都参与分配（1:2），预览保底 90px；日志头 / 工具栏 / 文本
    内边距各收 2–4px，矮窗口也能看到两行日志。
  - `_fit_vertical` 改用根窗口高度推算工作区，避免拖动时用到上一帧的 left 高度。
  - 右侧新增「最近运行」卡片：最近 3 轮时间 / 站点 / 条数 / 耗时 + 打开输出；
    运行结束自动刷新。
  - 最小窗口、默认窗口、简单 / 详细模式都实拍确认；`docs/gui.png` 更新。
- **验证**：
  - 369 个离线测试通过（新增 1 个最近运行卡片渲染）。
  - 1280x820 / 1440x900 / 1280x940 三档截图：预览均可见，日志至少两行，
    任务卡无控件重叠；简单 / 详细模式切换正常。
  - ruff 全绿，`--smoke` 退出码 0。
- **未决**：
  - 右栏在 1440x1000 以上仍会留白，后续可放“站点健康度”或输出体积趋势。
  - 日志工具栏仍占一行，若还想多两行日志，可改成可折叠。

### 2026-11-12 · 登录助手：人过验证码，程序复用会话（1.19.0）

- **目标**：回答“登录 / 验证码怎么办”，给出可落地的方案，而不是绕过。
- **做了什么**：
  - 新增 `crawler/login.py`：`login_site()` 打开可见 Edge / Chrome，等用户
    完成登录 / 验证码后读取 Cookie 与 localStorage，写成 Playwright
    `storage_state`（默认 `data/<站点>.storage.json`）。
  - CDP 增加 `cookies()` / `current_url()` / `local_storage()`，复用现有浏览器驱动。
  - `Fetcher` 新增 `storage_state` 参数：HTTP 请求注入 Cookie（按域名过滤），
    `render: true` 时整份交给 CDP；`run_selector_check` 同步支持。
  - CLI 新增 `login` 子命令与 `--storage-state`；`run` / `check` / `retry`
    自动找默认登录态。
  - GUI：详细模式任务卡「登录」、`Ctrl+K` 命令面板入口；后台线程开窗，
    主线程弹提示，用户点确定后导出 Cookie。
  - README 新增「登录 / 验证码怎么办」，列三种方式与边界。
- **关键决定 / 放弃的方案**：
  - 不做自动打码、不接打码平台：验证码是给人过的，工具只复用登录结果。
  - 用可见浏览器而不是内置登录表单：扫码 / 短信 / 滑块都能覆盖，也不接触密码。
  - 默认路径 + 自动读取，避免每次都写 `--storage-state`；文件名含站点 key，互不干扰。
  - Cookie 按目标站点域名过滤，避免把第三方 Cookie 带给无关请求。
  - 显式 `Cookie` 头优先于登录态：用户手填的值更可能是当前调试结果。
- **验证**：
  - 376 个离线测试通过（新增 7 个登录态用例）；ruff 全绿，`--smoke` 退出码 0。
  - 本地端到端：登录页设置 Cookie → 导出 storage_state → run 复用成功；
    无 Cookie 时 403，带登录态 1 条数据。
  - 真实浏览器窗口能打开并导出 Cookie（本地服务）；未对真实账号登录测试。
- **未决 / 下次入口**：
  - 登录态过期检测（401 / 跳登录页自动提示重新登录）还没做。
  - 不支持自动点击“登录”按钮；需要用户手动完成。
  - 版本号待负责人敲定；建议 `1.19.0`（新增能力）。

### 2026-11-12 · 登录态自动续期与 refresh（1.20.0）

- **目标**：回答“能不能全自动”，把能自动的部分做掉：登录后的抓取与会话续期。
- **做了什么**：
  - `Fetcher.close()` 在加载登录态时，把本轮 `session.cookies` 的新增 / 更新项合并回
    storage_state（保留原 Cookie 与 origins，过期项剔除）；同一轮只写一次。
  - 新增 `crawler refresh <站点>`：访问一次站点（默认第一个 start_urls，可 `--url`），
    触发服务端续期并回写；可挂计划任务做保活。
  - README 增加「能全自动吗？」表格：抓取全自动、会话自动续期、验证码必须人一次、
    打码平台不内置。
- **关键决定 / 放弃的方案**：
  - 不内置账号密码托管 / 自动填表：密码是敏感信息，且多数站点仍有验证码 / 2FA，
    收益低、风险高。
  - 不接第三方打码服务：费用、合规、稳定性都不可控，也不符合项目边界。
  - 续期只在 `close()` 写一次，避免并发详情线程频繁写文件；失败只告警不中断抓取。
- **验证**：
  - 379 个离线测试通过（新增 1 个 Set-Cookie 回写用例）；ruff 全绿，`--smoke` 0。
  - 本地服务验证：载入 state → 访问设置新 Cookie 的页面 → 关闭后新旧 Cookie 都在。
- **未决**：
  - 登录态彻底过期（服务端不再续期）仍需人重新 `login`；当前只提示，不自动打码。
  - `refresh` 还没放进图形界面的计划任务面板，需要用命令行或系统计划任务。

### 2026-11-12 · 原理导读第 08 章：登录与自动续期（1.20.1）

- **目标**：把登录助手、storage_state、自动续期讲清楚，能对着源码看。
- **做了什么**：
  - `guide_content.py` 新增第 08 章「登录、验证码与自动续期」，5 段讲解 +
    4 段代码：`login_site()` 可见浏览器、storage_state JSON 结构、
    `Fetcher.close()` 回写、`refresh` 保活命令。
  - 代码块带 `source_file` / `symbol` / `anchor`，`test_guide` 会校验它们
    还能在真实源码里找到，防止讲解过期。
  - README 更新章节数 7 → 8，并放第 08 章截图 `docs/guide-login.png`。
- **关键决定**：
  - 第 08 章放在“想改东西改哪里”之后，作为最后一个专题：先会改，再理解登录边界。
  - 只讲“人能过一次验证、程序复用会话”，明确不自动打码、不托管密码。
- **验证**：
  - 379 个离线测试通过（guide 结构 + 锚点校验）；导读窗口实拍第 08 章正常。
  - ruff 全绿，`--smoke` = 0。
- **未决**：
  - 导读里的登录示例仍是本地/命令行流程，后续可加“点一下打开登录助手”的按钮。

### 2026-11-12 · 定时任务变量与列表页补跑（1.21.0）

- **目标**：补齐“全自动”的两块短板——计划任务丢变量/登录态、列表页失败只能整轮重跑。
- **做了什么**：
  - 定时任务 extra：SchedulerDialog / TaskConfirmDialog 接收 `task_extras`，
    保存时把站点 `variables` 与 `storage_state` 写进任务；`build_cli_arguments`
    生成 `--var` / `--storage-state`。
  - 编辑同一站点的任务时保留任务里已存的变量/登录态，不被当前界面覆盖。
  - 新增 `retry_list_failures()`：把失败页当作单页站点，用 Spider 重新抓列表和
    详情，只把新键追加进输出；`retry_all_failures()` 串起详情 + 列表。
  - `merge_outputs(only_new=True)` 与空值保护：列表补抓不覆盖已有详情字段。
  - 失败清单不再依赖 `detail`，纯列表站点的失败页也会记录。
- **关键决定**：
  - 列表补跑只追加新键，不更新已有行：列表字段不完整，覆盖会把详情字段抹掉。
  - 任务保存的是“快照值”，不是运行时再读配置；这样计划任务可复现，换配置不影响旧任务。
  - 立即运行（on_run_now）也会把任务里的变量写回界面，再走正常抓取。
- **验证**：
  - 385 个离线测试通过（新增 6 个）；列表页端到端：500 → retry → 新增 2 条、清单归零。
  - ruff 全绿，`--smoke` 0；打包版待构建验证。
- **未决**：
  - 列表页补跑依赖 `unique_by`；没有唯一键的站点仍只能整轮重跑。
  - MySQL 仍不参与回写。

### 2026-11-12 · Excel 导出（1.22.0）

- **目标**：给非技术用户一个能直接双击打开的 `.xlsx`，且不增加打包体积。
- **做了什么**：
  - 新增 `crawler/xlsx.py`：zipfile + 手写 OOXML，表头加粗、冻结首行、
    自动筛选、列宽估算；数字写成数字，其余内联字符串，避免 ID 变科学计数法。
  - `Pipeline` 新增 `xlsx` 格式，`all` 变成 CSV+JSONL+SQLite+Excel；
    CLI / 格式下拉 / 定时任务格式同步。
  - 预览「导出」默认 Excel，也可选 CSV；只导出当前筛选/排序后的行。
  - `merge_outputs` 支持重写 Excel；只有 Excel 输出时用 `read_workbook()` 读回再更新。
- **关键决定**：
  - 不引入 openpyxl：单 exe 体积敏感，且只需要“能打开、能筛选”的单表；
    标准库实现约 250 行，可控。
  - 所有值尽量按文本写，只有数值保持数值：ID、BV 号、电话号码不会丢精度。
  - 导出当前预览而不是全量：预览本来只保留最近 500 条；全量请用 `-f xlsx`。
- **验证**：
  - 391 个离线测试通过（新增 6 个 xlsx 用例）；用本机 Excel 实际打开，
    UsedRange 3×6、无修复提示。
  - CLI `-f all` 生成四类文件；`retry` 能重写 Excel；ruff 全绿，`--smoke` 0。
- **未决**：
  - 单工作表、无公式/图表/多 sheet；超大数据仍是全量内存后一次性写出。

### 2026-11-12 · 系统体检与启动路径修复（1.22.1）

- **目标**：把“单测全绿”推进到“系统级敢长期挂着跑”。
- **做了什么**：
  - 新增 `tools/health_check.py`：打包版版本 / smoke、干净目录首次启动、
    11 个预设小样本、登录助手 → run 复用 → refresh、Excel 读回；
    `--scheduler` 还会真实创建 → 启动 → 检查输出 → 删除一个 Windows 计划任务。
  - 体检报告 `docs/health-check.md`，21/21 通过。
  - 修复：打包版 `--cli` 在干净目录首次运行时，launcher 直接拼不存在的
    `config/sites.yaml`，没有走 `resolve_config`，不会自动复制内置配置。
  - 修复：计划任务的工作目录里有 config 时，launcher 仍然用 exe 旁的配置，
    导致自定义配置的任务找不到站点；现在优先 cwd/config，再退回 exe 目录。
  - README 补系统体检章节，并补齐多个测试文件说明（原先列表停在 1.20 之前）。
- **关键决定**：
  - 体检工具只读项目、临时文件放 `.tmp/health-check`；计划任务用独立名字并在
    finally 里删除，不留垃圾。
  - 干净目录测试在 DSH 下需要把复制出来的 exe 完整性级别设为 Medium，
    否则 onefile 无法创建临时目录；这只是测试环境处理，不进入产品逻辑。
- **验证**：
  - 21/21：版本、smoke、干净目录、11 预设、登录、refresh、Excel、计划任务。
  - 计划任务实际执行输出 `{"text": "scheduled"}`（同时验证了 `--var` 与
    `--storage-state` 被带进系统任务）。
  - 391 个离线测试通过，ruff 全绿。
- **未决**：
  - 体检依赖网络与当前登录用户；CI 里只能跑离线部分。
  - 计划任务测试需要创建系统任务，默认不跑，必须显式 `--scheduler`。

### 2026-11-12 · JSON 游标翻页（1.23.0）

- **目标**：补上 JSON 接口的第二种翻页方式，覆盖 B站 reply/main 这类游标接口。
- **做了什么**：
  - `CursorRule`：`path`（响应里的游标点路径）、`start`（第一页游标，默认 0）、
    `end_path`（可选 is_end 点路径）。
  - Spider `_crawl`：首屏填 `cursor.start`；每页解析 `path`，填回 `{cursor}`；
    空 / 0 / false / is_end / 不前进 / max_pages 时停止。
  - 配置校验：cursor 仅 JSON 源、必须出现 `{cursor}`、不能和 `{page}` 同时用。
  - `check` 与界面预览使用 start 游标，避免把 `{cursor}` 原样发出去。
  - README / 原理导读补游标说明。
- **关键决定**：
  - 用独立 `cursor` 规则而不是复用 `next`：HTML 的 next 是选择器，JSON 的是响应点路径，
    语义不同，分开更不容易配错。
  - 游标值统一 `quote_plus` 编码，和 `{keyword}` 一致。
  - 不推进 / 回到相同游标就停，防止服务端返回固定游标导致死循环。
- **验证**：
  - 401 个离线测试通过（新增 10 个，含本地游标接口 3 页、max_pages 截断、\n    编辑器保留 cursor）。
  - 系统体检 22/22；ruff 全绿，`--smoke` 0。
- **未决**：
  - 游标是“字符串/数字”模型；需要 POST body 游标的接口还不支持。
  - 没有把某个 B站游标接口做成预设，先用配置示例说明。

### 2026-11-12 · B站游标预设（1.24.0）

- **目标**：把 cursor 能力落到真实 B 站接口上，同时把匿名限制讲清楚。
- **做了什么**：
  - `config/sites.yaml` 新增 `bilibili_reply_main`：`/x/v2/reply/main`、
    `next={cursor}`、`cursor.path=data.cursor.next`、`end_path=data.cursor.is_end`。
  - `oid` 用站点变量，默认 BV1GJ411x7h7；界面出现「变量 oid」，CLI 用 `--var`。
  - 字段 rpid / user / comment / likes / rcount / ctime，`unique_by: [rpid]`。
  - README B 站章节 7 → 8 个预设，注明匿名 3 条 / is_end 与登录态限制。
  - 健康检查预设矩阵加入该预设；干净目录检查改为 12 个站点。
- **关键决定**：
  - 不把它包装成“能抓全部评论”：匿名实测第一页就 is_end=true，只有 3 条；
    如实写进名称、注释与文档，避免用户误判。
  - 不合并 top_replies：单 container 只能选一个数组，置顶评论另配预设更清楚。
- **验证**：
  - 真实接口 `--var oid=BV1GJ411x7h7`：1 页、3 条、0 失败，
    日志出现「游标翻页结束（data.cursor.is_end）」。
  - 402 个离线测试通过；健康检查 23/23；ruff 全绿。
- **未决**：
  - 登录态下能否翻更多页未实测（没有真实 B 站账号登录态）。
  - 若要抓置顶评论，需要另加一个 container 或扩展多容器。

### 2026-11-13 · 登录态加密与看板（1.25.0）

- **目标**：解决「Cookie 明文躺在 exe 旁边」这个真实安全债。
- **做了什么**：
  - `save_storage_state` 改为 DPAPI 加密 envelope，文件里不再有明文 Cookie；
    保存后 `icacls` 尽力收成仅当前用户可读写。
  - `_read_state` 兼容旧明文；`read_state_data()` / `state_summary()` 提供解密与看板数据。
  - 右侧新增「登录态」卡片：Cookie 数、是否加密、最早过期时间 + 登录 / 刷新 / 清除；
    `Ctrl+K` 也有刷新 / 清除命令。
  - 刷新登录态：用当前 state 访问一次站点，Fetcher close 自动回写加密文件。
  - CDP 新增 `storage_state_data`，render 直接使用解密后的内存数据，不生成明文临时文件。
  - 体检新增「登录态加密落盘」。
- **关键决定**：
  - 用 DPAPI 而不是自建密码：绑定 Windows 用户，换机/换用户解不开，符合“本机工具”定位。
  - 保留旧明文读取，避免升级后用户突然全部要重新登录；写入时自动迁移。
  - 看板读取失败（换用户/损坏）显示“登录态不可用”，不覆盖原文件。
  - ACL 是尽力而为；真正防线是 DPAPI，ACL 只减少同机其他账户读取密文的机会。
- **验证**：
  - 406 个离线测试通过（新增加密往返、旧明文、损坏密文、看板、CDP 注入）。
  - 系统体检 24/24；登录态文件无明文 Cookie；真实计划任务、Excel、游标仍通过。
  - ruff 全绿，`--smoke` 0。
- **未决**：
  - 非 Windows 环境 `secret_store` 退化为 base64，不是真加密（仅测试用）。
  - 看板暂不展示每个 Cookie 的名称 / 域名明细。

### 2026-11-13 · Cookie 明细：看得见才敢复用（1.26.0）

- **目标**：1.25.0 把 Cookie 加密了，但“里面有什么、哪个快过期”仍看不见；
  排障时只能重新登录或手动解 JSON。
- **做了什么**：
  - `login.state_cookies()`：解密 / 读取后过滤无名称项，按域 + 名称排序，
    同时返回 origins；CLI 与 GUI 共用。
  - CLI `crawler cookies <站点>`：表格输出名称 / 域 / 路径 / 过期 / 属性，
    默认 `***cdef` 打码；`--show-values` 明文 + stderr 警告；`--json` 结构化，
    localStorage 值也走同一套打码，避免“Cookie 打码了、token 却裸奔”。
  - `CookieDialog`：只读 Treeview，显示值可切换，复制 Cookie 头，Esc 关闭。
  - 登录态卡片加「明细」链接，命令面板加「查看登录态 Cookie」，教程第 08 章补一行。
  - 体检加「登录态 Cookie 明细」，跑真实 exe 的 `cookies --json`。
- **关键决定**：
  - 默认打码 + 显式开关：明细是给排障用的，不是给随手截图用的。
  - 复制 Cookie 头保留明文（否则复制没意义），但在状态栏提示“勿外发”。
  - 不做编辑 / 删除单条 Cookie：登录态由浏览器与服务端共同维护，
    手改容易和 `Set-Cookie` 回写打架；要改就重新 `login`。
- **验证**：
  - 423 个离线测试通过（CLI 三种输出、坏密文退出码、窗口打码 / 切换 / 复制）。
  - 系统体检 25/25；ruff 全绿，`--smoke` 0。
- **未决**：
  - 明细窗口暂不显示 localStorage 的具体键值，只显示 origin 与条数。
  - 单条 Cookie 的“即将过期”高亮还没做；目前只在看板汇总最早过期时间。

### 2026-11-16 · 抓取覆盖与自动化补齐（1.27.0）

- **目标**：把「还能升级」里列出的 A（多容器 + POST）、B（任务类型 + 变更告警）、
  C（配置体检 + 质量报告）一次做完，同时补上 MySQL 回写这个旧缺口。
- **做了什么**：
  - `ListRule.containers` / `all_containers`：HTML 按节点 id、JSON 按整行内容去重；
    B站 `bilibili_reply_main` 预设加入 `data.top_replies`。
  - `RequestRule`：`request.method` + `json` / `form`；请求体占位符与 URL 分开填充
    （URL 用 quote_plus，请求体原样）；页码 / 游标只在请求体里时用 `track_url`
    绕开"同一网址"判重；302 退化 GET、307/308 保留 POST。
  - `snapshot.py` + `quality.py`：快照取并集、只报新增 / 变化、空跑不写；
    质量报告只统计写入成功的条目。
  - 计划任务 `kind`：refresh / retry 不拼关键词、页数、Webhook；界面加类型下拉，
    列表显示「名称 · 类型 · 频率」。
  - `MysqlStore.upsert()` + `retry --mysql`，解决 `retry.py` 里"不碰 MySQL"的旧注释。
  - `check-config`：只做静态检查，配置解析错误仍由 `load_config` 直接失败。
- **关键决定**：
  - 变更检测只报"新增 / 内容变化"，不报"消失"：增量翻页本来就看不清全量，
    报删除会天天误报。
  - 快照只是旁路文件，写入失败静默忽略；质量报告同样不能影响抓取退出码。
  - POST 与 render 互斥（浏览器只负责 GET 渲染），在配置解析阶段直接拦下。
  - 多容器共用一套 `fields`；结构差异大时仍建议拆站点，不引入字段映射语法。
  - 配置体检的警告默认不改退出码，`--strict` 才让警告失败，避免日常运行被噪声卡住。
- **验证**：
  - 458 个离线测试通过；新增 `test_multi_post.py` / `test_quality_snapshot.py` /
    `test_config_check.py` / `test_scheduler_kinds.py`，并补 MySQL upsert。
  - 系统体检 28 项：27 通过、1 项跳过（quotes 预设在当前网络无法解析域名）；
    多容器、POST、check-config、计划任务均通过。体检对外部限流会重试一次，
    DNS 失败标记为跳过而不是产品失败。
  - ruff 全绿，`--smoke` 0。
- **未决**：
  - 多容器暂不支持"每段不同 fields"，也不支持 POST 表单里的嵌套结构。
  - 变更快照按输出前缀存一份；多任务共用同一输出前缀时会互相覆盖。
  - GUI 的失败重跑面板暂不自动回写 MySQL，走命令行或定时任务补跑更稳。

### 2026-11-17 · 界面现代化：保留配色，换掉工业外形（1.28.0）

- **目标**：让 Tkinter 界面更接近网页仪表盘，同时保留已经定稿的石墨酸柠 /
  冷钢灰配色（项目负责人明确「原来那个颜色就好」）。
- **做了什么**：
  - `theme.py` 增加 `FLAT_UI` / `RADIUS`：所有主题共用现代面板与圆角，
    颜色仍走 `_STEEL` / 默认两套，不新增浅色方案。
  - `widgets.card()` 在卡片四角放 10×10 Canvas，用四分之一的 pieslice 裁出圆角；
    内容创建后 `raise` 角块，保证不被内层 Frame 盖住。
  - `widgets.rounded_rect()` 用 10° 步进的圆弧点集画圆角矩形，按钮的填充、
    描边、悬停环、点击涟漪、焦点框全部改用它。
  - 字体改 Microsoft YaHei UI / Segoe UI / Segoe UI Variable Display；
    卡片底色与描边略微提亮，间距从 24/16/12 提到 28/20/16。
  - 日志区从裸背景改成独立卡片，与预览、任务卡一致。
  - 导航选中态从整块反白改成浅底 + 竖条 + 亮色图标。
- **关键决定**：
  - 不引入 Pillow 生成圆角图片：运行依赖里没有 Pillow，Canvas 圆弧足够；
    也避免打包体积继续增长。
  - 浅色 paper 主题试做后删除：用户明确保留原配色，不值得多维护一套。
  - 圆角只做到 10px 左右，避免 Tk 的圆弧锯齿在小尺寸下显得脏。
  - 动效、分区、信息结构都不动，只换外壳，降低回归风险。
- **验证**：
  - 459 个离线测试通过；ruff 全绿；`--smoke` 0。
  - `tools/capture_ui.py` 重拍主界面，卡片圆角/按钮胶囊/日志卡片均可见。
  - 系统体检 28/28，功能链路未受影响。
- **未决**：
  - ttk 输入框仍无法圆角，只能靠描边和间距弱化；
  - hero 大横幅保持直角，作为整页的「全幅 banner」处理。

### 2026-11-17 · 账号导入与保底（1.29.0）

- **目标**：把「账号」从单一登录态升级为可导入、可排序、可兜底的账号库；
  负责人明确要求支持账号密码导入，并选择「无验证码时自动登录」。
- **做了什么**：
  - `accounts.py`：`data/accounts/<site>/` 下每个账号一个 DPAPI 加密的
    `.account.json`（用户名 / 密码 / 备注），登录态复用 `.storage.json`；
    `index.json` 只存主账号与顺序，不含密钥。
  - 导入：Cookie 头、storage_state、Netscape cookies.txt、CSV / JSON 批量；
    账号名做文件名清洗，密码不回显、不写日志。
  - `config.LoginRule`：`url / username / password / submit / success / captcha`
    选择器；`account_login.auto_login()` 用 CDP 填表提交，检测到验证码 /
    2FA 立即抛 `LoginNeedsHuman`，不做任何绕过。
  - `account_flow.prepare_account_states()`：运行前按主账号→备用顺序检查
    登录态，过期/缺失且有密码时自动登录；全部失败返回空，调用方回退匿名。
  - `Fetcher(fallback_states=...)`：401 / 403 / 跳登录页时切换下一个登录态
    并重试当前请求，每个请求最多换一次；切号后登录态回写跟着走。
  - CLI `accounts` 五个动作，run/check/retry/refresh 加 `--account` /
    `--no-auto-login` / `--no-accounts`；GUI 登录态卡片加「账号」窗口。
- **关键决定**：
  - 密码和 Cookie 分文件：登录态可以单独导出/删除，密码只在自动登录时读取；
  - 自动登录只做普通表单，不做验证码识别；遇到挑战就停，避免刷号与锁定；
  - 中途切号只重试当前请求一次，不重新翻页，避免分页/去重语义混乱；
  - 没有账号时行为保持原样：`--storage-state` / 默认登录态 / 匿名。
- **验证**：
  - 478 个离线测试；新增账号加密、导入、排序、自动登录、验证码停止、
    401/登录跳转切换、无备用报错。
  - 系统体检 30 项：29 通过、1 项跳过（quotes 域名解析失败）；
    新增本地账号导入与保底切换检查。
  - ruff 全绿，`--smoke` 0。
- **未决**：
  - 自动登录依赖站点稳定的选择器；改版后需要更新 `login` 配置；
  - 批量 CSV 导入时明文密码会短暂落盘，导入后需自行删除；
  - 切号没有冷却时间，频繁失效的账号会连续尝试，后续可加账号健康度。

### 2026-11-17 · 选择器自愈与变更差异（1.30.0）

- **目标**：按 GitHub 对标结论，先补「站点改版就 0 条」和「变更告警只有数量」
  两个最痛的可靠性缺口。
- **做了什么**：
  - `FieldRule.alternates`：HTML 单选/多选、JSON 路径都支持候选回退；
    主选择器为空才试备用，不改变原有取值语义。
  - 快照 v2：`items` 从指纹字符串升级为 `{digest, values}`，比较时输出
    字段级 old/new；兼容 v1 纯指纹，首次升级按值重算。
  - `<输出前缀>.changes.json` 保存最近一次差异；CLI 摘要打印前 3 条，
    告警 note 带 2 条；GUI「最近运行 → 变更」打开差异窗口。
- **关键决定**：
  - 只报新增/字段变化，不报消失（增量翻页看不到全量）；
  - 值截断 300 字符，避免长正文撑爆快照；最多保留 200 条差异明细；
  - 选择器回退不做模糊匹配，避免"看起来有值但取错内容"。
- **验证**：
  - 483 个离线测试通过；ruff 全绿；`--smoke` 0。
  - 系统体检 30 项（外部 DNS 失败时跳过）。
- **未决**：
  - GUI 站点字段表还没有备用选择器编辑列，暂时手写 YAML；
  - 差异窗口只看最近一轮，没有历史时间线。

### 2026-11-18 · 虚拟环境瘦身与离线打包

- **目标**：本地仓库从 631 MB 降到百兆级，同时不破坏测试、打包和系统体检。
- **做了什么**：
  - 重建 `.venv`（Python 3.12.14），只装 `requirements.txt` / `requirements-dev.txt`
    真正用到的包：requests、beautifulsoup4、lxml、PyYAML、PyMySQL、websocket-client，
    加 ruff / pillow / pyinstaller；`site-packages` 从 502 MB 降到 81.7 MB。
  - 清掉历史残留：Playwright、PyMuPDF、onnxruntime、numpy、imageio-ffmpeg、networkx 等。
    代码只用系统 Edge / Chrome 的 CDP（`crawler/cdp.py`），运行时不需要浏览器依赖。
  - `build_exe.ps1` 增加 `-ForceDeps`：依赖能 import 就跳过联网安装，代理或镜像卡住时
    也能打包；依赖缺失时才回落到原来的 `pip install`。
  - 新增 `tools/fetch_wheels.ps1`：走本地代理从 PyPI 解析并下载 wheel，再
    `pip install --no-index --no-deps` 离线安装，绕开 pip 在本机长时间卡死的问题。
  - `.gitignore` 补 `.venv.old/`、`.tmp_pip/`、`pip-*/`（pip 中断留下的临时目录）、
    `.venv-freeze-old.txt`。
- **关键决定**：
  - 只动 `.venv` 和构建脚本，不碰 `design/`、`.screenshots/`、`WebCrawler/`、`data/`；
  - 删旧环境前先跑全量测试、ruff、冒烟、重新打包、体检，确认新环境完整；
  - 打包脚本依赖齐全时不再联网，避免构建被网络问题卡死。
- **验证（2026-11-18）**：
  - 483 个离线测试通过；ruff 全绿；`python launcher_gui.py --smoke` 退出码 0。
  - 用新环境重新打包 `WebCrawler/WebCrawler.exe`（21.3 MB，原 22.7 MB）；
    `--cli --version` 输出 1.30.0，`--cli list`、`--cli check-config` 正常。
  - `tools/health_check.py --scheduler` 30/30 通过（本次外网正常，无跳过）；
    `docs/health-check.md` 已同步。
  - 项目目录 631 MB → 143 MB（保留 `design/` 11.5 MB 与成品 `WebCrawler/` 22.7 MB）。
- **未决 / 下次入口**：
  - 新机器重建环境建议先跑 `tools/fetch_wheels.ps1`，直接 `pip install` 在本机会卡；
  - 安装包未构建：本机没装 Inno Setup 6（ISCC），需要时再装并跑 `build_exe.ps1`。

### 2026-11-18 · 页面动作与登录接管（1.31.0）

- **目标**：补掉两个「抓不全 / 卡住」的缺口。一是懒加载列表必须先点一下、
  滚到底、在站内搜索框里打字才出内容；二是自动登录撞上验证码后只能整轮停下，
  之前还得手动跑 `crawler login` 再导入 Cookie。
- **做了什么**：
  - 新增 `crawler/actions.py`：一行一条的动作 DSL + 映射写法，支持
    `click` / `hover` / `type` / `press` / `scroll` / `wait`，尾部可加
    `xN` 与 `wait 秒`；单页最多 20 条、重复最多 20 次、总预算 90 秒。
  - `CDPBrowser.navigate(actions=...)`：渲染完成、取 HTML 之前执行动作；
    新增 `press_key`，用 CDP `Input.dispatchKeyEvent`（`keyDown` 而不是
    `rawKeyDown`，Enter 才能真正提交表单 / 触发表单默认行为）。
  - `SiteConfig.actions` / `detail_actions`；列表页与详情页分开，
    `Fetcher.get_detail` 只跑详情页动作，`Spider` 有 `get_detail` 时优先用。
  - 配置校验：动作必须配 `render: true`；JSON 接口源、没有 `detail` 的
    `detail_actions` 直接报错；界面编辑器填了动作自动勾上渲染。
  - `takeover_login`：可见浏览器 + `done_event` / `cancel_event`，
    成功判定用 `login.success`、离开登录页且多了 Cookie，或用户点「已完成」；
    成功后走原有的 DPAPI 加密 `save_storage_state`，写进账号的目标文件。
  - 界面新增 `crawler/ui/login_takeover.py`：账号窗口「人工接管」按钮，
    自动登录报 `LoginNeedsHuman` 时直接询问是否接管；CLI 是
    `accounts login <站点> <账号> --takeover`（终端按 Enter 表示完成）。
  - 体检新增「页面动作点击加载更多」：本地服务 1 条 → 点一次变 3 条。
- **关键决定**：
  - 不做任意 JS 执行，也不内置验证码识别 / 滑块；接管只是「开窗 + 等 + 存 Cookie」，
    与 1.29.0 的安全边界一致；
  - 动作失败只警告不抛错：`click .more x5` 在内容加载完后按钮消失是正常现象，
    抛错会把已经抓到的页面一起废掉；
  - 选择器带空格必须加引号（`click "div.card > a"`），避免驼峰式模糊解析；
  - 动作不写进 defaults：这是站点页面结构决定的，不适合全局共享。
- **验证**：
  - 518 个离线测试通过（新增 35 个：DSL 解析 / 回环 / 执行 / 预算 / 配置校验 /
    编辑器往返 / 接管成功 / 取消 / 无登录页 / CLI 分支）；
  - 本地端到端：`render: true` + `click "#more"` 抓 1 → 3 条；CDP 探针验证
    Enter 可提交表单；
  - 打包版重建后 `--cli --version` 1.31.0、`--cli list`、`--cli check-config` 正常；
  - 系统体检 31 项：新增「页面动作点击加载更多」通过；本次 29 项通过、
    2 个外网预设（quotes / books）因本地 DNS 跳过。
- **未决 / 下次入口**：
  - 动作仍然只覆盖「能点出来」的页面；滚动触发的无限流需要配合 `max_pages`
    或 `--limit`，没有做「滚到不出新内容为止」的自动判定；
  - 接管登录只在账号窗口和 CLI 里有入口，定时任务失败后不会自动弹窗（无人值守时
    也没人能点），后续可加「登录态即将过期」提醒；
  - 详情页动作目前不支持「等某个元素出现再点」，需要的话下一版补 `waitfor 选择器`。

### 2026-11-19 · 可观测、本地 API 与配置迁移（1.32.0）

- **目标**：负责人一句话「全部动工」，把路线图剩余项一次做完：本地 API、
  任务健康面板、变更历史、配置导入导出，外加之前列的三个边界
  （`waitfor` 动作、滚动到底自动判定、登录态过期提醒）。
- **做了什么**：
  - `history.py`：运行历史 JSONL，`record_run` / `read_history` /
    `last_by_task`，超过 650 行重写保留 500 条；所有失败静默，不影响抓取。
  - CLI 记录历史：`run` / `retry` / `refresh` 结束写一条；计划任务命令追加
    `--run-source scheduled --task-name`，界面与 API 分别记 `gui` / `api`。
  - `task_health.py`：状态机（missing / never / fail / warn / stale / ok），
    按频率 2.5 倍判断超期；CLI `tasks`、API `/tasks`、界面面板共用。
  - `api.py`：标准库 HTTP 服务 + Bearer 令牌；`/run` 起子进程抓取并记录
    `items / errors / log_tail`；令牌与任务都落在 `data/`。
  - GUI：设置面板新增「本地 API」（启停、端口、复制令牌、随程序启动）和
    「站点配置迁移」（导出 / 导入 + 立即刷新站点）；定时任务面板新增
    「任务健康」；变更窗口新增左侧时间线；登录卡片 3 天内到期加提醒。
  - `actions.py`：`waitfor`（轮询元素，`timeout` 默认 10s）与
    `scroll stable`（滚到底后比较 `scrollHeight`，不再增长就停）。
  - `config_io.py`：导出带注释头的 YAML；导入先在临时目录 `load_config`
    验证再写回，支持 keep-existing / replace。
- **关键决定**：
  - API 只监听回环地址、所有端点都要令牌；不提供改配置 / 删数据接口，
    避免把本地抓取能力变成远程可写口子；
  - 抓取用子进程而不是线程内调用：与 CLI 行为完全一致，API 进程不会被
    一次抓取拖垮或污染状态；
  - 任务健康不读 Windows 事件日志，用自建运行历史；`--check-system` /
    面板后台才调一次 PowerShell 核对任务是否还在；
  - 配置导入导出只搬 `defaults + sites`：账号 / 登录态是 DPAPI 本机加密，
    抓取结果属于用户数据，都不适合随配置走；
  - 变更历史与运行历史都用 JSONL 追加 + 定期裁剪，不引入数据库。
- **验证**：
  - 557 个离线测试通过（新增 39 个：历史 / 健康 / API 鉴权与端点 /
    配置导入导出 / CLI 管理命令 / waitfor / 稳定滚动）。
  - GUI 探针：设置面板、任务健康面板、变更历史窗口都能构建并刷新；
    源码 `--smoke` 与打包版 `--smoke` 退出码 0。
  - 系统体检 35 项：新增「任务健康命令」「站点配置导出」「本地 API 令牌」
    「质量报告与变更历史」；本次 33 项通过、2 个外网预设（quotes / books）
    因本地 DNS 跳过。
- **未决 / 下次入口**：
  - API 没有鉴权刷新 / 限流，本机脚本高频调用时要自己控制节奏；
  - 任务健康只在打开面板 / 跑 `tasks` 时算，没有常驻告警（可后续接
    Webhook 或托盘提醒）；
  - 变更历史把每轮差异截断到 20 条，需要全量时仍看单轮 `.changes.json`；
  - 配置导入导出不带账号，换机后账号仍需重新导入（DPAPI 不能跨用户解密）。

### 2026-11-19 · 观测面板与告警闭环（1.33.0）

- **目标**：负责人说「继续」，接着 1.32.0 把可观测数据接到界面上，并补上
  无人值守时能报警的闭环。
- **做了什么**：
  - `history.summarize_history`：近 N 天轮数 / 条数 / 失败 / 按天分布。
  - 界面运行结束也写 `data/run-history.jsonl`（`source=gui`），历史窗口
    `crawler/ui/history_dialog.py` 列出全部来源；「最近运行」卡片加「全部」
    入口和一行近 7 天汇总。
  - 任务健康告警：`alerts.send_text_alert` + `task_health.should_alert_tasks` /
    `build_task_alert`；CLI `tasks --webhook URL --alert-on ...` 命中才发。
  - API 监控页：`GET /dashboard?token=` 返回内嵌 HTML，页面用 Bearer 调
    `/health` `/tasks` `/history`，30 秒刷新；不新增写接口。
  - 测试基础设施：`tests/__init__.py` 在每个测试结束 `gc.collect()` 并在退出前
    销毁残留 Tk 根，修掉多线程测试里 `Tcl_AsyncDelete` 的偶发硬崩溃。
- **关键决定**：
  - 运行历史把 GUI 也纳入（之前只有设置里的 12 条快照），否则任务健康在
    纯界面使用时永远是“未运行”；
  - 任务健康告警用纯文本，不复用抓取统计的载荷格式，消息更短、更适合巡检；
  - 监控页只接受 `?token=`，且只对 `/` 与 `/dashboard` 放开这一入口，
    其余接口继续要求 Authorization 头；页面不提供任何修改操作。
- **验证**：
  - 571 个离线测试通过（新增 14 个：汇总、告警条件、文本告警、
    `tasks --webhook`、监控页鉴权与内容）。
  - 全量测试曾在进入多线程 fetcher 用例时因 Tk 对象跨线程析构硬崩，
    加入按测试回收后连续两次全绿；GUI 探针验证历史窗口与近 7 天汇总。
  - 系统体检 35 项保持通过（33/33 + 2 个外网预设 DNS 跳过）；
    ruff 全绿，源码与打包版 `--smoke` 退出码 0。
- **未决 / 下次入口**：
  - 监控页只读，没有“手动触发抓取”按钮（避免把令牌带进 GET URL 的写操作）；
  - 任务健康告警需要用户自己把 `tasks --webhook` 注册成计划任务，
    界面里还没有“建巡检任务”的快捷入口；
  - 近 7 天汇总是简单累加，没有按站点/来源拆分图表。

### 2026-11-19 · 接口识别（1.34.0）

- **目标**：负责人问「能不能加强爬的能力」，选了 A「接口增强」：把 JS 页面
  里的 JSON 接口直接变成站点配置，少走整页渲染。
- **做了什么**：
  - `crawler/har.py`：解析 HAR / 单条响应，推断条目数组（优先元素多、字段全）、
    字段点路径（嵌套对象展开一层，最多 15 个）、分页参数、请求头、POST 体；
    生成 `source: json` 站点，写回前用 `config_io.import_config` 校验。
  - `crawler/cdp.py`：`navigate(capture=True)` 记录 XHR / fetch JSON 响应，
    用 `Network.getResponseBody` 取正文；`captured_json()` 交给调用方分析。
  - CLI `har` / `probe`：候选表 + `--json`，`--write` 合并进配置，
    `--out` 先导出 YAML，`--filter` / `--index` / `--pages` / `--secrets`。
  - 界面：站点编辑器「识别接口（XHR）」按钮 + `ApiPickDialog` 候选列表，
    选中后回填数据源 / 容器 / 字段 / 输出，并把 request / headers 留在
    `_base_site` 里，保存时一并写入。
  - `parser.json_path` 支持 `$`（根数组 / 根对象），否则根数组接口没法配置。
- **关键决定**：
  - 不逆向签名（WBI 等）：只复现浏览器已成功发出的请求，`--secrets` 才带
    Cookie / Authorization，默认不把明文凭证写进 YAML；
  - HAR 与 probe 共用同一套分析代码，避免两套推断逻辑飘移；
  - 分页只认常见参数名且值是数字，不猜 offset / limit 语义，避免生成错误翻页；
  - 页面需要点击才发请求时，建议 HAR（浏览器里点完再导出），probe 只等不点。
- **验证**：
  - 594 个离线测试通过（新增 23 个）；GUI 探针验证候选窗口与表单回填
    （request / headers 未丢）。
  - 体检新增「接口捕获生成配置」「HAR 导入识别接口」，在本地服务上
    probe 生成配置后真跑一次（3 条），HAR 导入校验容器与条数；
    本次 35 项通过、2 个外网预设因 DNS 跳过。
  - ruff 全绿，源码与打包版 `--smoke` 退出码 0。
- **未决 / 下次入口**：
  - 带签名 / 一次性 token 的接口仍需要人工处理，工具只做复现；
  - probe 不会替人点击，需要交互的页面仍要 HAR 或先配 render + actions；
  - 界面回填后 JSON 源的页数仍被固定为 1（编辑器既有行为），多页请在 CLI
    用 `--pages` 生成，或手改 YAML 的 `max_pages`。

### 2026-11-19 · 解析 / 下载 / 抗封禁三件套（1.35.0）

- **目标**：负责人说「全部」，把剩余三个方向（B 解析、C 下载、D 抗封禁）一次做完。
- **做了什么**：
  - XPath：`parser` 支持 `xpath:` 前缀的字段 / 容器 / `next`；lxml 树按需构建，
    CSS 与 XPath 可混用，结果支持元素、`text()`、属性；配置加载时用 lxml 编译校验。
  - iframe / Shadow DOM：`CDPBrowser.navigate(include_frames/include_shadow)` 注入
    一段 JS，把同源 iframe 与 shadowRoot 内容塞进隐藏容器再取 outerHTML，
    原 class 选择器照常命中；跨域 iframe 静默跳过。
  - 附件下载：`config.DownloadRule` + `crawler/download.py`；`Fetcher.get_bytes`
    流式读取并限制大小；`Spider` 在条目写入后下载，统计下载数 / 失败 / 字节，
    CLI 摘要与 GUI 日志展示。
  - 抗封禁：`header_preset` 三套常见请求头（chrome / api / mobile）；
    `strict_delay` 用全局 host 时间槽替代按线程节流；`max_consecutive_errors`
    在 `_report_page_error` 累计，达到阈值抛 `CrawlAborted`，`run()` 捕获后
    标记 `stats.aborted` 并返回，CLI 退出码 1、历史备注熔断原因。
  - GUI 编辑器新增对应字段（请求头预设下拉、三个开关、熔断阈值、下载五项），
    与 YAML 双向往返。
- **关键决定**：
  - XPath 与 CSS 混用时按"每条数据一个 lxml 子树"处理，不做全页 DOM 转换，
    避免大页面双份解析；CSS 容器命中仍走 BeautifulSoup，保持原路径不变。
  - iframe / Shadow 合并只做同源、只做一层容器，不递归展开跨域内容，
    也不改变原始页面结构（隐藏 div 追加，不替换原节点）。
  - 下载只做"下载 + 落盘 + 去重"，不做断点续传；大小上限默认 20 MB，
    防止把视频当附件误下。
  - 熔断只统计页面级失败，不把"某条详情 404"当成站点故障的唯一定论；
    阈值默认 8，给的余量比 5 大，避免正常站点偶发失败被误熔断。
  - `download` 写在站点级而不是命令行，保证定时任务与界面行为一致。
- **验证**：
  - 614 个离线测试通过（新增 20 个）；GUI 探针验证新字段回填与 `_collect`。
  - 体检新增「XPath 选择器」「附件下载」「连续失败熔断」本地端到端检查，
    本次 38/38 通过、2 个外网预设 DNS 跳过（共 40 项）。
  - ruff 全绿，源码与打包版 `--smoke` 退出码 0。
- **未决 / 下次入口**：
  - 附件下载没有断点续传与并发下载，几十个 PDF 的站点会按条目顺序慢慢下；
  - XPath 只支持单文档，不处理命名空间前缀（svg 等需要 `local-name()`）；
  - Shadow DOM 合并只展开一层 shadowRoot，不递归到 slot 投影后的内容；
  - 请求头预设不包含 Cookie / 签名，反爬更强的站点仍需登录态或人工复现请求。

### 2026-11-19 · 站点模板市场（1.36.0）

- **目标**：负责人说「站点模板市场」，把常用站点配置沉淀成可浏览、可复用、
  可导入导出的模板。
- **做了什么**：
  - `crawler/templates.py`：模板 YAML 格式（id / 名称 / 分类 / 说明 / 标签 /
    requires / site）；加载内置目录（exe 旁 assets → onefile 临时目录 → 源码目录）
    与 `data/templates`，用户模板同名覆盖内置；坏模板只跳过并报错。
  - 内置 8 个模板（`assets/templates/`）：quotes / books / github_search /
    stackoverflow_search / hn_algolia / bilibili_search / bilibili_popular /
    quotes_xpath（演示 XPath）。
  - CLI `templates list/show/add/import/export`；添加走 `config_io.import_config`
    校验，输出前缀自动改成 `data/<key>`；导入支持本地文件与 URL（≤512KB）。
  - 界面 `crawler/ui/template_market.py`：搜索 + 分类过滤、YAML 预览、
    一键添加、导入文件、打开模板目录；站点库头部加入口，添加后主界面
    自动重载并选中新站点。
  - 打包：模板随 `assets/` 一起复制到成品目录，打包版实测能列出 8 个模板。
- **关键决定**：
  - 模板只搬 `site` 配置，不含账号 / 登录态 / 抓取结果，也不执行脚本；
  - 用户模板覆盖内置而不是合并，避免两个版本混在一起难以排查；
  - 添加时改 `output` 为 `data/<key>`，防止不同 key 写同一个输出文件；
  - 导入先落 `data/templates` 再重载，导入失败不影响现有模板。
- **验证**：
  - 632 个离线测试通过（新增 18 个）；GUI 探针验证窗口、过滤、添加回调、
    站点库入口都正常。
  - 体检新增「内置模板可加载」「模板添加到站点」，本次 40/40 通过、
    2 个外网预设 DNS 跳过（共 42 项）。
  - ruff 全绿，源码与打包版 `--smoke` 退出码 0，打包版 `templates list` 正常。
- **未决 / 下次入口**：
  - 没有在线模板仓库 / 版本号与更新检查，分享靠文件或 URL；
  - 模板不能参数化默认关键词（`requires` 只是提示，运行时仍要填）；
  - 界面只能一个个添加，没有批量选择多个模板。

### 2026-11-19 · 下载并发 / 任务巡检 / CI（1.37.0）

- **目标**：负责人说「继续优化」。挑三件对无人值守最有用的：附件大时下载慢、
  定时任务出问题没人知道、仓库缺自动化。
- **做了什么**：
  - `crawler/download.py` 重写为并发下载器：`Downloader(concurrency=1..4)`，
    线程池拉附件，`_reserve_path` / `_release_path` 预订目标路径，同名冲突换
    `-2`、`-3` 后缀（预订在锁内做，避免两个线程算出同一后缀）；
    `_maybe_fix_ext` 按 `Content-Type` 补后缀，也走同一把锁 + 唯一后缀循环。
  - `Fetcher.download_to`：先写 `<目标>.part`，已有 part 就带 `Range` 续传，
    206 追加、200 重写；仍受 robots / 限速 / 请求头约束。
  - `Stats` 增加 `downloads / download_errors / download_bytes /
    download_resumed`，`run()` 结束时关掉下载器并汇总，
    界面在 `_on_done` 打一行「附件下载 N 个（X MB）· 续传 M · 失败 K」。
  - `scheduler.TASK_KINDS` 加 `health`（中文「任务巡检」）：`build_cli_arguments`
    生成 `tasks --check-system [--webhook ... --alert-on ...]`，
    `validate_task` 单分支校验（要 webhook、不要站点），`with_source` 照常
    带 `--run-source scheduled --task-name`；CLI `tasks --create-task`
    （`--task-time` 默认 09:00、`--task-title` 默认「任务巡检」）。
    界面 `schedule_dialog` 任务类型下拉多一项，选到巡检就隐藏站点 /
    关键词那些与它无关的字段。
  - `.github/workflows/ci.yml`（windows-latest / py3.12：compileall、ruff、
    全量测试、`templates list --json`、上传 artifact）与 `release.yml`
    （`v*` tag → `build_exe.ps1` → `softprops/action-gh-release` 传 exe）。
  - 测试 `tests/test_patrol_download.py`：并发不串名、续传计数、巡检任务的
    创建 / 校验 / 命令拼装、两个工作流 YAML 结构；`test_advanced._FakeFetcher`
    补 `download_to`。
- **关键决定**：
  - 并发上限仍是 4，且沿用手动参数而不是自动探测——站点限速与并发是两套约束，
    盲目自动加并发容易触发风控。
  - 续传用 `.part` + `Range`，不引入断点目录或数据库：失败重跑天然续上，
    也不需要额外清理状态。
  - `health` 任务复用 `tasks --check-system`，不新写一套巡检逻辑，
    CLI / 界面 / 计划任务三条路径共用同一个出口。
  - CI 只跑离线测试，外部站点一律进体检脚本（`tools/health_check.py`），
    避免 CI 因上游抖动红掉。
- **验证**：
  - 644 个离线测试通过（新增 12 个）；ruff 全绿；源码与打包版 `--smoke` 为 0。
  - 打包版 `--cli --version` 输出 `1.37.0`；`tasks --create-task --webhook ...`
    在真实 Windows 计划任务里注册成功并删除干净。
  - 体检 42 项：40 通过、2 个外网预设 DNS 跳过；新增「附件并发下载」检查
    实际下载两个文件；模板相关检查仍通过。
  - 附件实测：`sample.pdf` / `sample2.pdf` 并发落盘，中断后重跑摘要出现「续传 1」。
- **未决 / 下次入口**：
  - 没有在线模板仓库、数据看板与质量趋势图；
  - 巡检只报异常，没有「连续 N 天异常才升级」的抑制；
  - Release 工作流还没配代码签名，SmartScreen 仍会提示未知发布者。

### 2026-11-19 · 存档打包与转移说明

- **目标**：负责人说「打个包，整个存档，加上说明，我准备保存转移」——要一份能整包
  带走、换机器还能跑的东西，而不是只有源码的 zip。
- **做了什么**：
  - `tools/make_archive.py`：扫仓库 → 过滤 → 写 zip，同时生成包内
    `ARCHIVE-README.md`（怎么用 / 目录里有什么 / 故意没带什么 / 换机要重做什么 /
    校验与常见问题）和同级 `<包名>.sha256.txt`；包名带版本、提交短号与日期。
  - 默认带上 `WebCrawler/`（可直接双击的成品）、`.git`（完整历史）、
    `design/` 与 `.screenshots/`（平时不进仓库，但存档要原样保存）。
  - 固定排除：`.venv`、`data/`（含 `WebCrawler/data/`）、`settings.json`、
    `__pycache__`/`.ruff_cache`/`.tmp`、`*.log`、上一次打出来的 zip。
  - README 增加「存档与转移」小节，目录树补上 tools 的说明。
- **关键决定**：
  - 说明写进包里、打包时生成，而不是仓库里放一份固定文档：版本 / 提交 / 文件数 /
    exe 哈希都是当场填的，不会过期；重新打包自动更新。
  - 排除 `settings.json` 与 `data/`：前者有 MySQL 密码、Webhook、API 令牌，后者有
    运行历史与本机产出；跟着包走既没用（DPAPI 换机解不开）也不安全。
  - 保留 `.git`：3.5 MB 换完整历史，解压即可 `git log` / 继续提交；不要时
    `--no-git` 一条命令就够。
  - 包内说明用 ASCII 文件名 `ARCHIVE-README.md`，避免个别解压工具把中文名弄乱。
- **验证**：
  - 673 个条目、解压后 43.3 MB、zip 41.2 MB；`zipfile.testzip()` 无损坏；必需文件
    全部命中，敏感项（settings.json / data / pycache / venv）零命中。
  - 解压到临时目录后用包内 exe 实跑：`--cli --version` → `1.37.0`、`--smoke` 退出码 0、
    `--cli templates list` 列出 8 个模板、`--cli check-config` 12 个站点 0 错误 0 警告。
  - 修正：说明初稿把冒烟写成 `--cli --smoke`，实测会报「需要 command」；正确形式是
    `WebCrawler.exe --smoke`。
- **未决 / 下次入口**：
  - zip 未加密，需要保密的交付再套 `7z -p` 或放加密盘；
  - 没有自动清理旧包，跨版本多次打包后要自己删；
  - 只在 Windows 上验证（未处理符号链接与权限位，仓库里也没有这类文件）。

### 2026-11-19 · 存档说明同时输出到包外

- **目标**：负责人说「那你一起打包说明」——说明不要只藏在压缩包里，要能单独看、单独发。
- **做了什么**：`tools/make_archive.py` 除了把 `ARCHIVE-README.md` 写进包内，再在压缩包旁边
  写一份同内容的 `<包名>-说明.md`；README 的「存档与转移」一并说明。
- **关键决定**：
  - 包内留一份（解压即见），包外再放一份（不解压就能看 / 一起发出去）；两份来自同一个
    字符串，避免出现两个版本不一致。
  - 包外说明用中文名 `-说明.md`，和 zip 并排一眼能认；包内仍用 ASCII 名
    `ARCHIVE-README.md`，避免个别解压工具弄乱中文名。
  - 校验值继续单独放 `.sha256.txt`，不塞进说明里（说明要能提前打开看，不该被哈希污染）。
- **验证**：重新打包后包内外两份说明逐字节一致（比 SHA256）；包外说明不进包，包内条目
  只会随提交对象增长；`testzip` 无损坏；解压后 exe `--cli --version` 为 `1.37.0`、
  `--smoke` 退出码 0、`templates list` 正常、`git status` 干净。

### 2026-11-19 · GitHub 连通性排查与 CI 加固

- **目标**：负责人问「看看 github 能不能用」，然后说「你看着搞」——先确认网络，再决定
  CI 这条线怎么收。
- **排查结果**：
  - 直连 `github.com:443` 仍超时（DNS 正常），但 `api.github.com:443` 直连可用；
  - 本机 7897 代理恢复后，`github.com` 200、`git ls-remote` / `fetch` / `push` 全通；
  - 两个待推提交（`2279fcc`、`0e61a7f`）已推送，`main...origin/main` 同步。
- **做了什么**：
  - 用 `git ls-remote` 核对四个 action 引用确实存在：`actions/checkout@v4`、
    `actions/setup-python@v5`、`actions/upload-artifact@v4`、`softprops/action-gh-release@v2`；
  - 把 CI 的每一步在本地原样跑了一遍：compileall 0、ruff 全绿、
    `templates list --json` 写出 8 个模板；
  - `ci.yml` 加 `workflow_dispatch`（可手动触发，不用为验证 CI 专门提交）、
    `concurrency`（同分支新推送取消上一轮，省额度）、`timeout-minutes: 20`；
    `release.yml` 加 `timeout-minutes: 45`；测试日志去掉 `-v`，避免几万行。
- **关键决定**：
  - 不去碰凭据：本机没有 `gh`，GCM 也不会把 token 交给脚本；为了看一眼 CI 状态去扒
    Windows 凭据管理器不值得。能用命令行验证的都验证了（action 引用、每步命令、YAML 结构）。
  - 保留两个工作流：`ci.yml` 在 push / PR / 手动触发时跑，`release.yml` 只在 `v*` tag 时跑，
    不增加日常动作。
  - `tools/check.ps1` 就是 CI 的本地等价物（compileall + ruff + 全量测试），断网也能复现。
- **验证**：
  - `tests/test_patrol_download.py` 12 个用例通过（含工作流 YAML 结构）；
  - 本地三步与 CI 一致且全绿；`git push` 后 `git status` 无 ahead/behind。
- **未决 / 下次入口**：
  - **Actions 实际运行结果仍未确认**：私有仓库的 run 需要 token 才能查，本机没有；
    要么在浏览器 Actions 页看一眼，要么给只读 token / 装 `gh` 登录，我就能直接读结论。
  - 若 Actions 页显示未启用，需要手动点一次「Enable workflow」。

### 2026-11-19 · 存档说明补「升级」与「后续」两章

- **目标**：负责人说「不用了，把怎么升级以及后续也写进去」——不再折腾 Actions 查询，
  把存档说明补成一份能直接交接的文档。
- **做了什么**：`tools/make_archive.py` 的说明模板新增两章（原「授权」顺延到第 12 章）：
  - §10 怎么升级：成品 exe 的「新目录 + 拷 settings.json / data」路径、源码的
    `git merge --ff-only` 路径、SemVer 兼容承诺、内置「检查更新」的清单格式与开关；
  - §11 后续计划：8 条待做按高/中/低排序列表现状、4 条明确不做的边界、
    版本号走法与每版要同步的六处、接手建议（check.ps1 / health_check.py / make_archive.py）。
- **关键决定**：
  - 升级写成「先解压到新目录再拷两样东西」，而不是覆盖安装：exe 运行时文件被占用，
    覆盖会半途失败，`data/` 也容易新旧混杂；旧目录天然是回滚点。
  - 兼容性直接给承诺：`1.x` 内 `sites.yaml` 只加键不改结构，缺的走默认值；
    只有 `2.0.0` 需要手工迁移，届时写进 DEVLOG。
  - 「后续」按优先级写现状，而不是空喊方向；「不做」也写明理由（合规成本），
    避免后来者重开验证码 / 签名逆向这类坑。
- **验证**：模板渲染后 12 章、212 行，路径反斜杠与代码块正常；`ruff` 全绿；
  重新打包后包内外说明仍逐字节一致，`testzip` 无损坏，解压后 exe `--cli --version` /
  `--smoke` 正常、`git status` 干净。
- **未决 / 下次入口**：说明里的「后续」需要随版本推进同步；发版时更新这张表和 §11.3 的
  测试数（现在写的是 644），否则会过时。

### 2026-11-20 · 1.37.1：交付收尾（存档工具 + 说明书 + CI 加固）

- **目标**：负责人要「打个包、整个存档、加上说明，准备保存转移」，随后要求说明里补
  「怎么升级」和「后续计划」；确认「一切都搞好了？」之后决定发 1.37.1，把这些收进版本号。
- **做了什么**：四件事
  1. `tools/make_archive.py`：扫仓库 → 过滤 → 写 zip，并生成包内 `ARCHIVE-README.md`、
     包外同内容 `-说明.md`、`.sha256.txt`；包名带版本 / 提交短号 / 日期；默认带上
     `WebCrawler/`、`.git`、`design/`、`.screenshots/`。
  2. 说明书 12 章：使用、目录、没带什么、换机三件事、校验、常见问题、继续开发、
     **怎么升级**（成品 / 源码两条路径、SemVer 兼容承诺、检查更新清单）、
     **后续计划**（待做 / 明确不做 / 发版节奏 / 接手建议）、授权。
  3. CI 加固：`workflow_dispatch`、`concurrency`、`timeout-minutes`、测试日志去掉 `-v`。
  4. README「存档与转移」小节；`.gitignore` 忽略包内说明，保证解压后 `git status` 干净。
- **关键决定**：
  - 说明写进包里、打包时生成（版本 / 提交 / 文件数 / exe 哈希当场填），不在仓库里放
    会过期的固定文档；包内用 ASCII 名 `ARCHIVE-README.md`，包外用 `-说明.md`。
  - 排除 `settings.json` 与 `data/`：前者有 MySQL 密码 / Webhook，后者是本机运行数据；
    DPAPI 加密的登录态换机本来也用不了。
  - 保留 `.git`（14 个提交，约 3.5 MB）换完整历史，解压即可 `git log` / 接着提交。
  - 不去扒 Windows 凭据管理器取 token 查 Actions：命令行能验证的（action 引用、每步命令、
    YAML 结构、本地全量测试）都验了，剩下的交给网页看一眼。
- **验证**：644 个离线测试、ruff、compileall 全过；打包版 `--cli --version` → 1.37.1、
  `--smoke` 0、`check-config` 12 站 0 错；体检 42 项（40 通过 / 2 DNS 跳过）；
  存档 `testzip` 无损坏、敏感项零命中、包内外说明逐字节一致、解压后 exe 可跑且
  `git status` 干净；`git fsck` 无损坏；本地与远端 refs 一致。
- **未决 / 下次入口**：
  - 私有仓库的 Actions 运行状态仍需网页确认（本机没有 `gh`，GCM 也不给脚本 token）；
  - 没有 git tag，`release.yml` 要 `v*` tag 才会跑；发正式包时打 `v1.37.1`；
  - 说明里的「后续」表与测试数（644）会随版本过时，发版时同步 `tools/make_archive.py` 模板。

### 2026-11-20 · 实验功能三件套（1.38.0）

- **目标**：负责人说「你全权搞，顺便升级。然后上 github 找方向与功能，看看能不能做点实验性功能」。
- **调研方向**（GitHub / 文档）：
  - Crawlee：page lifecycle hooks、非 href 链接入队、可靠的浏览器池；
  - Scrapy `SitemapSpider`：`sitemap_urls` / `sitemap_follow` / `sitemap_rules`、gzip 与
    sitemapindex 递归；
  - Firecrawl / Trafilatura / thecrawler：正文抽取 + Markdown（给 LLM 用）、
    JSON-LD / 微数据 / OpenGraph 结构化字段、结构化错误类型。
- **做了什么**：
  - `crawler/parser.py`：字段选择器新增 `jsonld:` / `meta:` / `microdata:` 三种源，
    `extract(..., page=...)` 让容器里的字段也能读整页数据；相对地址补全、坏 JSON-LD 跳过；
  - `crawler/sitemap.py`（新）：解析 urlset / sitemapindex、`.xml.gz`、GBK，include / exclude
    过滤、`max_urls` 截断；抓取仍走 `Fetcher`（robots / 限速 / 登录态都复用）；
  - `crawler/readable.py`（新）：去噪声 → 按「文本量 + 标点密度 - 链接密度」选正文容器 →
    输出纯文本与 Markdown（标题 / 列表 / 链接 / 图片 / 代码 / 表格）；
  - `crawler/spider.py`：`sitemap` 模式下逐页抽取（`max_pages` 不参与），`extract` 打开时
    给条目补 `_text` / `_markdown`（详情页优先），并发详情同样适用；
  - `crawler/config.py`：`SitemapRule` / `ExtractRule` 与校验（结构化选择器前缀、sitemap
    必须 http(s)、JSON 源不能配这两项、sitemap 站点可省略 start_urls）；
    `field_names` 按 extract 开关追加两列；
  - CLI：`run --sitemap URL`、`run --extract`；体检新增两项实验检查（共 44 项）。
- **关键决定**：
  - 三个功能都放在「显式开关」后面，默认关闭：实验能力不该改变既有站点的输出列；
  - sitemap 不写成独立命令，而是当作「页面列表来源」接进 Spider：robots / 限速 / 登录态 /
    失败清单 / 并发全部自动复用，只多一层 URL 来源；
  - 正文提取不引入 trafilatura 依赖（会多 10+ MB 与一堆语言包），手写轻量评分即可；
    代价是没有 trafilatura 那么强的多语言召回，先按实验验证；
  - Markdown 用 `_markdown` 列而不是新输出格式：CSV / JSONL / SQLite / MySQL / xlsx 全部
    立刻可用，也不必改 Pipeline 契约；
  - 界面不急于加输入框：先用 YAML 验证需求，避免为一个未定型的配置改表单与往返测试。
- **验证**：668 个离线测试通过（新增 24 个）；`ruff` 全绿；打包版 `--cli --version` 1.38.0、
  `--smoke` 0；体检 44 项（42 通过 / 2 DNS 跳过），新增两项实跑 sitemap + 正文列。
- **未决 / 下次入口**：
  - 正文提取还没有跟 trafilatura 的对照评测（可真站抽样比召回与长度）；
  - 结构化字段只读 `<meta>` / JSON-LD / itemprop，尚未解析 `itemscope` 嵌套的完整条目；
  - sitemap 模式没有 lastmod 增量（重复运行会重抓全部页面），下一步可加
    `since: 7d` 或读取 `<输出前缀>.sitemap.json` 记录上次 lastmod；
  - 界面编辑器补 `sitemap` / `extract` 表单与模板示例，是 1.38.x 的候选。

### 2026-11-20 · API 余额工具（1.38.1）

- **目标**：负责人问「token 还有多少」，纠正为「我说 api」——要看 API 额度，不是上下文。
- **做了什么**：
  - `tools/api_balance.py`：只读 `GET https://api.deepseek.com/user/balance`，
    表格 / `--json` / `--proxy` 三种用法；Key 查找顺序 `--key` → `DEEPSEEK_API_KEY`
    → DSH 凭据 `refs.DEEPSEEK_API_KEY` → 项目 `settings.json` 的 `llm_api_key`（DPAPI 解密）；
    输出只露 Key 头尾；退出码 0 / 1 / 2 区分成功、请求失败、没找到 Key。
  - 体检新增「API 余额」（共 45 项）：没 Key 或网络不通标跳过，不把外部服务抖动
    算成产品失败——和 DNS 跳过同一套口径。
  - README 补「查 API 余额」小节；目录树与体检说明同步。
- **关键决定**：
  - 只读、不碰充值 / 删 Key 等写接口；
  - 用 `--json` 让体检与外部脚本共用同一份输出，不必在体检里再写一遍 HTTP 逻辑；
  - Key 来源优先 DSH 凭据，因为那才是这台机器上实际在用的 Key；项目自带 Key 留作兜底。
- **验证**：余额实测 `sk-d4e…4d56`、CNY 29.82（充值 29.82 / 赠送 0.00）、
  `is_available: true`；671 测试、ruff、打包版 `--version` / `--smoke`、体检 45 项（43 通过 / 2 跳过）。
- **未决 / 下次入口**：
  - 余额接口只给「还剩多少」，没有消费明细；要按日统计得自己记余额快照做差；
  - 智谱（GLM）那把 Key 没有公开余额接口，只能去控制台看；
  - 可以把 `api_balance.py` 挂成定时任务，余额低于阈值时用现有 Webhook 告警（下一步）。

### 2026-11-20 · 存档支持完整快照（`--full`）

- **目标**：负责人说「那能不能给我一个完整的压缩包，包含全部的」——常规存档按设计排除了
  `.venv` / `data` / `settings.json`，现在需要一份连环境与运行数据都在的整包。
- **做了什么**：
  - `tools/make_archive.py` 新增 `--full`：跳过 `.ruff_cache` / `.pytest_cache` / `.tmp` /
    `__pycache__`（可再生缓存）与压缩包本身，其余（`.venv`、`data`、`settings.json`）全部带上；
    包名加 `-full` 后缀；
  - 完整快照的说明里插入「第 0 节 完整快照」：说明多带了什么、**含明文密钥**、`.venv` 换机不可直接用；
    第 5 节前加一句「本节是常规存档的排除清单，本包全都带上了」；
  - README「存档与转移」补 `--full` 用法与风险提示。
- **关键决定**：
  - 仍然排除可再生的缓存（`.ruff_cache` / `.pytest_cache` / `.tmp` / `__pycache__`）：
    它们没有信息量，`.tmp` 里的体检产物还会让包凭空大 20 MB；
  - 不提供「只带 data 不带 venv」之类的组合开关：常规存档已经覆盖「干净交付」场景，
    `--full` 就按字面意思给全量，避免参数爆炸；
  - 说明里把密钥风险写在最前面，包名带 `-full` 也便于一眼区分，降低误发概率。
- **验证**：全量包 773+N 项、含 `.venv/Scripts/python.exe`、`data/api-token.txt`、`settings.json`；
  `testzip` 无损坏、SHA256 与 sidecar 一致；解压后 `WebCrawler/WebCrawler.exe --cli --version` 正常；
  常规存档流程未受影响（跑一次对照确认）。
- **未决 / 下次入口**：全量包约 60–70 MB，上传网盘前自己加密；如需给别人，仍建议用常规存档。

### 2026-11-20 · 存档改名：标准包 / 全量包

- **目标**：负责人说「能不能改改名，分不出」——两个包只差一个 `-full` 后缀，扫一眼分不清。
- **做了什么**：
  - 产物名改成 `WebCrawler-<版本>-标准包-<日期>.zip` / `WebCrawler-<版本>-全量包-<日期>.zip`；
  - 包内解压目录统一为 ASCII 的 `WebCrawler-<版本>/`（不随包名变），命令行里好敲；
  - 说明与 SHA256 仍是同名 sidecar；README「存档与转移」同步命名规则。
- **关键决定**：
  - 名字里去掉提交短号：它只影响追溯，却让文件名变长、更容易看花；提交号仍写在包内说明里；
  - 用「标准包 / 全量包」而不是「精简 / 完整」：标准包不是阉割版，只是按设计不带本机密钥与
    虚拟环境；「全量包」对应 `--full`，字面一致；
  - zip 内目录保持 ASCII，避免个别解压工具把中文目录名弄乱。
- **验证**：两个包重新生成后用 `testzip`、说明一致性、SHA256、解压后 `WebCrawler.exe --cli --version`
  全部复核；常规包 779 项 / 42.5 MB、全量包 5,888 项 / 77.4 MB。

### 2026-11-20 · CI 编码失败：cp1252 打印中文崩（1.38.2）

- **目标**：负责人贴了 GitHub Actions 截图：`test (3.12)` 红，`Unit tests` 36 秒，
  `UnicodeEncodeError: 'charmap' codec can't encode characters …`，`FAILED (errors=2)`。
- **定位**：Actions 的 windows runner 是英文系统，stdout 被重定向成管道时默认编码是 cp1252；
  本地控制台是 cp936，能编中文，所以一直没暴露。用 `PYTHONIOENCODING=cp1252` 本地复现，
  两个用例稳定复现：`test_config_check.test_cli_exit_codes_and_json`（`check-config` 打印中文）
  与 `test_login_takeover.test_takeover_helper_passes_events`（接管提示打印中文）。
- **做了什么**：
  - `crawler/cli.py` 新增 `_force_utf8_streams()`，`main()` 一开始把 stdout / stderr
    `reconfigure(encoding="utf-8", errors="replace")`；真实控制台本来就是 UTF-8（PEP 528），
    受影响的主要是管道 / 日志 / CI；
  - `tests/test_cli_encoding.py`：把 stdout 换成严格 cp1252 流，跑 `check-config` 断言不崩、
    输出仍含中文；
  - `.github/workflows/ci.yml` 加 `PYTHONUTF8=1` / `PYTHONIOENCODING=utf-8`（双保险，
    也让 CI 日志本身是 UTF-8）。
- **关键决定**：
  - 在 CLI 入口统一处理，而不是给每处 `print` 加编码参数：打印点太多，入口一层足够；
  - `errors="replace"`：极端环境下宁可输出 `?` 也不要整条命令崩掉；
  - CI 仍保留环境变量：即使以后哪段代码绕开 CLI 入口，也能按 UTF-8 跑。
- **验证**：`PYTHONIOENCODING=cp1252` 复现——修复前 `FAILED (errors=2)`，修复后
  `Ran 672 tests … OK`；正常环境 672 通过、ruff 全绿；打包版 `--version` 1.38.2、`--smoke` 0；
  体检 45 项（43 通过 / 2 跳过）。
- **未决 / 下次入口**：CI 是否转绿要在 Actions 页看；`release.yml` 只打包不跑测试，
  若想把「打包前先测」也加上，可以在 release job 里复用 ci 的步骤。

### 2026-11-20 · Release 构建失败：.ps1 缺 BOM（1.38.3）

- **目标**：负责人贴了 Release 工作流截图：`Build WebCrawler.exe` 3 秒失败，
  `ParserError … Missing closing '}' in statement block`，指向 `build_exe.ps1:52`。
- **定位**：脚本本地能跑、CI 上 3 秒就挂，基本排除逻辑问题。检查发现 `build_exe.ps1` 是
  **UTF-8 无 BOM**；PowerShell 5.1 只在文件带 BOM 时按 UTF-8 解码，否则用系统 ANSI 代码页。
  Actions runner 是英文系统（cp1252），中文 UTF-8 字节里常见的 `0x93 / 0x94` 正好映射成
  智能引号 `“ ”`（PS 5.1 把这两个字符也当字符串定界符），字符串被截断 → 解析失败。
  本地是 cp936（GBK），双字节字符把这两个字节吃掉了，所以看不出问题。
- **做了什么**：
  - `build_exe.ps1`、`tools/check.ps1` 重新存成 UTF-8 with BOM；
  - 新增 `tests/test_build_scripts.py`：所有含非 ASCII 的 `.ps1` 必须带 BOM；
  - CHANGELOG 里注明 `1.38.2` 的 Release 仍会失败，以 `1.38.3` 为准。
- **关键决定**：
  - 选 BOM 而不是「把脚本里的中文全删掉」：BOM 是 PS 5.1 的标准做法，保留中文提示；
  - 选 BOM 而不是「让 workflow 用 pwsh 7」：Release 里显式 `shell: powershell` 是为了
    与本地构建一致，pgwsh 7 的行为差异反而更难排查；
  - 用测试兜住：以后再写新的 `.ps1`，忘加 BOM 会直接红。
- **验证**：用 PS 5.1 解析器 + cp1252 解码模拟英文 runner——修复前
  `PARSE FAIL (2 errors): The string is missing the terminator`，修复后 `PARSE OK`；
  本地 `build_exe.ps1` 重新打包成功；673 个测试通过、ruff 全绿、打包版 `--version` 1.38.3、
  `--smoke` 0；体检 45 项（43 通过 / 2 跳过）。
- **未决 / 下次入口**：`v1.38.2` 的 Release 仍然会失败（tag 里脚本无 BOM），以 `v1.38.3` 为准；
  若以后加 `installer.iss` 之类带中文的 Inno 脚本，也要确认编码（ISCC 建议 UTF-8 with BOM）。

### 2026-11-20 · Release 构建失败：主题素材被 gitignore（1.38.4）

- **目标**：负责人贴了新截图：BOM 修好之后 `Build WebCrawler.exe` 28 秒又失败，
  这次是脚本自己 `throw "打包失败"`（第 90 行），说明 PyInstaller 返回了非 0。
- **定位**：`build_exe.ps1` 传了 `--icon "assets\theme\app.ico"` 与
  `--splash "assets\theme\splash.png"`，而 `assets/theme/*.ico`、`*.png` 在 `.gitignore` 里
  （由 `design/source` 本地生成），CI 检出后这两个文件根本不存在 → PyInstaller 直接报错退出。
  本地一直有这两个文件，所以没暴露。
- **做了什么**：
  - `build_exe.ps1` 改成参数数组拼装：图标优先主题图标、缺失时退回仓库内的 `assets/app.ico`、
    再没有就跳过 `--icon`；启动画面缺失就跳过 `--splash` 并打印提示；
  - `launcher_gui.py` / `ui/app.py` 关闭启动画面前先看 `_PYI_SPLASH_IPC`，
    没有启动图的构建不再让 `pyi_splash` 往 stderr 打一段 traceback。
- **关键决定**：
  - 不把主题素材提交进仓库：它们由设计稿生成、且带第三方商标元素，保持本地专用；
  - 不做「CI 现场生成素材」：生成脚本依赖 `design/source`（同样被忽略），CI 上也没有输入；
  - 构建脚本做优雅降级而不是硬失败：CI 拿到的 exe 图标回退、无启动图，但功能完整；
  - launcher 的环境变量守卫：`pyi_splash` 是在 import 阶段访问 `_PYI_SPLASH_IPC` 的，
    只包 try/except 挡不住它自己打的报错。
- **验证**：临时移走两个主题素材模拟 CI → 打包成功、日志提示「改用 assets\app.ico」「跳过 --splash」、
  产物版本/冒烟正常且 stderr 干净；恢复素材重新打包后主题完整；673 测试、ruff、体检 45 项通过。
- **未决 / 下次入口**：CI 构建的 Release exe 没有启动画面与主题图标，属预期；
  若以后要发布带主题的正式包，得把生成好的素材加密/私有存放，或在 release 里从密文还原。

### 2026-11-22 · Sitemap 兼容性修复（1.38.5）

- **目标**：升级项目，补齐 Sitemap 站点从配置到抓取的使用流程。
- **决定**：保留现有 YAML 定义。缺少起始网址时，选择器检查从 Sitemap 取样，登录态从 Sitemap 地址取得站点域名。重跑内容页时直接请求失败的网址。
- **验证**：679 个测试通过。Ruff、模板校验和 12 个站点的配置体检通过。Windows 成品用本地 HTTP 服务验证了 `check` 和 `run`，并通过界面自检。
- **后续**：`sitemap` 与 `extract` 通过 YAML 配置，图形界面显示 Sitemap 地址和页数上限。

### 2026-11-24 · 说明与界面收尾（1.38.5）

- **目标**：把 1.38.5 的说明补齐，并让界面各处的页数显示一致，然后重新打包收尾。
- **做了什么**：站点库卡片、定时任务确认 / 编辑窗口、一键抓初始化改用 `site.page_limit`；README 补 Sitemap 站点置灰页数框、站点库 / 定时任务显示上限、设置记忆的例外；重跑系统体检；两份 Word 说明更新为 1.38.5、679 测试、约 23 MB，并写明 Sitemap 已支持。
- **验证**：679 测试、Ruff、模板校验通过；打包版 `--version` 输出 1.38.5、`--smoke` 退出码 0、体检 42/42 项通过；成品约 23 MB（exe 21.50 MB），技术说明仍为 1 页。
- **未决 / 下次入口**：无。

### 2026-11-24 · 文档分层：给人看与给 AI 看（1.38.5）

- **目标**：让项目可以交接——同一套事实分成「人看的维护手册」与「AI 看的接手说明」，避免每次换人 / 换会话都重新摸索。
- **决定**：不新造一套架构文档，而是以现有 `README`（使用）、`DEVLOG`（过程）、`CHANGELOG`（结果）为底座，补两份入口：根目录 `AGENTS.md` 放事实、命令、代码地图与硬约束；`docs/维护者手册.md` 展开架构、扩展、测试、发版与交接清单。README 增加文档地图，双向指路。
- **放弃**：把所有内容塞进 README（使用者文档会变得过长）；用 docx 做维护手册（不好 diff、不好随代码更新）。
- **验证**：文档中的命令、版本、测试数与当前基线一致（1.38.5 / 679 / 约 23 MB）；README 目录树与相对链接检查通过；成品已带上 `AGENTS.md` 与 `docs/` 下的交接文档。
- **后续**：以后每轮改动仍按 DEVLOG 追加；新增模块或命令时同步 `AGENTS.md` 的代码地图与手册的模块表。

### 2026-11-29 · 界面设计打磨（未升版）

- **目标**：在现有「石墨终端 + 纸面档案 + 酸柠檬信号」的视觉语言上，把主窗口、站点库、编辑器、设置、定时任务、一键抓等窗口打磨得更统一，不改抓取逻辑，不升版本。第一轮偏保守之后，按「就是做的好看就行」把主窗口工作区做成与主视觉同级的观感，而不是只求一致。
- **做了什么**：
  - `theme.py` 拉开字号层级（说明 10 / 正文 11 / 小节 12 / 品牌 17），表格行高与表头字重分开；补齐冷钢灰变体缺失的纸面色与悬停 / 按下代币；新增 `style_window()` / `DIALOG_X` / `DIALOG_Y`。
  - 所有子窗口接入石墨标题栏与统一外边距；条目详情改用与其他窗口一致的圆角卡片。
  - 控件、点选覆盖层、启动进度条去掉写死色值，全部引用主题名；文档字符串与 README 设计说明与当前（小圆角 + YaHei / Segoe）外观对齐。
  - 第二轮（工作区观感）：任务卡加大内边距；智能搜索改成「标题行 + 整宽输入 + 粘贴网址」；日志两条工具栏收成一条（F5 / Esc 只留在页脚）；预览与日志同一套卡片壳，分隔条加居中握柄。
  - 预览空态改为居中的酸柠檬条 + 标题 + 下一步说明，不再露出空表头。空态与表格用 grid 对切：`ttk.Treeview` 是原生控件，Frame 叠上去会被表头盖住。
  - `_fit_vertical` 把采集视图的预览保底提到约 160px（窗口不够时再降到 110），先压日志高度，避免空态被裁成一条缝。不放大默认窗口，也不隐藏停止 / 暂停等控件。
  - 第三轮（排版与效果）：`theme.py` 增加字体探测与 `tracked()`；当时中文走 Noto Sans SC，拉丁标识走 Xolonium 字距，读数走 Bahnschrift，等宽走 Cascadia Code；主视觉带发丝淡影、柠檬扫光和空态呼吸条。
  - 第四轮（Penumbra / 更静的编辑气质）：按选定的设计方向把外壳从抬头显示感改成静夜编辑气质。石墨底色收成更深的玄黑（`#08080A` / `#141416`），发丝分割改用弱灰，酸柠檬只保留为单一信号。展示与小节标题改走衬线（中文 Noto Serif SC，拉丁 Sitka Display / Georgia），界面正文仍走 Noto Sans SC / 微软雅黑 UI / Segoe UI Variable，等宽仍用 Cascadia Code。不捆绑新字库、不加第三方包。
  - 去掉主视觉扫光、5px 发丝发光、空态呼吸条和顶栏斜纹 / 柠檬色块；拉丁标识不再加字距，也不再用 Xolonium。顶栏改成细线六边形标记，小节标题左侧改成发丝而非柠檬条。主 / 次 / 柔按钮略呈胶囊，但保持桌面工具密度。站点库当前项指示改为 1px 细线。动效仍遵守 `REDUCED_MOTION` 与 `motion.py` 开关。
- **关键决定 / 放弃的方案**：
  - 只进化现有主题，不另起一套配色或把 Web CSS 套件原样搬到 Tk。
  - 不改版本号，变更写入「未发布」并续写当天会话；不重打包、不改内核或配置契约，也不丢弃此前工作区里与本轮无关的本地改动。
  - 不引入第三方依赖；这一轮不向仓库添加字体文件，只用本机已装的字体（第六轮因用户新增字体要求而例外，见下）。
  - 第一轮的字号 / 代币 / 标题栏还不够像一次视觉升级；第二轮把工作区当成主视觉同级来排；第三轮的抬头显示字体与扫光与本轮选定的「更静」方向冲突，已收掉，而不是叠在上面。
  - 放弃用 Frame 覆盖空表格的空态方案（Windows 上会裁字、露出色条）。
  - 不在 Tk 上模拟 CSS 模糊、半透明玻璃或额外霓虹（青 / 品红）。柠檬只作信号，不作身份铺色。
- **验证**：compileall、ruff 通过；预览 26 项与界面相关 165 项离线测试通过；`launcher_gui.py --smoke` 退出码 0；已重拍 `docs/gui.png`，另存 `.screenshots/ui-penumbra-2026-11-29.png`（未覆盖前三张过程截图）。
- **未决 / 下次入口**：
  - ttk 输入框仍然无法圆角。
  - 命令面板为保持紧凑，仍用比其他对话框更窄的内边距。
  - 站点库、编辑器、设置、定时任务、一键抓等常用窗跟主题字体与表面走，没有再单独做营销站式排版。
  - 全量测试里若先跑界面再跑带线程的 fetcher 用例，可能在进程收尾时触发 `Tcl_AsyncDelete`；该用例单独跑通过。
- **第五轮（布局：Railway 画布 + Resend 指标，未升版）**
  - **目标**：用户说「是设计界面，不是风格」，又从四个高级设计参考里选了 1（Railway 项目画布）和 4（Resend 指标页）。这一轮改的是信息架构和布局，不换 Penumbra 的配色与字体。
  - **做了什么**：
    - 新增 `ui/panels/monitor.py`（`MonitorMixin`）：三张大号状态卡 + 整宽 Canvas 趋势图（条数 / 耗时切换、悬停看单轮）。读数绑定已有的 `metric_vars` 与派生指标。空闲时退回上一轮；去重数不在历史里，就显示「—」，不编造。趋势优先只读内核 `history.read_history()`（只取 kind=run，近 20 轮），读不到再退回界面自己的 `_history`。
    - 新增 `ui/panels/pipeline.py`（`PipelineMixin`）：点阵 Canvas 加四张圆角卡片和折线连接。宽画布一排错落，窄画布 2×2 蛇形。卡片状态复用原 `_set_hero_flow(stage, state)` 的语义，`crawl.py` 的调用点不用改。点卡片调 `_open_editor(focus=分区标题)`；没选站点时打开站点库。按下后移动超过 5px 算拖动，不触发打开；双击空白处复位。偏移只存在内存里，不写 settings，配置契约不变。
    - 右侧抽屉：原右栏的「本次运行 / 最近运行 / 登录态」三张卡原样搬进「本次 / 活动」分页。日志卡全局只有一份，靠 `grid(in_=…)` 在日志视图和抽屉之间换宿主，并 `lift()` 抬起叠放顺序。`_set_right_visible` / `_toggle_right_panel` 改为开合抽屉，旧的命令面板项与页脚链接都还在。
    - `app.py`：`_build_hero` 换成 `_build_page_head`。状态胶囊（`status_box` / `status_pulse` / `hero_context_var`）保留，`_set_status` 的过渡不变。去掉主视觉画布、读数和流程条绘制，以及 `_build_right`。`_apply_view` 改成 7 行、5 个视图。`_fit_vertical` 只在日志视图管日志保底高度；采集视图仍在矮窗口收起阶段轨。`Ctrl+F` 在抽屉日志可见时就地聚焦，否则跳到日志视图。
    - `editor.py`：`SiteEditor` 加了可选参数 `focus`，按 `_card` 标题记录分区，打开后滚到该分区；不传时行为不变。
    - `widgets.py`：导航新增「流水线」（`nodes` 图标），去掉编号、高度 72→64；`AppHeader.SECTIONS` 加 `flow`。`theme.py` 新增 `FONT_PAGE_TITLE` / `FONT_METRIC` / `TREND_FILL` / `FLOW_DOT`，冷钢灰变体同步。
    - `tools/capture_ui.py`：加 `--view`、`--drawer` 和 `--with-settings`。`--with-settings` 只读借用站点与历史，不写回、不启动 API、不检查更新。
  - **关键决定 / 放弃的方案**：
    - 流水线放在独立视图（导航第二项），没有塞进首页下半屏：首页保持指标页的留白，画布需要整块高度才像画布。
    - 快捷键不重排：`Ctrl+1–4` 仍是采集 / 站点 / 日志 / 结果，流水线用新的 `Ctrl+5`，页首因此出现过「流水线 · 05」，第六轮已去掉页首与导航序号。
    - 不做无限缩放、连线编辑或节点增删；卡片位置第五轮没做记忆，第六轮改为按站点保存。
    - 首页不再同时摆日志和结果预览，它们各有视图，日志也在抽屉里。原日志 / 预览之间的拖动分隔条随之不再显示（`_log_height` 仍会保存）；第六轮在「结果」视图恢复。
    - 不新增内核接口：趋势只读已有的运行历史文件，状态卡只读已有指标。
  - **验证**：compileall、ruff 通过；界面相关 14 个模块 171 项通过（`test_app_settings` 新增 `OverviewPipelineLayoutTest` 6 项：视图与单一日志卡宿主、抽屉开合与分页、阶段状态与点卡打开编辑器、拖动不误开、状态卡回退上一轮与趋势汇总、纵轴取整）；全量 685 项通过，这次 fetcher 用例没有复现 WinError 10053 抖动；`launcher_gui.py --smoke` 退出码 0。用临时目录跑了一轮离线示例：阶段 0→1→2 推进，计数实时更新，切视图、切抽屉分页、开合抽屉都没有回调异常。截图：`.screenshots/ui-monitor-2026-11-29.png`、`.screenshots/ui-pipeline-2026-11-29.png`，`docs/gui.png` 换成监控首页。
  - **未决 / 下次入口**：
    - 当时列的三项（趋势图偏扁、抽屉日志栏偏挤、卡片位置不记忆）已在第六轮解决。
    - `theme.py` 里的 `HERO_BG` / `HERO_IMAGE` 与 `assets/theme/hero-blur.png` 暂时保留未用，方便回退或给启动画面复用。

- **第六轮（打磨 + 流浪地球式字体，未升版）**
  - **目标**：用户认可「Resend 监控首页 + Railway 流水线画布」方向，让继续优化；随后追加「字体可以改成流浪地球那样的风格」。要解决第五轮自己列的毛糙点，再统一做一遍视觉整理，并把字体换成电影界面式的工业科幻感。
  - **做了什么**：
    - 首页：`cards.py` 收紧任务卡内边距，智能搜索标签与输入同行，示例文字挪进提示行；`monitor.py` 收紧状态卡、缩小大号读数、趋势画布请求高度降到 96 让它随窗口伸缩，纵轴 3 条刻度并取整；空格子给原因（`_monitor_empty_caption`），去重没有来源就写去重键，不编数。
    - 流水线：`pipeline.py` 重写。布局 `_pipe_layout`（宽则一排居中、窄则 2×2），卡片三行说明（`_pipe_details`），文字按像素宽度截断（`_fit_text`，不再按字符数估），正交折线加箭头（`_pipe_route` / `_draw_pipe_link`），运行中虚线 `dashoffset` 流动（`root.after(90)`，遵守 `REDUCED_MOTION`、最小化与非流水线视图时暂停），卡片下方「本次运行」计数带，没跑时回退上一轮读数。
    - 位置记忆：`Settings.pipeline_layout`（站点键 → 8 个比例）存进界面本地的 `settings.json`，`_clean_layout` 丢弃坏数据；拖动比例夹在 ±1 内；工具栏「复位布局」与双击空白处复位。`sites.yaml` 与内核不动。
    - 抽屉：日志头拆成 `_log_head_row1` + `_log_filters`，抽屉里筛选与搜索另起一行（`_set_log_compact`），`_fit_drawer` 让抽屉宽度在 380–440 随窗口走。
    - 分隔条：「结果」视图恢复日志在上、分隔条、预览在下（`_place_log_card` 按视图决定日志卡宿主，`_fit_vertical` 管 log / result 两个视图）。「日志」视图仍只有日志。
    - 序号：页首和导航都不再带序号（`AppHeader.SECTIONS` 的代码置空）。
    - 字体：`theme.py` 新增 `BUNDLED_FONTS`、`load_bundled_fonts()`（`AddFontResourceExW` + `FR_PRIVATE`）、`HEITI` / `TECH_WIDE` / `TECH` 与 `_wide()`。`assets/fonts/` 放 Michroma Regular 与 Chakra Petch SemiBold（均为 SIL OFL，附 `OFL-*.txt` 与 `NOTICE.md`；已有的 `assets;assets` 打包规则会带上）。页面标题 / 小节 / 品牌 / 启动画面标题改 Noto Sans SC Bold；`FONT_KICKER`、`FONT_NUMBER`、`FONT_METRIC`、`FONT_GIANT` 走 Michroma，`FONT_DATA` 走 Chakra Petch SemiBold；`FONT_SUBTITLE` 回到正文无衬线。
    - `tools/capture_ui.py` 增加 `--demo-run SECONDS`：用临时目录跑离线示例并在运行中截图，不碰项目的 `data/`。
  - **关键决定 / 放弃的方案**：
    - 字体选 Michroma 做加宽方正的展示面：电影里的屏幕字更接近 Eurostile / Microgramma，Michroma 是同一路的开源近似；它没有中文，所以中文标题单独走粗黑体。Orbitron / Saira 在 Google Fonts 上只有可变字体，GDI 对可变字体的字重支持不稳，放弃。小读数用静态的 Chakra Petch SemiBold。
    - 字体随包而不是要求安装：PLAN 上没有这些字体，打包版也不能假设用户装过；只用 FR_PRIVATE，不写注册表、不要管理员权限，缺文件时按 Bahnschrift / Segoe UI 回退，`_wide()` 按回退字体补偿字号。这是第四轮「不向仓库添加字体文件」的明确例外，由用户新增要求触发。
    - 不做拖拽后的自动吸附或对齐线，位置就是比例偏移。
    - 趋势图没有加错误点或末值标签，避免首页信息过密。
  - **验证**：compileall、ruff 通过；界面相关 14 个模块 175 项通过；全量 693 项通过；`launcher_gui.py --smoke` 退出码 0；离线示例实跑一轮无回调异常。截图见 `.screenshots/ui-*-v2-2026-11-29.png`，`docs/gui.png` 换成新首页。
  - **未决 / 下次入口**：
    - 随包字体只在 Windows 上载入；打包版（PyInstaller）里的 `assets/fonts` 路径按代码推断（`sys._MEIPASS` 与 exe 旁），这次没有重新打包实测。
    - Tk 的字重只有 normal / bold，中文「黑体」靠 bold；若要更粗的 Black 字重，需要再随包一个静态 Noto Sans SC Black。
    - 趋势图只在有 `run-history.jsonl` 时才有内容，新装机器首页会显示空态说明。
    - 第五轮的未决项（趋势图太扁、抽屉工具栏挤、位置不记忆）已在本轮解决。

- **第七轮（动效强度 + 背景装饰，未升版）**
  - **目标**：用户在 v2 之后要「动态效果，要在设置可选」，并且「让背景不这么单调」。要求仍然是：Tk Canvas、不加包、不碰内核与 `sites.yaml`、系统减少动画优先。
  - **做了什么**：
    - 偏好：`settings.py` 加 `EFFECT_LEVELS`（off / simple / rich）与 `BACKGROUND_STYLES`（plain / grid / orbit），`Settings.effects`（默认 simple）与 `Settings.background`（默认 grid）；坏值回默认，旧文件没有这两个字段时用默认。`settings_dialog.py` 新增「动效强度」「背景」两行，原来的「动效」改名「系统动画」（仍是跟随系统 / 始终开启 / 关闭，下次启动生效），新两项保存后立即套用（`_apply_look_preferences`）。
    - 动效：新增 `ui/effects.py`。`level()` 在 `motion.REDUCED_MOTION` 为真时一律返回 off；`NumberTicker`（状态卡数字滚动）、`fade_label`（文字前景色从底色补到目标色，当作淡入）、`scramble`（rich 页标识解码）、`bind_card_glow`（卡片悬停描边，simple 提亮、rich 渐变成暗柠檬）、`FrameGate`（补间限帧）。趋势图 `_start_trend_intro` 按进度裁剪折线与面积（`_clip_progress`，线头按比例插值）。流水线 rich：运行中卡片 `pipe_pulse` 描边与底色随慢波呼吸，悬停时卡片上移 2px 并垫一圈光晕；抽屉展开时宽度补间滑入。
    - 背景：新增 `ui/backdrop.py` 的 `BackdropCanvas`。Frame 不能透明，所以把窗口底板 / 主区 / 标题带 / 工作区这几层容器换成同色 Canvas，子控件照常 pack / grid；`card()` 暴露 `set_border` 供悬停光晕使用。点阵相对顶层窗口对齐，各层画出来是同一张网；标题带与工作区之间有一条带刻度的分隔线，运行中扫光沿它走；`shell` 层在主区周围画 HUD 角标与刻度尺。流水线画布的点阵改用同一个函数，并加了角标、底部光带 / 行星弧。
    - 环境动画：`app._fx_tick` 约 10fps，只在「rich + 非纯色 + 未最小化」时存在，驱动卫星与扫光；最小化时 `_on_window_unmap` 停掉、还原时恢复。
    - `tools/capture_ui.py`：新增 `--effects`、`--background`（只对本次截图生效，不写回设置）和 `--settings-dialog`（截设置窗口）。
  - **关键决定 / 放弃的方案**：
    - Tk 没有透明度，也不能真正「淡入」一个 Frame：淡入只对文字做（前景色补间），卡片整体仍用第五轮的入场描边。因此没有做整页内容的淡入 / 滑动切换。
    - 渐变和光晕用同心实心椭圆逐级调色，不模拟模糊；色阶只比底色亮一两档，保证正文对比度不变。
    - 不做全窗口背景图：大面积被卡片盖住，既费内存也看不见；装饰集中在标题带、页边距、卡片缝隙和流水线画布这些真的露出来的地方。
    - 数字滚动只处理整数；耗时、吞吐这类带单位的读数直接写入，避免跳字。
    - 测试里不用 `root.update()` 驱动补间：Tcl 的 `after` 队列是线程级的，前一个测试销毁的窗口留下的定时器会在这里触发 `invalid command name` 噪声；改成把 `perf_counter` 拨快后直接调 `_tick()`。
  - **验证**：compileall、ruff 通过；界面相关 14 个模块 188 项通过；全量 702 项通过（连跑两次）；`launcher_gui.py --smoke` 退出码 0；离线示例实跑无回调异常；空闲 6 秒三档 CPU 占用都在 0.1% 以下。
  - **未决 / 下次入口**：
    - 首页被卡片铺满，背景只在标题带、页边距和 16px 的卡片缝隙里露出来；想要更大的背景面积，需要缩小卡片或加留白，这一轮不动布局。
    - 页面整体的切换动画仍只有「标题淡入 + 卡片入场描边」，没有真正的内容滑动。
    - rich 的卫星动画在 Windows 默认 15.6ms 计时器精度下是 10fps，足够缓行，但不是丝滑。
    - 没有在打包版 exe 里实测；动效与背景都只依赖 Tk，没有新增资源文件。

### 2026-11-29 · 界面动效调度优化（未升版）

- **目标**：减少近期界面动效增加的定时回调和重复读数更新。
- **做法**：`Tween` 接受帧间隔，到结束时补最后一帧。数字滚动、趋势图和页面动效直接按各自的间隔调度。监控数字重复收到相同目标时复用当前补间，只在显示值变化时写入。
- **验证**：模拟时钟下，560 ms 的数字动画由 70 次定时回调降至 19 次，820 ms 的趋势线动画由 103 次降至 32 次。两者都在指定时长到达结束值。`tools/check.ps1` 的编译、Ruff 和 703 个测试通过。隔离目录执行 `build_exe.ps1` 成功，成品 `--cli --version` 输出 `1.38.5`，`--smoke` 退出码为 0。

### 2026-12-03 · Excel 导出按行暂存并保护已有工作簿

- 大批量导出时，采集管线原先一直保留所有行，写工作表时还会再复制一遍。现在每条数据只编码一次，同时更新列宽。行数据超过 256 KiB 后转入临时文件，结束时分块写入 ZIP。
- 临时工作簿与目标文件放在同一目录，ZIP 关闭成功后才替换目标。回归测试覆盖工作簿打包失败、其他输出初始化失败、暂存失败后继续写 JSONL，以及行数据释放和工作表格式。
- 本机用两列、2 万行、每条正文 512 个字符的样本运行仅导出 XLSX 的采集管线。Python 跟踪到的峰值分配从 14.55 MiB 降至 0.41 MiB。计量包括采集管线初始化、逐条写入和关闭，重新打开工作簿后核对了行数。
- 当前开发工作区通过编译、Ruff 和 708 项离线测试。命令行用本地示例运行 `--format all`，逐行比对了 Excel、CSV、JSONL 和 SQLite 的 5 条结果。

### 2026-12-07 · 抽取抓取编排并加上架构契约（未升版）

- **目标**：按 `docs/架构优化方案.md` 降低「改一处抓取流程要同时改命令行和界面」的成本，行为保持不变，不升版本。
- **做了什么**：
  - 新增 `crawler/runner.py`（`CrawlRequest` / `CrawlRunner` / `RunEvents` / `RunResult`）。命令行 `run` 和界面工作线程都改为调用它。页数、间隔、抖动、临时 sitemap / 正文提取用 `dataclasses.replace` 作用在副本上。
  - 开发依赖增加 `import-linter`。`.importlinter` 禁止 `crawler.*` 引用 `crawler.ui`，只放行 `crawler.gui`。`tools/check.ps1` 与 CI 都会跑。
  - 在不认识 `<?>` 的 Tk 上，帮助键改绑 `<question>`，否则主窗口在快捷键绑定时直接退出，界面测试也起不来。
- **关键决定 / 放弃的方案**：
  - 先做方案里的 P0 和 P1。P2（把 `cli.py` 拆成包）收益低于 P1，搬家容易让 `--help` 文本漂移，留到编排稳定之后。
  - P3（用控制器替换界面 mixin）需要整份手测清单，一次改动面太大，本轮只把抓取编排从 mixin 里拿走，mixin 仍负责控件和参数。
  - P4（输出格式注册表、拆 `config.py`）按方案自己的 Rule of Three 暂缓：还没有第三个同类实现。
  - 本地 API 和计划任务继续起命令行子进程，不直接调服务层。方案里也建议先保持隔离。
  - `retry` / `refresh` 仍会临时改 `site.delay`。它们不在两套重复编排里，本轮不动。
  - dry-run 仍然不建 Pipeline，重复条会计入「写入」。这是原来的命令行计数，没有顺手改。
  - 界面的「完成」消息改在输出文件关闭之后发出，和命令行打印摘要的顺序对齐，避免 Windows 上文件还开着就被打开。
  - 不升版本。README 徽章上的测试数从过时的 679 改成当前的 719（本轮之前 DEVLOG 已记到 708）。
- **验证**：`compileall`、ruff、import-linter 通过。全量 719 项离线测试通过。往 `crawler/parser.py` 加一行 `from .ui.theme import BG` 后契约变为 BROKEN，已撤回该行。本环境不是 Windows，没有跑 `build_exe.ps1`。
- **未决 / 下次入口**：P2 CLI 拆包、P3 界面组合化、P4 注册表。见 `docs/架构优化方案.md`。

### 2026-12-07 · 离线站点包（未升版）

- **目标**：让同学只导入一个 zip 就能离线复现一次抓取，不访问原网站。
- **做了什么**：
  - 新增 `crawler/site_pack.py`。zip 里是 `site.yaml`（模板，或只含一个站点的配置）、`fixtures/` 下的 HTML / JSON、`README.md`。导出复用 `site_to_template`，导入复用 `install_template` 与 `save_user_template`。
  - 站点可选 `fixtures` 目录。`Fetcher` 在发请求前按 URL 路径读这个目录；缺文件直接失败，不回落到网络。起始地址写成 `http://pack.invalid/...`，这个域名不会被连接。
  - 命令行是 `templates import-pack` / `export-pack`。界面在模板市场底部加了两个按钮，没有新窗口。
  - 示例包 `examples/packs/quotes-offline.zip` 使用原来的名言 HTML 样本（两页列表 + 三份详情）。
- **关键决定 / 放弃的方案**：
  - 不另做一套插件或商店。包就是模板加上样本文件。
  - 不在导入后起本地 HTTP 服务。相对链接用 `urljoin` 落在 `pack.invalid` 上，再映射回样本文件，翻页和详情都走同一条抓取链路。
  - 导出时把间隔、抖动、重试改成 0 并关闭 robots，避免离线回放还去访问原站。只改打进 zip 的那份配置。
  - 不升版本。
- **验证**：compileall、ruff、import-linter 通过。全量 731 项离线测试通过。示例包导入后在禁止 `Session.get` / `Session.post` 的情况下写入 3 条，爱因斯坦出生日期为 March 14, 1879。本环境不是 Windows，没有打包 exe。
- **未决 / 下次入口**：样本只覆盖包里有的地址；要翻的下一页如果不在 `fixtures/` 里会失败，而不是改去访问原站。

### 2026-12-11 · 抓取编排、离线站点包与分享存档合流

- **目标**：合用一套 `CrawlRunner`，保留多查询和运行参数隔离，接入可离线复现的站点包。
- **实现**：多查询共用请求会话、输出、失败清单和条数上限。取消或出现页面错误时保留已有的快照基线。运行期参数与临时 LLM 抽取字段只作用于本次请求。
- **站点包与存档**：保留模板市场和命令行入口；回放样本时停用模型调用。标准包过滤 `.env` / `.env.*` 并携带名言示例 ZIP 和 `.env.example`，本机全量快照保留私有配置。
- **验证**：compileall、ruff、两条 import-linter 契约与 819 项离线测试。版本号仍为 `1.38.5`。

### 2026-12-11 · 采集诊断与历史首屏对照

- **目标**：给「本轮写入 0 条」补上可追溯原因，保留对仍有条目但已经漏字段的检测。
- **实现**：`Spider` 在去重、详情补字段和 AI 前记录原始列表行。`CrawlRunner` 对照相同站点、选择器、入口、原始查询和运行变量的非空首屏。字段比较需两次各有至少 5 条，填充率从至少 80% 降到至多 40% 时给出提示。
- **数据**：每个输出前缀旁的诊断库最多保留 64 组样本摘要。取消、失败、检测到退化和 dry-run 保留原基线。界面复用选择器检查入口，CLI 摘要展示匹配、写入和重复条数。
- **验证覆盖**：HTML、JSON、空结果、去重后的字段退化、规则与查询隔离、失败和 dry-run、界面检查入口。版本号仍为 `1.38.5`。

### 2026-12-12 · 采集工作台和站点历史

- **布局**：简单模式用两列展示任务和快捷入口。详细模式与运行中使用整行。写入后显示结果入口，失败和选择器异常复用日志诊断数据，首页同步显示。
- **历史**：指标和最近一次界面参数绑定所选站点。趋势在历史缓存中过滤站点后取最后 20 轮，允许单独切到全站，切站取消异步读数并清除旧诊断。
- **试跑**：截图使用临时数据目录和项目素材。缺少素材时停止，不回退到在线站点。简单模式试跑单独传入 3 条上限，跳过用户的网络覆盖。
- **验证**：覆盖跨站切换、控制按钮、诊断跳转、离线素材缺失与试跑上限。检查 1040×820 和 1280×870 窗口。未升版本。
- **后续**：在结果预览里按字段查看缺失样本，再从问题字段进入规则编辑和离线复测。

### 2026-12-12 · 质量中心与单项规则修复

- **取样**：界面通过 CrawlRequest.review_quality 显式开启。只对首次查询的首屏保留 200 行内的统计和每字段最多 3 个缺失、取值摘要。HTML 最多保留 200 万字符于内存。写入侧复用 Pipeline.quality，旧 JSON 和诊断库不增加正文或样本。
- **界面**：首页、结果页与诊断条进入质量中心，按填充率排列，支持选字段查看样本与基线。结果预览增加缺失筛选，沿用原导出语义。小窗口优先显示回放结果和保存按钮。
- **修复**：AI 仅在用户确认后处理标签、类名、目标字段名。允许手动候选。原规则与候选使用同一份 HTML 重新提取，拒绝无改善或破坏旧值的字段替换。单容器零命中时允许单独修复容器。保存时再回放并核对站点版本，只替换 YAML 目标标量，同目录临时校验后原子替换。
- **验证**：离线样本覆盖去重、首屏与输出口径、AI 消息、错误候选、配置并发修改、简单与映射字段、容器修复、过滤和取消。临时站点模拟 8 条全重复、作者全部缺失，模拟模型建议通过回放后确认保存，再次采集填充 8/8。没有调用真实模型。
- **未决**：首屏回放不能证明所有分页都适用，后续可扩展为站点包多页对照。版本仍为 1.38.5。

### 2026-12-12 · 采集助手、处理流程与界面统一

- 新增 collection_plan 和 AssistantDialog。站点限于本机配置，数量和格式由本地规则约束。可选模型只建议站点和关键词，编辑后清空旧方案。通过队列返回样本，销毁对话框时发出停止信号。
- 试跑复用 CrawlRunner 的 dry_run，使用首入口副本、单页或单目标网址上限和最多 3 条限制，禁用缓存、下载与增强。正式执行前回填详细模式，离线示例排除全局网络覆盖。
- 新增 ProcessMap 作为默认流水线视图。处理步骤与实际采集指标分开，保留规则画布布局。站点库、日志、设置共享可键盘操作的选项，卡片映射时提升圆角图层。
- 验证覆盖本地 HTTP 样本、参数隔离、模型输出与站点白名单、Sitemap 上限、日志与站点筛选、方案失效、设置分组和流程切换。检查 780×570 助手、1040×820 与 1280×880 主窗口。未调用线上模型，版本仍为 1.38.5。

### 2026-12-12 · 网址生成规则与启动动效

- 新增 url_plan，在同一份响应上运行列表检测和正式解析，按目标字段命中数与覆盖率挑选规则。首屏仅预览，生成的临时站点在用户确认后进入当前会话。输出前缀按入口及列表规则摘要隔离，避免不同列混写。
- quick_site 复用配置解析。助手与一键抓共用网址站点构造与首屏请求。AI 沿用结构化建议接口，只发送需求文字与标签、受限类名，不采用模型返回的翻页地址、请求配置或输出位置。
- 启动场景使用 Tk 等距投影高度场、轮廓扫描与淡入。运行 tools/capture_startup.py 可重新导出 assets/startup.png，构建时 PyInstaller 直接使用该首帧。此工具复用开发环境截图依赖，不增加运行依赖。
- 离线验证覆盖多列表、字段缺失、单次首屏请求、页数收缩、同源检查、试跑、回填、模拟模型、启动跳过及关闭清理。实际外网和在线模型不在离线测试范围。下一步可考虑多页验证后再保存规则。版本保持 1.38.5。

### 2026-12-12 · 启动图与工作台配色

- 保留 760×412 的首帧和原转场时长。Tk 启动图先计算 49 条切片的平面坐标和高度，再按绝对进度调整投影。地形抬升结束后停止更新轮廓坐标，保留扫线、峰顶定位和斜带反光。开发工具重新导出 PyInstaller 首帧。
- orbital 主题保留配置键，调整为中性石墨和亮黄，统一启动图与顶栏的斜切标记。圆角遮罩覆盖外描边，主按钮复用点击补间绘制扫光。按钮动画按 effects.enabled() 读取应用偏好和系统动效设置。
- 增加 Tk 测试，检查进度越界和回放、画布图元复用、扫光层级与关闭动效。采集链路和外部配置契约不变，版本保持 1.38.5。
- 复跑时发现本地检查未按包发现测试，遗漏 tests/__init__.py 的 Tk 回收逻辑，后续工作线程触发 Tcl_AsyncDelete。将 tools/check.ps1 的发现参数与 CI 对齐，界面测试结束时先取消本窗口的延时任务。

### 条目模板

```
### YYYY-MM-DD · 一句话主题

- 目标：
- 做了什么：
- 关键决定 / 放弃的方案：
- 验证（测试、实拍、冒烟）：
- 未决 / 下次入口：
```
