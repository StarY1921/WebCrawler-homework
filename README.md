# 配置化网页爬虫

[![Version](https://img.shields.io/badge/version-1.38.5-D9F24B)](https://github.com/StarY1921/WebCrawler-homework)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Tests](https://img.shields.io/badge/tests-827-brightgreen)](tests)
[![Platform](https://img.shields.io/badge/platform-Windows-0078D4?logo=windows)](https://www.microsoft.com/windows)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

用 YAML 描述站点，代码负责抓取、解析、翻页、去重和落盘。换一个网站通常只需要改配置，不用改代码。

- 两种用法：双击 `WebCrawler.exe` 用图形界面；同一个 exe 加 `--cli` 走命令行，源码运行时用 `python -m crawler`
- 两种界面模式：默认「简单模式」只留站点 + 关键词 + 开始，适合直接抓取；也可以在「智能搜索」里写一句话（如「B站 猫」「帮我在 B 站搜一下猫的视频」），回车自动选站点、填关键词并开始。点任务卡右上角切到「详细模式」，可调页数、条数、间隔、详情并发、输出格式并查看阶段轨，选择会记住
- 界面采用石墨底色和柠檬色强调，采集首页展示任务、快捷入口、写入量、失败数、去重数和运行趋势。点「采集助手」可从一句话生成方案并预览样本。流水线默认展示六个处理环节，切到「规则布局」可编辑原有的四张规则卡，拖动位置按站点保留。站点库支持搜索和分类，设置窗口按功能分组。
- 交互反馈：默认主题的主按钮使用亮黄底，点击后由一道斜光从文字下层扫过，普通按钮改用纸白描边；只有真正可操作的卡片 / 行 / 按钮才做悬停与按下反馈，静态面板不再给出“点了会打开”的假示能性。运行中任务卡折叠参数区，换成站点、阶段、条数与耗时的紧凑状态带，日志和结果获得更多空间；页面级失败不弹模态，而是展开一条诊断条，列出失败阶段、URL、原因，并提供“打开失败页 / 重跑本轮 / 收起”。复制日志、导出、保存设置、队列完成等轻量结果用右下角 Toast 滑入提示
- 间距与字阶：页面 24 / 卡片内 12–16 / 区块 8–12 / 行内 8；字号收敛为 5 级（30 / 18 / 12 / 11 / 10），正文与辅助信息提升到 11pt，只有窄体代码标签保留 10pt，标题和主读数用大字号
- 界面可切换两套石墨主题（石墨亮黄 / 冷钢灰）、90%–125% 字号缩放与常规 / 加粗字重（后两项重启生效），以及动效强度（关闭 / 简洁 / 丰富，默认简洁）与背景（纯色 / 点阵 / 星轨，默认点阵），后两项保存后立即生效；系统开了「减少动画」时所有动效强制关闭；Ctrl+K 打开命令面板（开始 / 停止 / 暂停 / 检查选择器 / 切换视图 / 设置等），Ctrl+1–4 切换采集 / 站点 / 日志 / 结果视图，Ctrl+5 打开流水线画布，Ctrl+F 聚焦日志搜索、Ctrl+O 打开输出、Ctrl+, 打开设置，按 ? 查看快捷键帮助；输入框里的 Esc 只清空输入，不会误停抓取。日志支持级别筛选、关键字搜索、暂停跟随与导出；预览列宽按可用宽度自适应、手动拖动后会记住。站点摘要改成任务卡里的三枚 chip；原右侧栏的「本次运行」明细、「最近运行」（最近 3 轮，可直达输出目录）与「登录态」收进流水线右侧抽屉的「本次 / 活动」分页，首次运行前「本次」显示上一轮摘要与三步引导；窗口窄于 1240px 时抽屉自动收起，可用页脚「显示抽屉」或画布右上角「展开抽屉」重新打开；窗口较矮时收起任务卡阶段轨，把高度让给趋势图
- 静态页：`requests` + `BeautifulSoup`
- JS 渲染页：可选系统 Edge / Chrome（DevTools 协议，不打包浏览器、不下载 Chromium；只有配置了 `render: true` 才启动）
- 输出：CSV（Excel 友好，带 BOM）+ JSONL（保留列表结构）+ Excel `.xlsx`（表头加粗、冻结首行、自动筛选）+ SQLite / MySQL（可跨次去重）
- 界面内置：从网址自动识别列表结构、浏览器里点选元素生成选择器、站点表单编辑、选择器检查（后台线程，不卡界面）、站点字段结构化表（复选框字段，双击任意行即可点选新选择器）、结果预览（点表头排序 / 关键字筛选 / 双击详情 / 导出 Excel 或 CSV）、站点库（资源卡片网格，整卡可点即可切换站点）、批量队列、最近运行历史（可重跑 / 打开输出）、运行仪表盘（页面耗时条码 / 运行构成 / 吞吐 / 错误率 / 输出体积）、阶段轨与失败诊断条、原理·代码导读（左侧索引栏进入，8 章内置讲解配中文逐行注释的源码节选，支持复制代码、上一章 / 下一章与 `Ctrl+↑` / `Ctrl+↓` 切换，可跑内置示例、源码环境打开对应文件）
- 自带：限速、随机抖动、重试、robots.txt、编码探测、增量落盘、按字段去重
- 关键词搜索：`start_urls` 写 `{keyword}` / `{page}` 即可按关键词翻页抓搜索结果；界面自动出现关键词输入行，命令行用 `--keyword`。字段规则支持 `template` 派生标准网址。内置 B站搜索、B站热门排行榜、综合热门、视频详情（BV 号）、相关推荐、GitHub 仓库搜索、Stack Overflow 搜索等公开接口预设，`run bilibili_search --keyword 猫 --max-pages 2` 直接得到带视频网址的 CSV
- JSON 游标翻页：站点配置 `cursor: {path, start, end_path}` + `{cursor}` 占位符，从响应里取下一页游标；游标为空 / 0 / `is_end` / 不前进时自动停止
- 列表多容器：`list.containers: [主列表, 置顶/推荐位]` 按顺序合并，同一个节点 / 同一条数据自动去重；B 站评论主接口已把 `data.top_replies` 一并纳入
- POST / JSON 请求：`request: {method: POST, json: {...}}` 或 `form:`，请求体里的 `{keyword}` / `{page}` / `{cursor}` 与站点变量会按页填入；302 自动退化为 GET，307 / 308 保留方法与请求体
- 变更告警：每轮把看到的条目写进 `<输出前缀>.snapshot.json`，`--alert-on changed` 只在有新增或内容变化时发 Webhook；`.changes.json` 记录字段级差异
- 选择器自愈：字段可配置 `alternates` 备用选择器，主选择器失效时自动回退，不用等站点改版后手工修
- 页面动作：`render: true` 的站点可以加 `actions` / `detail_actions`，渲染后先点「加载更多」、滚到底、往搜索框里填字、按 Enter，再取 HTML。写法是一行一条：`click "#more" x3 wait 1.2` / `scroll bottom` / `type "#kw" 猫` / `press Enter` / `wait 1`；找不到元素只记警告、不中断整页，界面站点编辑器的「页面动作」和「详情页动作」两个输入框与 YAML 等价
- 接口识别：浏览器导出的 HAR 文件或 `probe` 捕获的页面 XHR，都能自动分析出「条目数组 + 字段 + 分页参数 + 请求头 / POST 体」，一键生成 JSON 站点配置；界面站点编辑器也加了「识别接口（XHR）」按钮
- XPath 选择器：字段与容器都支持 `xpath:` 前缀（如 `xpath://div[@class='item']`），CSS 选不到的结构可以换 XPath；渲染时还能可选合并同源 iframe 与 Shadow DOM 内容
- 附件下载：站点配置 `download` 后，条目里的 PDF / 图片 / 附件按命名模板存到本地目录，支持大小上下限、同名去重、覆盖开关、并发下载与断点续传
- 抗封禁加固：`header_preset`（chrome / api / mobile 请求头）、`strict_delay`（同域名全局排队，并发不叠加速率）、`max_consecutive_errors`（连续失败熔断，避免空转）
- 任务巡检：定时任务类型新增「任务巡检」，每天检查运行历史与系统计划任务，异常时发 Webhook；`tasks --create-task --webhook ...` 一条命令注册
- 实验功能（1.38.0）：字段选择器支持 `jsonld:` / `meta:` / `microdata:` 结构化数据；站点可配 `sitemap` 把它列出的每个网址当一页抓；`extract` 给每条数据补 `_text`（正文）与 `_markdown` 两列，适合喂大模型。命令行临时试：`--sitemap URL`、`--extract`
- CI：GitHub Actions 在 Windows 上跑 ruff + import-linter + 827 个测试 + 模板校验；打 `v*` tag 自动打包 exe 并发 Release；Actions 页可手动「Run workflow」，同一分支的新推送会自动取消上一轮
- 站点模板市场：内置 8 个可直接运行的模板（练习站 / 搜索 / 视频 / 新闻），界面「站点库 → 模板市场」一键添加，也能把现有站点导出成模板或从文件 / URL 导入
- 离线站点包：把站点配置、HTML / JSON 样本和一段说明打成一个 zip。同学导入后直接抓取，读的是包里的样本，不访问原网站。仓库自带 `examples/packs/quotes-offline.zip`
- 登录接管：自动登录遇到验证码 / 短信 / 扫码时，账号窗口点「人工接管」（或 `accounts login <站点> <账号> --takeover`）打开可见浏览器，由本人完成后把这份账号的 Cookie 加密存下来；不识别、不绕过验证码
- 运行历史与任务健康：每轮写一条 `data/run-history.jsonl`；`tasks` 命令或界面「定时任务 → 任务健康」看上次运行、条数、失败与超期，可核对 Windows 计划任务是否还在；`tasks --webhook` 可在有异常时发告警，适合每日巡检
- 运行历史窗口：「最近运行 → 全部」看命令行 / 界面 / 计划任务 / API 的每一轮，卡片上另有一行近 7 天轮数、条数与失败汇总
- 本地 API：`crawler api` 启动只监听 127.0.0.1 的 HTTP 服务（Bearer 令牌），可查站点 / 任务 / 历史、提交抓取任务并回读任务状态；`/dashboard?token=` 是只读监控页，界面设置里可一键启停与复制令牌
- 变更历史：除最近一轮的 `.changes.json`，每轮追加一条 `.changes.history.jsonl`（最近 100 轮），界面「变更」窗口左侧时间线可逐轮回看
- 配置导入导出：`config export/import` 把 `defaults + sites` 导出成单个 YAML，导入前完整校验，坏配置不落盘；界面「设置 → 站点配置迁移」同款入口
- 字段质量报告：每轮写 `<输出前缀>.quality.json`（各字段填充率），命令行摘要同时给出最低的三个字段
- 静态配置体检：`check-config` 不联网检查全部站点（登录态文件、POST+robots、输出撞车、cursor 缺 `end_path` 等），适合放进 CI
- 站点的 `aliases` 写常用叫法（如 `[b站, bilibili, 哔哩哔哩]`），简单模式的「智能搜索」据此识别一句话里的站点；关键词周围的口语会被自动剥掉
- 网址一键抓：没有现成站点时，在简单模式「智能搜索」右侧点「粘贴网址」，粘贴列表页地址即可自动识别候选；选中一组直接抓，勾选「保存为站点」则写入 `sites.yaml`，下次可直接选
- 一句话建任务：在简单模式「智能搜索」里说「每天9点抓B站猫，失败发飞书」，本地规则解析频率、时间、站点、关键词与告警，弹出预填确认卡；确认后一键创建 Windows 计划任务，也可以选「现在抓一次」
- 可选 DeepSeek 兜底：本地规则认不出站点或关键词时，才把这一句话和站点名称/别名发给 DeepSeek；不上传网页、评论或抓取结果。默认关闭，Key 用 Windows DPAPI 加密保存在本机，每次启动最多调用 200 次
- 省流量：默认开启 HTTP 条件缓存（`<输出前缀>.cache.sqlite`），重复抓取时带上 `If-None-Match` / `If-Modified-Since`，内容没变服务器回 304，正文直接复用本地；命令行 `--no-cache` 可关闭
- B 站匿名访问：首次请求 `api.bilibili.com` 前自动从 `/x/frontend/finger/spi` 获取 `buvid3` / `buvid4` 并注入 Cookie，不再依赖写死的、会过期的 Cookie；遇到 HTTP 412 或 `code=-352/-403/-412/-799` 会刷新匿名 Cookie 并退避重试一次，仍失败就给出「调大 delay / 换无签名接口」的明确提示
- 重复预检查：SQLite / MySQL 里已有唯一键时，在列表阶段就跳过详情页，不再为已抓过的条目发请求；CSV / JSONL 本次运行内的重复列表行同样不抓详情
- 自动去重：设置里默认开启；有 `unique_by` 的站点会自动多存一份 SQLite，跨次运行跳过已抓条目，简单模式同样生效
- 详情页并发：详细模式可选 1–4 路并发（默认 1 = 顺序），列表页仍顺序翻页；每个并发线程各自按间隔请求，robots 的 `Crawl-delay` 全局生效，不会被并发突破。命令行用 `--concurrency N`
- 定时任务：界面里保存站点 + 关键词 + 页数 + 详情并发 + 每天 / 每周 / 每月 / 每 N 小时，注册到 Windows 计划任务；任务会一并保存当前站点的变量与登录态，计划运行时带上 `--var` / `--storage-state`，B站楼中楼和登录站点也能无人值守。关闭程序后仍会运行。失败或没有新数据时可发 Webhook（飞书 / 企业微信 / 自定义），可设默认 Webhook 免去每次粘贴；任务列表支持 Ctrl 多选批量删除
- 可选：代理池按请求轮换、UA 池按请求随机切换（默认关闭，仍受 robots 与限速约束）
- 成品约 23 MB：点选与 JS 渲染直接使用系统 Edge / Chrome 的 DevTools 协议，不再附带 Playwright 与它自带的 Node（旧版这一项约 106 MB）
- 失败重跑：列表页 / 详情页失败都会记进 `<输出前缀>.failures.sqlite3`，之后 `retry` 或界面「重跑失败项」只补这些页；详情页补全后按 `unique_by` 更新原行，列表页只追加新条目、不覆盖已有详情字段；`retry --mysql` 可同时回写 MySQL
- 定时任务类型：除「抓取」外还能建「保活登录态」「补跑失败项」和「任务巡检」任务，计划任务列表会标注类型，避免每天白跑一轮抓取；巡检任务每天检查运行历史与系统计划任务，正常时不打扰、异常时才发 Webhook
- 登录态复用：`login` 命令打开真实浏览器，由人完成登录 / 验证码后保存 `storage_state`；之后 HTTP 抓取与 JS 渲染都自动复用。登录态用 Windows DPAPI 加密落盘，流水线抽屉「活动」页的「登录态」看板可看状态 / 有效期，还能打开 Cookie 明细（默认打码）、一键刷新或清除
- 多账号与保底：一个站点可导入多个 Cookie / 登录态 / 账号密码，运行时按主账号 → 备用账号 → 匿名选择；请求遇到 401 / 403 或跳登录页会切下一个账号重试
- 账号密码自动登录：配置 `login` 选择器后，无验证码的普通表单会自动填表并保存登录态；验证码 / 2FA 一律停下交给人，不破解；需要时可用「人工接管」在可见浏览器里完成后保存
- 账号文件与登录态都用 Windows DPAPI 加密，密码不回显、不进日志；支持 Cookie 头、storage_state、CSV / JSON 批量导入
- 界面：保留石墨亮黄 / 冷钢灰配色，卡片改为圆角面板、按钮改为胶囊形，中文用微软雅黑、数字用 Segoe UI，整体更接近网页仪表盘
- 附带 827 个离线测试，不联网也能验证整条链路

## 文档地图

| 读者 | 文档 | 用途 |
|---|---|---|
| 使用者 | 本 README | 安装、界面、配置、CLI、排错 |
| 维护者 | [docs/维护者手册.md](docs/维护者手册.md) | 架构、扩展、测试、打包发版、交接 |
| 评审 / 对外 | [docs/配置化网页爬虫-技术说明.docx](docs/配置化网页爬虫-技术说明.docx)、[docs/待解决问题清单.docx](docs/待解决问题清单.docx) | 一页纸技术说明、现状与待决项 |
| AI / 自动化 | [AGENTS.md](AGENTS.md)、[DEVLOG.md](DEVLOG.md) | 事实、命令、边界与每轮取舍 |
| 变更记录 | [CHANGELOG.md](CHANGELOG.md) | 面向使用者的逐版结果 |

接手开发先读 `AGENTS.md` 的「接手顺序」；只使用工具则看下面的目录结构即可。

## 目录结构

```
web-crawler/
├── config/sites.yaml          # 站点配置（主要改这里）
├── examples/sites.demo.yaml   # 离线演示配置（需本机静态服务）
├── examples/packs/            # 离线站点包：quotes-offline.zip 可直接导入
├── assets/                    # 随包发布的素材（fonts/ 是两款 OFL 字体与许可证）
│   ├── app.ico / app.png      # 石墨 / 酸柠檬放大镜图标（主题图标的回退副本）
│   ├── mascot.png             # 原创「鲸鱼女仆」吉祥物（可随 MIT 分发）
│   ├── demo/quotes.html       # 离线示例页面（「试跑示例」用，不联网）
│   └── theme/                 # 应用图标、角色主视觉与启动画面素材
├── design/                    # 设计素材（不打包、不进仓库）
│   ├── source/                # 立绘原图（素材生成脚本的输入）
│   └── concepts/              # 早期版式、草图与参考图
├── crawler/
│   ├── config.py              # 配置解析 + 启动时校验
│   ├── fetcher.py             # 请求、重试、限速、robots、编码（渲染转 cdp.py）
│   ├── cdp.py                 # 轻量浏览器驱动：系统 Edge / Chrome 的 DevTools 协议
│   ├── parser.py              # CSS 选择器取值、翻页链接
│   ├── autodetect.py          # 页面结构自动识别（容器 / 字段 / 下一页）
│   ├── smart_search.py        # 一句话识别站点 / 关键词（本地规则）
│   ├── task_intent.py         # 一句话定时任务解析（频率 / 时间 / 告警）
│   ├── spider.py              # 翻页调度、详情页补字段、错误统计
│   ├── runner.py              # 一次抓取的编排（命令行与界面共用）
│   ├── site_pack.py           # 离线站点包：站点配置 + 样本页面 + 说明打成 zip
│   ├── pipeline.py            # 去重 + CSV/JSONL/SQLite/Excel/MySQL 增量写入
│   ├── storage.py             # SQLite 存储（跨次去重）
│   ├── storage_mysql.py       # MySQL 存储（跨次去重）
│   ├── selector_check.py      # 选择器校验（CLI check 与 GUI 共用）
│   ├── alerts.py              # 运行结束 Webhook 告警（飞书 / 企业微信 / 自定义）
│   ├── quality.py             # 字段填充率报告（<输出前缀>.quality.json）
│   ├── snapshot.py            # 变更快照（新增 / 内容变化，供 changed 告警）
│   ├── config_check.py        # 静态配置体检（check-config，不联网）
│   ├── scheduler.py           # Windows 计划任务创建 / 删除 / 查询
│   ├── llm.py                 # DeepSeek 兜底解析（可选，默认关闭）
│   ├── secret_store.py        # API Key 的 DPAPI 加密存储
│   ├── update.py              # 版本清单检查（设置面板 + 启动静默检查）
│   ├── paths.py               # exe / 源码两种运行方式的路径解析
│   ├── cli.py                 # run / list / check / check-config / retry / login / refresh / cookies
│   ├── gui.py                 # 兼容入口：实际实现转出到 crawler/ui/
│   └── ui/                    # 图形界面（Tkinter）
│       ├── theme.py           # 配色、字体、ttk 样式、素材定位
│       ├── widgets.py         # 顶部栏 / 左侧索引栏 / 卡片 / 画布按钮
│       ├── motion.py          # 全局动效规范：时长、曲线、减少动画开关
│       ├── fx.py              # 呼吸灯 / 分段进度 / 页面耗时条码 / 运行构成 / 打字机
│       ├── palette.py         # Ctrl+K 命令面板（筛选 / 键盘导航 / 执行）
│       ├── settings.py        # 窗口与参数持久化（settings.json）
│       ├── common.py          # 数字解析与「打开路径」等共用小工具
│       ├── settings_dialog.py # 应用内设置面板（主题 / 缩放 / 动效 / 网络 / 更新）
│       ├── schedule_dialog.py # 定时任务：每天 / 每周 / 每月 / 每小时 + Webhook
│       ├── task_confirm.py    # 一句话建任务的预填确认卡
│       ├── quick_crawl.py     # 网址一键抓：粘贴地址 → 自动识别 → 直接抓
│       ├── guide.py           # 原理·代码导读窗口
│       ├── guide_content.py   # 导读章节内容（随包内置，不联网）
│       ├── preview.py         # 结果预览表格（排序 / 筛选 / 详情 / 导出）
│       ├── editor.py          # 站点表单编辑器 + 新建站点向导
│       ├── picker.py          # 浏览器点选选择器（系统 Edge / Chrome，按需启动）
│       ├── check_dialog.py    # 选择器检查结果窗口
│       ├── site_library.py    # 站点库（资源卡片网格，点击切换站点）
│       ├── startup.py         # 启动加载动画与主窗口交叉淡入
│       ├── batch.py           # 批量队列（多站点依次抓取）
│       ├── panels/            # 从 app.py 拆出的面板（mixin）
│       │   ├── cards.py       # 任务卡 / 日志 / 预览 / 站点配置 / 历史卡片
│       │   ├── crawl.py       # 参数校验、智能搜索、启动 / 暂停 / 停止与工作线程
│       │   ├── site_view.py   # 站点字段表 + 双击点选
│       │   ├── history.py     # 最近运行与重跑
│       │   ├── settings_panel.py # 设置收集、设置 / 定时任务入口
│       │   ├── dashboard.py   # 吞吐 / 错误率 / 输出体积与读数动画
│       │   ├── monitor.py     # 采集首页：三张状态卡 + 运行趋势图
│       │   └── pipeline.py    # 流水线画布（四张浮动卡）+ 右侧日志 / 活动抽屉
│       ├── wizard.py          # 兼容入口：转出 editor
│       └── app.py             # 窗口装配、抓取流程、线程通信（mixin 组合）
├── launcher_gui.py            # 统一入口：默认图形界面，--cli 走命令行
├── build_exe.ps1              # 一键打包脚本（可选签名 / 安装包）
├── installer.iss              # Inno Setup 安装包脚本（可选）
├── version_gui.txt            # Windows 版本资源（图形 + 命令行共用）
├── settings.json              # 界面偏好与最近参数（运行时生成，不提交）
├── AGENTS.md                  # AI / 自动化接手说明：事实、命令、边界与索引
├── CHANGELOG.md               # 更新日志：每次改动按 新增/变更/修复/验证 记一条
├── DEVLOG.md                  # 开发日志：每轮的目标、取舍、验证与下一步（接手时看）
├── tools/                     # 素材生成 / 界面截图 / 系统体检 / 存档打包 / API 余额脚本
├── ruff.toml                  # 静态检查规则（只保留语法/未定义/未使用导入等高信号项）
├── requirements-dev.txt       # 开发检查工具（ruff、import-linter）
├── WebCrawler/                # 可直接双击的成品目录（exe + 配置 + 素材，构建产物）
├── data/                      # 抓取输出（运行时生成，不提交）
├── docs/
│   ├── 维护者手册.md           # 架构、扩展、测试、发版与交接（开发者看）
│   ├── 架构优化方案.md         # 架构优化：已落地与仍计划的部分
│   ├── gui.png                # 界面截图
│   ├── 配置化网页爬虫-技术说明.docx   # 一页纸技术说明（对外介绍用）
│   └── 待解决问题清单.docx      # 交付评审：现状、风险与待确认项
├── tests/                     # 单元测试 + 本地 HTTP 端到端测试
└── requirements.txt
```

## 两种用法

### 方式一：双击 exe（日常使用）

打开根目录下的 `WebCrawler\` 文件夹，双击 `WebCrawler.exe`：

1. 下拉选择站点
2. 按需调整页数上限、条数上限、间隔、输出格式
3. 点「开始抓取」，首页状态卡实时计数（日志在「日志」视图或流水线抽屉里）；完成后点趋势卡或流水线工具栏上的「打开输出」

几个细节：

- **「试跑示例」不联网**：点任务卡里的「试跑示例（3 条）」，程序会在 `127.0.0.1` 起一个临时只读服务，用内置的 5 条示例数据跑完整条链路（抓取 → 解析 → 预览 → 落盘），关闭程序即停止；适合第一次打开或演示时先看效果
- **JSON 接口也能离线演示**：命令面板（`Ctrl+K`）或任务卡站点行右侧的「JSON 示例」，会用同一台本机服务上的 `/api/list`，演示 `source: json` 的点路径抓取与落盘
- **「停止」会在当前条目处理完后生效**，不会强杀请求；「暂停 / 继续」在页面或条目边界停住，仍可随时停止
- 配置在 exe 旁的 `config\sites.yaml`；点界面上的「编辑配置」直接编辑，改完点「重载配置」，不用重启
- **站点不用手写 YAML**：站点卡片下方有「编辑站点 / 新建站点 / 检查选择器」，表单里填 URL 和选择器，保存时自动写回 `sites.yaml`
- **连站点都不想建**：简单模式「智能搜索」右侧点「粘贴网址」，粘贴列表页地址 → 选一组识别结果 → 直接抓。识别在后台线程执行，慢站也不会冻结界面；临时站点只在本次会话有效，勾选「保存为站点」才会写入 `sites.yaml`。识别较慢时可勾选「页面由 JS 渲染」
- **一句话也能定时**：在「智能搜索」里输入「每天9点抓B站猫」「每周一和周四晚上8点抓B站猫，失败发飞书」这类句子，会弹出预填确认卡；确认后创建 Windows 计划任务，也可以只「现在抓一次」。时间支持 `9点 / 早上8点 / 晚上8点 / 9:30`，频率支持每天、每周几、工作日、周末、每月几号和每 N 小时。告警需要 Webhook 地址：可以写在同一句里，也可以在确认卡里粘贴，或提前在设置里填「默认 Webhook」
- **表单也能配 JSON 接口**：站点表单顶部可切「HTML 页面 / JSON 接口」；切到 JSON 后容器变点路径，翻页 / 详情 / 浏览器渲染 / 点选会自动收起
- **字段清洗**：字段行右侧的「清洗」可配正则提取、默认值和顺序替换（如 `￥ → 空`），保存后随抓取自动执行
- **选择器可以直接点出来**：站点表单里容器 / 字段 / 下一页 / 详情字段右侧都有「点选」，点开后用系统 Edge 打开当前起始 URL，鼠标移到元素上会高亮，点一下就生成选择器并填回表单；列表字段会生成相对容器的短写法，容器模式则尽量保留所有条目共有的写法
- **站点视图也能点选**：切到「站点」视图会看到容器 / 列表字段 / 翻页 / 详情字段的结构化表格，双击任意一行即可在浏览器里重新点选；检查过选择器后「命中」列会显示每个字段的填充率
- **点选直接用系统浏览器**：不再附带 `picker_deps\`。点选和 `render: true` 都会启动系统已装的 Microsoft Edge 或 Google Chrome（Windows 11 自带 Edge），不会额外下载 Chromium，也不会启动 Node。要用非默认安装位置的浏览器，设置环境变量 `WEBCRAWLER_BROWSER` 指向浏览器可执行文件即可
- **新站点可以先让程序猜**：新建站点里填好起始 URL，点「从网址自动识别列表」，会抓一次页面并列出几个候选容器（含字段和样例），选一个自动填表，再点「检查选择器」确认命中条数即可
- **选择器检查不卡界面**：检查在后台线程执行，期间按钮变成「取消检查」，日志和窗口照常响应
- 抓取跑在后台线程，界面不会假死；窗口最小化后自动暂停呼吸灯与进度动画，降低空闲 CPU
- **日志**：按 INFO / WARNING / ERROR 筛选、关键字搜索、暂停自动跟随、导出当前筛选结果；「结果」视图里日志与预览之间的分隔条可以上下拖动，高度会记住
- **结果预览**：「结果」视图（Ctrl+4）实时显示已写入的前 500 条，新行会自动滚到可见并短暂高亮（手动往上滚后暂停跟随，滚回底部恢复）；点表头排序、输入关键字筛选、双击看单条详情、右键复制、右上角「导出」把当前视图存成 Excel 或 CSV；列宽按可用宽度自适应，拖动表头分隔线后会记住；数值列右对齐、行高 28px，行可键盘聚焦并用 Enter 打开详情
- **就地校验**：页数 / 条数 / 间隔 / 详情并发在失焦时立即检查，越界或非数字会把输入框标红并在下方给出范围提示；点「开始抓取」时自动聚焦第一个出错的输入框，不再弹「参数错误」模态框
- **站点库**：任务卡下方的「站点库」打开资源卡片网格，每张卡片显示站点标识、名称、入口 URL（Sitemap 站点显示 Sitemap 地址）、字段数、页数上限（Sitemap 站点取 `max_urls`）、间隔、详情开关和最近一次运行；整卡可点，切换后参数自动回到该站点的默认值
- **批量队列 / 运行历史**：「批量队列」一次勾选多个站点依次抓取；「站点」视图下方的「最近运行」记录时间、站点、条数、耗时与状态，可一键重跑或打开输出目录；没有记录时显示统一的空状态占位
- **运行仪表盘**：采集首页三张状态卡显示已写入 / 失败 / 去重，附列表页、详情页、错误率、吞吐、输出体积与库内累计，没跑过时显示上一轮读数；整宽趋势图读 `data/run-history.jsonl` 画近 20 轮的条数或耗时（界面、命令行、计划任务、API 的运行都算），悬停看单轮；流水线抽屉「本次」页保留详情页 / 重复 / 失败 / 吞吐、每页耗时柱状曲线、运行构成与输出目录；顶栏的 LINK 图标与「页 / 条」读数实时反映运行状态
- **应用内设置**：左栏「设置」可切换石墨亮黄 / 冷钢灰主题、90%–125% 字号、动效策略，也可配置代理池（一行一个，按请求轮换）、UA 池（一行一个，按请求随机切换）、Cookie 与更新检查地址；界面类设置下次启动生效，网络覆盖下一次抓取生效。`render: true` 时浏览器上下文只建一次，代理池固定用第一个。配置更新地址后，启动 5 秒会静默检查一次版本，发现新版本只写日志、不打扰操作
- **单实例**：重复双击 exe 不会开第二个窗口，而是把已开窗口调到前台；打包版带启动画面
- **会记住上次的设置**：站点、页数、条数、间隔、详情并发、输出格式、窗口位置、日志高度、预览列宽、主题偏好和运行历史都存在 exe 旁的 `settings.json`，下次打开直接接着用；首次启动默认最大化。Sitemap 站点的页数上限由配置里的 `max_urls` 决定，不跟随这里记住的页数
- 输出格式里的 `sqlite` / `all` 会额外写一个 SQLite 库，**同一个 `unique_by` 跨次运行只保留一条**（详见下文）
- 首次运行若 Windows 提示"已保护你的电脑"，点「更多信息 → 仍要运行」即可（未签名个人工具的正常提示）
- 如果 exe 旁没有配置文件，程序会自动把内置配置复制出来

![图形界面](docs/gui.png)

![原理·代码导读第 08 章](docs/guide-login.png)

> 「原理 · 代码导读」新增第 08 章《登录、验证码与自动续期》：从 `login_site()`
> 打开可见浏览器，到 `storage_state` 落盘、HTTP / render 复用、Set-Cookie 自动回写，
> 每一段都配了和源码同步校验的节选。

#### 用「点选」配选择器

1. 站点表单里先填好起始 URL
2. 点容器 / 字段 / 下一页右侧的「点选」，程序会用系统 Edge 打开这个页面
3. 鼠标移到元素上会高亮并显示短选择器，点一下即填回表单；小窗里能看到命中条数和样例，Esc 或关掉小窗结束
4. 容器点列表里任意一整条数据（会保留所有条目共有的写法）；详情字段可以先在地址栏打开一条详情页再点
5. 打不开浏览器时：先确认系统 Edge / Chrome 能正常打开；非默认安装位置可用 `$env:WEBCRAWLER_BROWSER = "D:\Chrome\chrome.exe"` 指定。企业策略禁用远程调试时，需要管理员放开 `--remote-debugging-port`

### 方式二：命令行 / 源码

在项目根目录（`web-crawler/`）执行：

```powershell
# 1. 虚拟环境（Windows PowerShell）
python -m venv .venv
.\.venv\Scripts\Activate.ps1
# 如果提示禁止运行脚本，可以改用：.\.venv\Scripts\python.exe -m ...

# 2. 安装依赖
pip install -r requirements.txt
# 点选 / 渲染 JS 页面不需要额外装浏览器：程序会直接用系统 Edge 或 Chrome

# 3. 看看有哪些站点
python -m crawler list

# 4. 先验证选择器（只抓一页，打印命中条数和首条样例）
python -m crawler check quotes

# 5. 正式抓取
python -m crawler run quotes

# 6. 开发检查（可选）：compileall + ruff + import-linter + 全量测试
pip install -r requirements-dev.txt
powershell -ExecutionPolicy Bypass -File tools\check.ps1
```

输出在 `data/quotes.csv` 和 `data/quotes.jsonl`。

> 没激活虚拟环境也没关系，用 `.\.venv\Scripts\python.exe -m crawler ...` 即可。

#### 先 `check` 再 `run`

新手 80% 的时间耗在"为什么一条都没抓到"上。`check` 只抓起始页、不发详情请求、不写文件，几秒钟就能告诉你：

- 状态码、编码、页面大小
- 容器选择器命中了多少条
- 首条数据长什么样（字段对不对）
- 下一页地址有没有被正确解析

确认无误再 `run`，能省下大量"跑完发现是空 CSV"的时间。

> 命中 0 条时 `check` 会以退出码 1 结束，方便脚本 / CI 判断选择器是否真的可用。

## 命令说明

```
python -m crawler [-c 配置文件] [-v] list
python -m crawler [-c 配置文件] [-v] check <站点> [--show N] [--keyword 关键词] [--var 名=值 ...] [--no-robots] [--user-agent UA]
                                                [--ua-pool UA ...] [--proxy-pool URL ...]
python -m crawler [-c 配置文件] [-v] run <站点> [-o 输出前缀] [-f csv|jsonl|sqlite|mysql|both|all]
                                   [--max-pages N] [--limit N] [--delay 秒] [--concurrency 1-4]
                                   [--keyword 关键词] [--var 名=值 ...]
                                   [--no-robots] [--user-agent UA]
                                   [--ua-pool UA ...] [--proxy-pool URL ...]
                                   [--auto-dedupe] [--webhook URL] [--alert-on fail|error|empty|always|never]
                                   [--dry-run]
python -m crawler [-c 配置文件] retry <站点> [-o 输出前缀] [--limit N] [--delay 秒]
python -m crawler [-c 配置文件] login <站点> [--url 登录页] [-o 保存路径] [--timeout 600]
python -m crawler [-c 配置文件] refresh <站点> [--url 保活页] [--delay 秒]
python -m crawler --version
```

| 参数 | 作用 |
|---|---|
| `-c, --config` | 配置文件路径，默认 `config/sites.yaml` |
| `-v` | 调试日志 |
| `--max-pages` | 覆盖配置里的翻页上限，适合先小范围试跑 |
| `--limit` | 最多写入多少条，到量自动停止 |
| `--delay` | 覆盖请求间隔，调试时可以临时调小 |
| `--concurrency` | 详情页并发数 1–4（默认 1）；列表页始终顺序翻页，robots 的 Crawl-delay 仍是全局限速 |
| `--dry-run` | 只打印、不写文件；配合 `--limit 3` 快速看效果 |
| `--no-robots` | 跳过 robots.txt 检查，**只在你确认有权抓取时使用** |
| `--user-agent` | 覆盖单个 User-Agent；与 `--ua-pool` 同时给出时以它为准 |
| `--ua-pool` | UA 池，可重复（`--ua-pool UA-A --ua-pool UA-B`），按请求随机切换 |
| `--proxy-pool` | 代理池，可重复（`--proxy-pool http://a:1`），按请求轮换；重试时会换下一个 |
| `--keyword` | 替换 `start_urls` 里的 `{keyword}`；关键词站点的必填项 |
| `--var` | 覆盖站点自定义变量，如 `--var oid=123`（可重复），替换网址里的 `{oid}` |
| `-f, --format` | `csv` / `jsonl` / `sqlite` / `mysql` / `xlsx`；`both` = csv+jsonl，`all` = csv+jsonl+sqlite+xlsx |
| `--auto-dedupe` | 有 `unique_by` 的站点额外写 SQLite，跨次跳过已抓条目 |
| `--webhook` | 运行结束把统计发到这个 Webhook；飞书 / 企业微信地址会自动识别消息格式 |
| `--alert-on` | `fail`（失败或没有新数据）/ `error` / `empty` / `changed`（有新增或内容变化）/ `always` / `never` |
| `retry` | 补跑失败清单里的详情页 / 列表页，按唯一键更新 CSV / JSONL / SQLite；`--mysql` 同时回写 MySQL |
| `check-config` | 静态体检：不联网检查全部站点的配置组合与登录态文件；`--strict` 让警告也返回非零 |
| `login` | 打开可见浏览器手动登录 / 过验证码，把 Cookie 存成 `data/<站点>.storage.json` |
| `refresh` | 用登录态访问一次站点，把 `Set-Cookie` 合并回登录态；适合计划任务保活 |
| `cookies` | 查看登录态里的全部 Cookie：默认打码；`--show-values` 显示明文，`--json` 输出结构化结果 |
| `accounts` | 账号库：`list` / `import` / `use` / `remove` / `login`；支持 Cookie、storage_state、账号密码与 CSV/JSON 批量导入 |
| `accounts login --takeover` | 自动登录遇到验证码 / 2FA 时打开可见浏览器，由你完成后把登录态存进该账号 |
| `tasks` | 定时任务健康：上次运行、条数、失败与超期；`--check-system` 核对系统任务、`--json` 输出、`--webhook` 发告警；`--create-task --webhook ...` 注册每日巡检任务 |
| `api` | 启动本地 HTTP API（默认 `127.0.0.1:8799`）；`--port` / `--print-token`，见「本地 API」 |
| `config` | 站点配置迁移：`config export <文件>` / `config import <文件> [--keep-existing\|--replace]` |
| `har` | 从浏览器 HAR 导入：分析 JSON 接口并生成站点配置（`--filter` / `--write` / `--out` / `--pages`） |
| `probe` | 用系统浏览器打开页面，捕获 XHR JSON 接口并生成站点配置（`--wait` / `--write` / `--filter`） |
| `templates` | 站点模板市场：`list` / `show <id>` / `add <id> [--key]` / `import <文件\|URL>` / `export <站点> <文件>`；离线站点包：`import-pack <zip>` / `export-pack <站点> <zip> [--fixtures 目录]` |
| `--account NAME` | 指定账号，可重复；第一个是主账号，其余按顺序保底 |
| `--no-auto-login` | 登录态失效时不使用保存的账号密码自动登录 |
| `--no-accounts` | 忽略账号库，只用 `--storage-state` / 默认登录态 |
| `--storage-state` | 指定登录态文件；不填时 `run` / `check` 自动找 `data/<站点>.storage.json` |

## 采集诊断

采集结束后，CLI 摘要和界面日志显示匹配、写入及重复条数。输出前缀相同且入口、选择器、关键词等输入相同时，程序会对照之前的非空首屏。若首屏突然零命中，或字段填充率从 80% 以上降到 40% 以下（含边界，前后各至少 5 条样本），界面诊断条会显示具体证据，并提供「检查选择器」入口。

采样先于去重和 AI 筛选。`*.crawl-health.sqlite3` 位于输出旁，记录每组比较的摘要，最多 64 组。首次空结果仍显示本轮没有匹配；dry-run 只读既有基线。Sitemap 模式统计匹配情况，各文档变化时不做首屏历史对照。

### 采集助手和流水线

打开任务卡上的「采集助手」，或在 Ctrl+K 命令面板中搜索同名命令。

**从网址生成规则**。在「列表网址」粘贴 HTTP 或 HTTPS 地址，在「采集需求」输入「提取标题、作者、日期和链接，前 2 页，最多 20 条，导出为 Excel」。也可把网址和需求用空格隔开，一起粘在需求框中。点「生成并试跑」后，助手会读取首屏，按所需字段匹配重复列表，用正式解析器回放这一页，显示最多 3 条真实样本。「网址示例」提供本机演练。

- 适用于公开 HTML 列表。需求留空时自动选列，默认一页。本地识别通常需要至少 3 条结构相近的记录。动态页面可勾选「浏览器渲染」，依赖系统 Edge 或 Chrome。默认遵守 robots.txt。
- 点「查看规则」可核对字段、CSS 选择器、属性与填充数。未找到的字段会提示，未识别同源翻页时上限收为 1 页。数量、页数与导出格式按本地规则解析。请自行核对语义，首屏命中不能保证其他页面都适用。
- 可选「AI 识别」在确认后发送需求文字和限制过的标签、类名结构。不会附带页面正文、网址或 Cookie。模型只建议容器和字段，候选必须通过本地解析。请勿在需求中输入敏感信息。
- 「使用临时站点」会填入详细模式，站点只在当前会话可用，不会自动写入 YAML 或启动正式任务。不同入口或字段组合有不同的输出前缀。

**使用已有站点**。保持列表网址为空即可。

1. 选择「离线名言」或「离线 JSON」就能用随包示例体验。也可输入「帮我在 GitHub 搜 Python，前 2 页，最多 10 条，导出为 Excel」。请使用已配置的站点名称、标识或别名，数字使用阿拉伯数字。
2. 点「生成方案」使用本地规则。点「AI 理解」并确认，才会向配置的模型发送需求、站点标识、名称、别名及是否可搜索。模型只能选择已有站点和关键词，数量与格式由本机解析。支持 Excel、CSV、JSONL、SQLite，省略时默认 CSV 和 JSONL，沿用自动去重设置。
3. 检查目标后点「试跑」。普通站点只取首个入口的 1 页，Sitemap 最多采 1 个目标网址，最多展示 3 条。在线试跑会访问站点，可能包含详情页请求。沿用站点自身的配置和变量，跳过全局网络覆盖、跨次去重、AI 增强和文件下载，不写正式结果。正式采集时结果可能不同。
4. 点「填入采集页」进入详细模式，本轮关闭关键词扩展和视频下载。核对参数后再点「开始抓取」。未指定条数时不限制条数，页数默认取站点配置。

按 Ctrl+5 打开流水线。「处理流程」按数据处理顺序展示请求、解析、清洗、AI、去重和输出。点击节点或用方向键切换后按回车，可打开相应配置或结果。节点反映配置与运行汇总，详情请求前可能提前去重。切换到「规则布局」可以拖动卡片并复位。

站点库按名称、别名或域名搜索，按回车选择第一个匹配项。日志的级别计数来自最近保留的 4000 条记录，搜索词可与级别筛选组合。

### 数据质量中心与离线修复

抓取结束后，点采集工作台或结果页上方的「数据质量」。关闭程序、切站或开始下一轮会清除本轮样本。

- **首屏匹配**展示原始查询第一页的前 200 条，包含重复项。选择字段可看缺失样本和同一查询的历史基线。没有可比较的基线时只显示本轮读数。
- **最终写入**与本轮质量报告使用同一份统计，包含详情和其他输出字段。结果页的「只看缺失」可结合搜索和排序查看预览中任一列为空的记录。预览最多 500 行，导出当前视图也会遵循筛选条件。
- **选择器修复**支持 HTML 列表中的缺失字段和单容器零命中。首屏正文只供内存回放，超过 200 万字符时仅展示统计。JSON、Sitemap、模板和带默认值的字段不提供自动修复。
- 手填候选后点「离线回放」，也可点「AI 建议」并确认向配置的模型发送标签、类名和目标字段名。建议会自动在本机首屏上验证。模型调用可能产生费用。
- 核对新增样本含义，点「确认应用」并在弹窗中确认。系统只修改一个选择器。字段修复须补齐缺失且保留已有值。保存后重新抓取可复查规则，已有数据不会自动回填。

## 失败重跑

详情页失败（超时、429、风控）不会丢整条数据：列表字段照常写入；列表页失败也会
把 URL 记到 `<输出前缀>.failures.sqlite3`。之后可以只补这些页：

```powershell
python -m crawler retry quotes
WebCrawler.exe --cli retry quotes
```

- 详情页：只请求失败的那几条，补全后按 `unique_by` 更新原行；
- 列表页：只重新抓失败的那一页，新出现的条目追加进输出，已有行不会被列表字段覆盖；
- 回写：CSV / JSONL 重写（不会出现重复行），SQLite 用 upsert，Excel 一并重写；
  MySQL 加 `--mysql` 时按唯一键覆盖 `data` 字段；
- 需要站点配置 `unique_by`，否则无法安全回写（命令会直接说明原因）；列表页补跑不需要 `detail`；
- 图形界面跑完若有失败，日志上方的诊断条会出现「重跑失败项（N）」，点一下即可补跑；
- MySQL 暂不参与回写。

失败清单是增量的：同一 URL 反复失败只累加 `attempts`，补跑成功后标记为已解决。

## 登录 / 验证码怎么办

原则：**不绕过验证码**。验证码是给人做的，程序只负责复用“人已经登录好的会话”。

### 方式一：浏览器登录助手（推荐）

```powershell
WebCrawler.exe --cli login bilibili_comments
WebCrawler.exe --cli login mysite --url https://mysite.com/login
```

1. 程序打开一个真实的 Edge / Chrome 窗口，并停在你给的登录页；
2. 你在窗口里正常登录：账号密码、扫码、短信、滑块 / 点选验证码都可以；
3. 回到终端按 Enter，程序把当前浏览器的 Cookie 保存到
   `data/<站点>.storage.json`（Playwright storage_state 结构，DPAPI 加密落盘）；
4. 之后 `run` / `check` 会自动读取这份登录态：普通 HTTP 请求带上 Cookie，
   `render: true` 的页面连 localStorage 一起恢复；
5. 会话过期（接口开始返回 401 / 跳登录页）时，重新执行一次 `login` 即可。

图形界面：详细模式任务卡右上角「登录」，或 `Ctrl+K` →「浏览器登录当前站点」。
简单模式下也能用 `Ctrl+K` 打开命令面板。

注意：登录态文件里是账号 Cookie。虽然已经 DPAPI 加密、只有当前 Windows 用户能解，
仍**不要提交到 Git、不要发给别人**；换用户或换机器后需要重新登录。

### 方式二：手动粘贴 Cookie

浏览器开发者工具 → Network → 任意请求 → 复制 `Cookie` 请求头，然后：

- 写进站点配置：`headers: {Cookie: "sid=..."}`；
- 或界面「设置 → 网络 → Cookie」临时覆盖；
- 命令行：`--storage-state path.json` 指定登录态文件。

适合只需要一两个 Cookie、或者临时抓一次的场景。缺点是要自己盯过期。

### 方式三：导入已有的 storage_state

如果你已经用 Playwright 或别的工具导出过 `storage_state.json`：

```yaml
sites:
  mysite:
    storage_state: state/mysite.json
```

程序会优先用它，再叠加 `headers.Cookie`（同名时显式 Cookie 优先）。

### 登录态安全

- **DPAPI 加密**：`data/<站点>.storage.json` 不再是明文 JSON，而是
  `{"version":1,"encrypted":"dpapi:..."}`；只有保存它的 Windows 用户能解密。
- **文件权限**：保存后尽力把 ACL 收成仅当前用户可读写。
- **看板**：流水线抽屉「活动」页的「登录态」显示 Cookie 数、是否加密、最早过期时间，并提供
  「明细 / 登录 / 刷新 / 清除」；简单模式可用 `Ctrl+K` 命令面板。
- **Cookie 明细**：点「明细」打开只读窗口，列出名称、域、路径、过期与
  HttpOnly / Secure / SameSite，值默认打码，点「显示值」才展开，可一键复制
  Cookie 头；命令行用 `python -m crawler cookies <站点>`（`--show-values` / `--json`）。
  复制出来的 Cookie 头是明文，别发到群聊或贴进工单。
- **兼容旧文件**：以前的明文 `storage_state` 仍能读取；下一次刷新 / 登录会自动转成加密格式。
- **换用户 / 换机器**：DPAPI 解不开，日志会提示重新 `login`；这是有意的安全设计。
- 自己用 Playwright 导出的明文 `storage_state` 仍可通过 `--storage-state` 使用，
  但建议重新 `login` 让工具加密保存。

### 能解决 / 不能解决

| 场景 | 方案 |
|---|---|
| 账号密码登录 | 浏览器登录助手，人手输入一次 |
| 扫码 / 短信验证码 | 同上，人在真实浏览器里完成 |
| 滑块 / 点选验证码 | 同上，不自动破解 |
| 登录后 Cookie 鉴权 | `login` 保存，HTTP / render 复用 |
| 登录后 localStorage token | `login` 同时保存 `origins.localStorage` |
| CSRF token / 动态签名接口 | 不在登录助手范围：优先找公开接口，或写自定义解析 |
| IP 封禁 / 高频风控 | 降频、代理池、UA 池；不保证绕过 |

登录助手解决的是“**人过一次验证，程序长期复用**”，不是“自动打码”。

### 能全自动吗？

| 环节 | 自动化程度 |
|---|---|
| 登录后的抓取、翻页、落盘、告警 | **全自动** |
| 会话续期 | **自动**：每轮 `run` 结束把服务端刷新的 `Set-Cookie` 合并回登录态；也可用 `refresh` 单独保活 |
| 首次登录（账号密码，无验证码） | **自动**：导入账号密码 + 配置 `login` 选择器后，`run` 前自动填表登录；遇到验证码 / 2FA 停下 |
| 首次登录（扫码 / 短信 / 2FA） | 必须人操作一次 |
| 滑块 / 点选 / 图形验证码 | 不自动破解；第三方打码服务涉及费用、合规与稳定性，**不内置** |

推荐的全自动组合：

```powershell
# 1. 先手动登录一次
WebCrawler.exe --cli login mysite

# 2. 定时任务每天抓取；每次 run 结束会自动续期登录态
# 3. 如果抓取间隔很长，再加一个保活任务
WebCrawler.exe --cli refresh mysite
```

登录态文件里是账号 Cookie；即使已 DPAPI 加密，也**不要提交到 Git、不要发给别人**；过期时日志会提示重新登录。

## 账号导入与保底

一个站点可以保存多个账号：每个账号有独立的 Cookie / 登录态，也可以额外保存
用户名和密码。抓取时按「主账号 → 备用账号 → 匿名」的顺序选，账号失效会
自动换下一个。

### 数据放在哪、怎么加密

```text
data/accounts/<站点>/
  index.json              主账号与顺序（明文，不含密钥）
  <账号>.account.json     用户名 / 密码 / 备注（整包 DPAPI 加密）
  <账号>.storage.json     登录态（DPAPI 加密，和 login 生成的一致）
```

- 账号文件和登录态都只有**当前 Windows 用户**能解密；换机器 / 换用户会提示重新导入。
- 密码不会出现在日志、命令行摘要或导出文件里；`accounts list` 只显示「已存」。
- 旧版 `data/<站点>.storage.json` 继续可用，视为「默认」账号。

### 导入账号（CLI）

```powershell
# 1) 只导入 Cookie（从浏览器 F12 → Network → Cookie 请求头复制）
WebCrawler.exe --cli accounts import mysite --name 主号 --cookie "sid=abc; uid=1"

# 2) 导入 Playwright storage_state JSON
WebCrawler.exe --cli accounts import mysite --name 备号 --state-file state.json

# 3) 导入账号密码（推荐用 stdin，避免进终端历史）
"mypassword" | WebCrawler.exe --cli accounts import mysite --name 小号 --username alice --password-stdin

# 4) 批量导入 CSV / JSON（表头 name,username,password,cookie,note）
WebCrawler.exe --cli accounts import mysite --file accounts.csv

# 查看 / 设主账号 / 立即自动登录 / 删除
WebCrawler.exe --cli accounts list mysite
WebCrawler.exe --cli accounts use mysite 主号
WebCrawler.exe --cli accounts login mysite 主号
WebCrawler.exe --cli accounts login mysite 主号 --takeover   # 遇到验证码时人工接管
WebCrawler.exe --cli accounts remove mysite 备号
```

图形界面：流水线抽屉「活动」页的「登录态」卡片 →「账号」，可以填 Cookie 或用户名 / 密码导入，
列表里设主账号、自动登录、人工接管、删除；登录态明细仍可点「明细」查看（默认打码）。

### 自动登录的配置

自动登录需要站点在 `sites.yaml` 里写 `login` 选择器；没有配置时只能复用
Cookie / storage_state，或人工 `login`：

```yaml
login:
  url: "https://example.com/login"
  username: "#username"
  password: "#password"
  submit: "button[type=submit]"       # 可选，留空则提交表单 / 默认按钮
  success: ".user-avatar"             # 可选，登录成功的标记
  captcha: ["#captcha", ".geetest"]   # 可选，检测到就停止
```

自动登录只做普通表单提交：检测到验证码 / 2FA 会抛「需要人工验证」并跳过该账号，
不会破解，也不会重复尝试到锁定账号。成功后的 Cookie 会 DPAPI 加密写回账号目录。

需要人工过验证码时，用「人工接管」把这一步接上：

```powershell
WebCrawler.exe --cli accounts login mysite 主号 --takeover
```

程序会打开一个可见浏览器窗口停在登录页，你在窗口里完成验证码 / 短信 / 扫码，
回到终端按 Enter（界面里是点「我已完成登录」）；程序把这份账号的 Cookie 与
localStorage 加密存回账号，之后的抓取和定时任务直接用它。默认最多等 300 秒，
`--timeout 600` 可以放宽。它只负责开窗、等你、存 Cookie——不读取验证码，
也不替你识别。

### 保底顺序与触发条件

1. **运行前**：主账号登录态存在且未临近过期就复用；否则若有密码 + `login`
   配置，先尝试自动登录；失败 / 遇到验证码就换下一个账号。
2. **运行中**：请求返回 `401` / `403`，或重定向到登录页时，自动切到下一个
   账号的登录态并重试当前请求（每个请求最多换一次，避免刷号）。
3. **所有账号都不可用**：回退匿名请求；如果站点必须登录，会按失败处理并
   提示「先 login / 导入账号」；下一轮定时任务会重新走保底链。
4. `--account A --account B` 可临时指定顺序；`--no-auto-login` 禁止自动登录，
   `--no-accounts` 完全忽略账号库。

> 不要用别人的账号、不要把账号文件发给别人；批量导入的 CSV 含明文密码，
> 导入完请删除。自动登录会触发站点登录风控，频率过高可能被要求验证码，
> 建议优先导入已有登录态，把密码作为兜底。

## 定时任务与告警

详细模式的「定时任务」按钮或 `Ctrl+K` 命令面板可以打开任务面板：

- 选择站点、关键词、页数、详情并发、输出格式与输出前缀；
- **任务类型**：抓取 / 保活登录态（只访问一次站点续期 Cookie）/ 补跑失败项 /
  任务巡检（每天检查运行历史与系统计划任务，异常时才发 Webhook）；
  后两种不需要关键词与页数，计划任务列表会在名称后标注类型；
- 设置频率与时间：
  - 每天 / 每周（选星期）/ 每月（选 1–31 号，可写多个，如 `1,15`）/ 每 N 小时（1–23，带起始时间）；
  - 每月写成 29–31 号时，短月是否补跑由 Windows 计划任务决定（通常跳过）；
  - 每小时任务的重复时长按 10 年注册，到期重建一次即可；
- 设置 Webhook 与告警条件，保存时自动注册到 Windows 计划任务；
- 关闭程序后任务仍会运行，默认要求当前 Windows 用户已登录；
- 任务列表支持按住 Ctrl / Shift 多选后点「删除选中」（或按 Delete），会一并注销对应的系统计划任务；
- 面板底部「立即运行」用当前参数先跑一次（不创建计划任务），适合验证站点、关键词和翻页是否正常。

设置面板的「定时任务 → 默认 Webhook」会在新建任务时自动预填，减少每次粘贴；
一句话建任务时如果句子里没有地址，也会带上这个默认值。

Webhook 支持飞书机器人、企业微信机器人和自定义 JSON 端点。只发送统计信息，
不发送抓到的条目内容：

```text
网页爬虫：bilibili_search（B站搜索）
状态：有失败
列表页 2 / 写入 20 / 重复 1 / 失败 1
耗时 6.2s
输出：data/bilibili_search.csv、data/bilibili_search.sqlite3
```

> 自动去重开启时，「全是重复」不会被当成失败，不会每天误发告警。
> 命令行也可以手动触发告警：`WebCrawler.exe --cli run quotes --webhook "https://open.feishu.cn/..." --alert-on fail`

**变更告警**：`--alert-on changed` 只在"有新条目 / 老条目内容变了"时发消息。
每轮把看到的条目与字段值写进 `<输出前缀>.snapshot.json`；第一次运行只建基线，
失败或没有数据的轮次不会更新快照，避免误报。最近一次比较结果写到
`<输出前缀>.changes.json`，界面「最近运行 → 变更」可以直接看字段级差异
（旧值 → 新值）；告警正文也会带 2 条差异摘要。

```text
网页爬虫：bilibili_ranking（B站排行榜）
状态：完成
列表页 1 / 写入 0 / 重复 100 / 失败 0
变更：新增 2 / 变化 3
```

**字段质量报告**：每轮结束写 `<输出前缀>.quality.json`，内容是每个字段的
`filled / empty / rate`；命令行摘要会打印填充率最低的三个字段，方便发现
"抓到了但某个字段全是空"。报告只统计成功写入的条目，不统计重复行。

## 任务健康与运行历史

每轮 `run` / `retry` / `refresh` 结束都会往 `data/run-history.jsonl` 追加一条
记录（时间、站点、条数、失败数、耗时、来源），计划任务还会带上任务名。
它不依赖日志文件，可以在任务跑完、窗口关掉之后照样查：

```powershell
WebCrawler.exe --cli tasks                  # 任务健康表：上次运行 / 条数 / 状态
WebCrawler.exe --cli tasks --check-system   # 顺带核对 Windows 计划任务是否还在
WebCrawler.exe --cli tasks --json
WebCrawler.exe --cli tasks --webhook "https://open.feishu.cn/..." --alert-on any
```

状态含义：正常 / 有错误（跑完但有条目失败）/ 上次失败 / 未运行 /
超期未运行（超过计划间隔 2.5 倍）/ 计划任务不存在（配置还在、系统任务被删了）。
`--alert-on` 可选 `any`（任一异常，默认）/ `fail`（失败或任务缺失）/
`stale`（超期）/ `missing`（计划任务不存在）/ `never`；只有命中条件才发消息，
适合把 `tasks --webhook ... --check-system` 放进计划任务做每日巡检。
界面里从「定时任务 → 任务健康」打开同一张表，会额外核对系统任务是否存在。

变更历史也不再只有最近一轮：每轮比较写一行
`<输出前缀>.changes.history.jsonl`（保留最近 100 轮），界面「最近运行 → 变更」
左侧时间线可以逐轮回看新增与字段差异。

运行历史窗口在「最近运行 → 全部」：命令行、界面、计划任务和 API 触发的每一轮
都在里面（时间、来源、类型、站点、条数、失败、耗时），并给出近 7 天汇总；
「最近运行」卡片上也会显示一行近 7 天轮数 / 条数 / 失败。

## 本地 API

想让别的脚本触发抓取、或在看板上读任务状态时，可以启动本地 HTTP API。
它只用标准库实现，默认只监听 `127.0.0.1`，所有请求都要带 Bearer 令牌：

```powershell
WebCrawler.exe --cli api                    # 前台启动，Ctrl+C 停止
WebCrawler.exe --cli api --port 8899        # 换端口
WebCrawler.exe --cli api --print-token      # 只看地址和令牌
```

令牌首次启动随机生成，保存在 `data/api-token.txt`（仅当前用户可读）。
界面「设置 → 本地 API」也能启动 / 停止、复制令牌，勾选「随程序启动」后
每次打开程序自动拉起。程序关闭后 API 一起停止。

| 端点 | 作用 |
|---|---|
| `GET /dashboard?token=…` | 只读监控页：版本、运行中任务、任务健康表、最近运行，30 秒自动刷新 |
| `GET /health` | 版本、运行时长、正在跑的任务数 |
| `GET /sites` | 站点列表（key / 名称 / 起始地址 / 页数） |
| `GET /tasks` | 定时任务健康；`?check=1` 顺带核对系统任务 |
| `GET /history` | 最近运行记录；`?limit=20` |
| `POST /run` | `{site, keyword?, max_pages?, limit?, format?}`，返回任务号 |
| `GET /jobs` | 最近任务列表；`GET /jobs/<id>` 看状态、条数、日志末尾 |

```bash
curl -H "Authorization: Bearer <令牌>" http://127.0.0.1:8799/health
curl -H "Authorization: Bearer <令牌>" -H "Content-Type: application/json" \
     -d '{"site":"quotes","limit":3}' http://127.0.0.1:8799/run
```

抓取在子进程里跑，参数与命令行一致，API 进程不会因为一次抓取崩掉；
任务记录写到 `data/api-jobs.json`，重启后还能看到最近 50 个。
默认不要改成 `0.0.0.0`：那会把抓取能力暴露给同网络的设备，令牌也可能被嗅探。

浏览器里可以直接打开只读监控页（页面用同一个令牌取数据，不提供任何写操作）：

```text
http://127.0.0.1:8799/dashboard?token=<data/api-token.txt 里的令牌>
```

## 配置导入导出

`defaults` 与 `sites` 可以导出成单个 YAML，换机器 / 备份 / 分享都靠它：

```powershell
WebCrawler.exe --cli config export backup.yaml
WebCrawler.exe --cli config import backup.yaml                 # 按 key 合并，同名覆盖
WebCrawler.exe --cli config import backup.yaml --keep-existing # 只加新站点
WebCrawler.exe --cli config import backup.yaml --replace       # 整体替换 sites
```

导入会先在临时目录完整解析一遍，配置不合法就报错并且不写回；
账号、登录态、抓取结果不在导出范围内（它们含本机加密数据或用户数据）。
界面「设置 → 站点配置迁移」有同样的导出 / 导入按钮，导入后会立刻刷新站点列表。

## 配置体检

不联网先查一遍所有站点，适合放进 CI 或定时任务启动前：

```powershell
python -m crawler check-config
python -m crawler check-config --strict      # 有警告也返回非零
python -m crawler check-config --json
```

检查项包括：登录态文件是否存在、POST 是否还开着 robots、输出路径是否撞车、
cursor 是否缺 `end_path`、多容器是否重复选择器、`unique_by` 是否缺失（警告）。
配置解析阶段的错误（选择器语法、占位符未定义、unique_by 引用不存在字段等）
仍会在加载时报错，`check-config` 不会绕过它们。

> 打包后的 `WebCrawler\WebCrawler.exe --cli` 参数完全一致，把 `python -m crawler` 换成
> `WebCrawler.exe --cli` 即可；只写 `WebCrawler.exe`（不带 `--cli`）仍然打开图形界面。

## Excel 输出

```powershell
python -m crawler run quotes -f xlsx -o data/quotes
WebCrawler.exe --cli run quotes -f xlsx
```

- 输出 `<输出前缀>.xlsx`；`-f all` 现在会同时写 CSV / JSONL / SQLite / Excel；
- 单工作表：表头加粗、首行冻结、自动筛选、列宽按内容估算；
- 数字写成数字，ID / BV 号等写成文本，避免 Excel 自动转科学计数法；
- 结果预览右上角「导出」默认存 Excel，也可以选 CSV；
- 不依赖 openpyxl / pandas，只用标准库写 OOXML；
- 失败重跑会同步重写 Excel（也支持只有 Excel 的场景）。

## SQLite 输出与跨次去重

`-f sqlite`（或 GUI 里选 `sqlite` / `all`）会在输出前缀旁生成一个 `.sqlite3` 文件，用来解决
"同一个站每天跑一次，怎么不重复入库"：

- GUI 设置里的「自动去重」默认开启：有 `unique_by` 的站点即使选 CSV / JSONL，
  也会自动多写一份 SQLite 去重库；不需要时可在设置里关闭。
- 表 `items`：`site`、`unique_key`、`data`（JSON）、`fetched_at`
- 唯一索引建在 `(site, unique_key)` 上；**同一个 `unique_by` 只会写一次**，跨次运行也生效
- 第二次跑时，已存在的条目会被计入「重复跳过」，CSV / JSONL 里也只写这次新增的行
- 没配 `unique_by` 的站点不去重（每次都会追加），日志里会有一条提醒

```yaml
sites:
  quotes:
    unique_by: [text, author]   # 这两列都相同才算重复
    output: data/quotes         # 生成 data/quotes.sqlite3
```

查询示例（`sqlite3` 命令行、DB Browser for SQLite、DBeaver 都可以打开）：

```sql
SELECT site, COUNT(*) FROM items GROUP BY site;
SELECT json_extract(data, '$.author') AS author, COUNT(*)
FROM items GROUP BY author ORDER BY 2 DESC;
```

GUI 跑完会在日志里显示「SQLite 库内累计 N 条」，方便确认增量是否生效。

## MySQL 输出

`-f mysql` 会把条目直接写进 MySQL 8+，去重规则与 SQLite 相同。数据库和表不存在时
会自动创建：

```powershell
WebCrawler.exe --cli run quotes -f mysql --limit 3 `
  --mysql-host 127.0.0.1 --mysql-port 3306 `
  --mysql-user root --mysql-password "你的密码" `
  --mysql-database webcrawler --mysql-table crawler_items
```

也可以不写参数，改用 `CRAWLER_MYSQL_HOST` / `PORT` / `USER` / `PASSWORD` /
`DATABASE` / `TABLE` 环境变量。图形界面在「设置 → MySQL 输出」里配置，并提供
「测试连接」；输出格式选 `mysql` 即可。

表结构固定，站点字段整体放在 JSON 列，新增站点不用改表：

```sql
SELECT id, site, fetched_at FROM crawler_items ORDER BY id;
SELECT JSON_UNQUOTE(data->'$.author') AS author, COUNT(*)
FROM crawler_items GROUP BY author ORDER BY 2 DESC;
```

密码只保存在本机 `settings.json`（不随交付包发布）；多人共用时建议单独建一个
只有目标库权限的 MySQL 账号，不要用 root。

## AI 扩展关键词

在关键词站点勾选「AI 扩展」，或用 `python -m crawler run <站点> --keyword 猫 --llm-expand`。
模型连接见 [.env.example](.env.example)。原词先抓，扩展失败时只跑原词。`--limit` 约束所有查询合计写入的条数。

## 离线演示（不联网）

最快的办法是导入仓库里的离线站点包。zip 里有站点配置、样本页面和一段说明，不用自己起静态服务，也不访问原网站。

```powershell
python -m crawler templates import-pack examples/packs/quotes-offline.zip
python -m crawler run quotes_offline
```

界面：站点库 → 模板市场 →「导入站点包…」，选中新站点后点「开始抓取」。样本装到 `data/fixtures/quotes_offline/`，起始地址是 `http://pack.invalid/...`，抓取时直接读这些文件。

预期和下面用本地静态服务跑出来的一样：2 个列表页、4 条名言去掉 1 条重复，写入 3 条；爱因斯坦那条的出生日期是 March 14, 1879。

也可以自己起服务，用 `examples/sites.demo.yaml`。项目自带两个 HTML 页面和一个本地静态服务，用来验证翻页、详情页、去重、落盘。开两个终端：

```powershell
# 终端 1：起本地静态文件服务
python -m http.server 8000 --directory tests/fixtures

# 终端 2：抓本地页面（配置里把 delay 和 robots 都关了）
python -m crawler run demo --config examples/sites.demo.yaml
```

预期结果：2 个列表页、4 条数据、去重 1 条（重复的爱因斯坦名言）、3 个详情页，生成 `data/demo.csv` / `data/demo.jsonl`。

## 配置详解

一个站点由四部分组成：**列表页规则 `list`**、**翻页规则 `next`**、**详情页规则 `detail`（可选）**、**运行参数**。

### 完整示例

```yaml
defaults:                 # 所有站点的公共默认值，站点里可覆盖
  delay: 1.0
  respect_robots: true
  max_pages: 1

sites:
  quotes:
    name: 名言（练习站）
    start_urls:
      - https://quotes.toscrape.com/
    list:
      container: "div.quote"        # 一条数据 = 一个 div.quote
      fields:
        text:
          selector: "span.text"
        author: "small.author"      # 字符串简写，等价于 {selector: small.author}
        tags:
          selector: "div.tags a.tag"
          multiple: true            # 多个标签 -> 列表
        link:
          selector: "a"
          attr: href                # 取属性，自动转绝对 URL
    next:
      selector: "li.next a"
      attr: href
    max_pages: 3
    detail:
      url_from: link                # 用列表里的 link 字段进详情页
      fields:
        born: "span.author-born-date"
    unique_by: [text, author]       # 两字段都相同才算重复
    output: data/quotes
```

### 字段规则（`fields` 下每一项）

| 键 | 默认 | 说明 |
|---|---|---|
| `selector` | 必填 | CSS 选择器，相对当前容器查找 |
| `attr` | `text` | `text` 取文本 / `html` 取内部 HTML / `href`、`src`、`data-src` 等取属性并转绝对 URL |
| `multiple` | `false` | 是否收集所有匹配项；`false` 时取第一个 |
| `join` | 空 | `multiple: true` 时用来拼接的分隔符；不填则输出列表 |
| `regex` | 空 | 取值后再做一次正则清洗；有捕获组取第 1 组 |
| `replace` | 空 | 顺序替换，写 `[["￥",""], ["元",""]]` 或 `{"￥": "", "元": ""}`；在正则之前执行 |
| `default` | 空 | 没匹配到时的兜底值 |
| `strip` | `true` | 去首尾空白并压缩连续空白 |
| `alternates` | 空 | 备用选择器列表，主选择器取不到值时依次尝试；站点小改版不必立刻改配置 |

字段也可以直接写字符串：`author: "small.author"`。主选择器可能随站点改版失效时，写备用：

```yaml
fields:
  title:
    selector: "h2.title"
    alternates: ["h3.title", ".title"]
```

### JSON 接口源（`source: json`）

页面是 JS 渲染、但数据其实来自一个 JSON 接口时，不用装浏览器，直接把源切成 JSON：

```yaml
source: json
start_urls:
  - https://example.com/api/list
list:
  container: data.list        # 取数组的点路径
  fields:
    id: id
    title: title
    author: owner.name        # 嵌套字段继续用点
    play:
      path: stat.view
      default: 0
max_pages: 1
```

`container` 和每个字段都是点路径；字段可选 `path` / `regex` / `default` / `replace`。
`container` 也可以指向**单个对象**（例如视频详情接口的 `data`），这时按一条数据处理。
JSON 源不支持 `next` 与 `detail`（配置了会直接报错）；翻页有两种写法：

- `start_urls` 里的 `{page}` 占位符（`max_pages > 1` 时必须写）；
- `cursor` 游标：从响应里取下一页游标，填回 `{cursor}`：

```yaml
source: json
start_urls:
  - "https://api.example.com/items?cursor={cursor}"
cursor:
  path: data.cursor.next        # 下一页游标在响应里的点路径
  start: "0"                    # 第一页的游标
  end_path: data.cursor.is_end  # 可选：为 true 时停止
max_pages: 10
```

游标为空、`0`、`false`、没有前进（和上一页相同）时自动停止；`max_pages`
仍是硬上限。`cursor` 与 `{page}` 不能同时使用。B 站 `x/v2/reply/main`
这类接口就是游标式：`path: data.cursor.next`、`end_path: data.cursor.is_end`。
限速、robots、重试和输出格式与 HTML 源一致。

**POST / JSON 请求体**：有些接口只收 POST。`request` 支持 `json` 或 `form`，
请求体里的占位符按页填（不做 URL 编码），页码 / 游标也可以只放请求体：

```yaml
source: json
start_urls:
  - "https://api.example.com/search"   # 网址里可以没有 {page}
request:
  method: POST
  json:
    keyword: "{keyword}"     # 关键词原样发送
    page: "{page}"           # 每页自动递增
    page_size: 20
list:
  container: data.list
  fields: {id: id, title: title}
max_pages: 5
```

`request.method` 目前支持 `GET` / `POST`；`POST` 不能与 `render: true` 同时使用
（浏览器只负责 GET 渲染）。重定向按 HTTP 语义处理：302 / 303 退化为 GET，
307 / 308 保留方法与请求体。

**多容器**：主列表和置顶 / 推荐位结构相同时，用 `list.containers` 一次抓完：

```yaml
list:
  containers:
    - "data.replies"
    - "data.top_replies"
  fields:
    rpid: rpid
    user: member.uname
```

HTML 源同样适用，写多个 CSS 选择器即可。同一个节点命中两个选择器只算一条；
JSON 源按"提取后的整行内容"去重，置顶项同时出现在两个数组里不会重复。

接口用 `code` 表示业务状态时（如 B 站的 `-352` 风控），如果没取到条目、且 `code`
不是 `0` / `200`，程序会按失败处理：日志和界面诊断条带上 `code` 与 `message`，
`check` 显示「失败」，`run` 退出码为 1。正常取到数据时不做这个判断，避免误伤
用 `200` 表示成功的接口。

JSON 源可以直接在站点表单里编辑：数据源切到「JSON 接口」，容器改成 `data.list`
这样的点路径；翻页、详情、浏览器渲染与点选会自动收起。站点表格里的浏览器
点选仍然只面向 HTML 源。

### 站点参数（可写在 `defaults` 里，也可在单个站点覆盖）

| 键 | 默认 | 说明 |
|---|---|---|
| `start_urls` | 必填 | 起始地址，字符串或列表 |
| `source` | `html` | `html` 用 CSS 选择器；`json` 用点路径 |
| `list` | 必填 | `container` + `fields`；多容器用 `containers: [a, b]`（与 `container` 二选一）；JSON 源容器写 `$` 表示根数组 / 根对象 |
| `request` | GET | `{method, json / form}`；`method` 支持 GET / POST，请求体占位符按页填 |
| `next` | 无 | `{selector, attr}`；不配就只抓一页 |
| `detail` | 无 | `{url_from, fields}`；`url_from` 必须是列表字段 |
| `unique_by` | 空 | 去重字段列表；留空表示不去重 |
| `output` | `data/<站点key>` | 输出路径前缀，自动加 `.csv` / `.jsonl` |
| `delay` | `1.0` | 同域名请求最小间隔（秒） |
| `jitter` | `0.3` | 在 `delay` 上的随机抖动上限（秒） |
| `timeout` | `20` | 单次请求超时（秒） |
| `retries` | `2` | 失败重试次数（连接失败 / 429 / 5xx） |
| `respect_robots` | `true` | 是否遵守 robots.txt |
| `max_pages` | `1` | 翻页上限；HTML 源 `>1` 时必须配 `next`，JSON 源用 `{page}` 或 `cursor` |
| `cursor` | 无 | JSON 游标翻页：`{path, start, end_path}`，配合 `{cursor}` 占位符 |
| `render` | `false` | 是否用系统 Edge / Chrome 渲染 JS |
| `render_wait` | `0` | 渲染后再等多少毫秒 |
| `wait_selector` | 无 | 渲染时等待这个元素出现 |
| `wait_until` | `domcontentloaded` | 导航等待策略：`commit` / `domcontentloaded` / `load` / `networkidle`（网络空闲 0.5 秒） |
| `actions` | 无 | 列表页渲染后执行的动作，一行一条，见下方「页面动作」；需要 `render: true` |
| `detail_actions` | 无 | 详情页渲染后执行的动作，写法同 `actions`；需要 `detail` |
| `include_frames` | `false` | 渲染时把同源 iframe 的内容并回主文档（跨域 iframe 拿不到，跳过） |
| `include_shadow` | `false` | 渲染时把 Shadow DOM 的内容并回主文档，CSS 选择器可直接命中 |
| `header_preset` | `none` | 请求头预设：`none` / `chrome` / `api` / `mobile`；仍可叠加自定义 `headers` |
| `strict_delay` | `false` | `true` 时同域名全局排队，并发线程也按 `delay` 依次放行 |
| `max_consecutive_errors` | `8` | 连续 N 次页面失败就熔断结束本轮，避免站点不可用时空转 |
| `download` | 无 | 附件下载：`{url_from, dir?, name?, ext?, max_size?, min_size?, overwrite?, concurrency?}`，`url_from` 必须是字段名；`concurrency` 1–4 |
| `storage_state` | 无 | 登录态文件（Playwright JSON 结构：`cookies` + `origins.localStorage`）。`login` 生成的文件已 DPAPI 加密；HTTP 取 Cookie，render 连 localStorage 一起恢复。默认自动找 `data/<站点>.storage.json` |
| `login` | 无 | 账号密码自动登录：`{url, username, password, submit?, success?, captcha?}`；检测到验证码 / 2FA 会停止，交回人工登录 |
| `encoding` | 自动 | 强制编码，如 `gbk` |
| `headers` | 见默认 | 与默认请求头合并 |
| `user_agent` / `user_agents` | 随机 | 指定单个 UA，或 UA 池 |
| `variables` | 空 | 自定义占位符的默认值，如 `{oid: "123"}`；`start_urls` 里写 `{oid}`，界面会自动出现输入行并在本次会话内记住，命令行用 `--var oid=...` 覆盖 |

## 常见站点怎么配

**0. 不想手写选择器**：GUI「新建站点」→ 填起始 URL →「从网址自动识别列表」。

程序会抓一次页面，列出几个候选容器（命中条数、推断出的字段、样例值），选一个套用即可；
同时会尝试识别「下一页」。识别是启发式的，套用后建议点「检查选择器」确认条数，再手动微调。

不能识别的典型情况：列表由 JS 渲染（先勾选 JS 渲染再试）、每条数据没有统一外层标签、
或页面本身是 JSON 接口（当前只解析 HTML）。

**1. 只要列表，不要详情**：删掉 `detail` 和 `unique_by` 里对详情字段的引用即可。

**2. 链接是相对路径**：不用管，`attr: href` 会按页面地址自动补全。

**3. 图片懒加载**：`attr: data-src`（同样会转绝对 URL）。

**4. 值在属性里**：`attr: title`、`attr: data-id`、`attr: class` 都可以。

**5. 值需要清洗**：例如评分 `class="star-rating Three"`，配 `attr: class` + `regex: "(One|Two|Three|Four|Five)"`。

**6. 多页且没有"下一页"链接**：把每个列表页都写进 `start_urls`，`max_pages: 1`。

**7. JS 渲染页**：

程序不打包浏览器，直接用系统已装的 Microsoft Edge 或 Google Chrome（Windows 11 自带 Edge）。也可以把 `render: true` 只写在需要渲染的站点上，其他站点仍走 `requests`。

```yaml
    render: true
    wait_until: load               # commit / domcontentloaded / load / networkidle
    wait_selector: "div.product"   # 等数据出现再取 HTML
    render_wait: 500               # 或者再多等 0.5 秒
```

补充：

- `networkidle` 表示连续 0.5 秒没有新的网络请求；长轮询页面可能一直不空闲，建议改用 `wait_selector`
- 登录后才有内容时：优先用 `login` 命令（打开浏览器手动登录，自动保存 `data/<站点>.storage.json`）；也可以把浏览器扩展导出的 `storage_state` JSON 放到本机，配置 `storage_state: state/demo.json`
- 浏览器路径不是默认安装位置时，启动前设置 `WEBCRAWLER_BROWSER` 环境变量
- `render: true` 的页面会强制串行抓取，因为一个浏览器页面同一时间只能处理一个导航

> 上 JS 渲染之前，先在浏览器 F12 → Network 里找 XHR/JSON 接口。
> 很多“必须渲染”的页面其实有一个直接返回 JSON 的接口，请求它更快更稳。

**8. 内容要点一下 / 滚一下才出来（页面动作）**：

有些列表首次只渲染几条，剩下的要点「加载更多」或滚到底才补上。给站点加
`actions`，渲染完成后程序会先做一遍动作，再取 HTML：

```yaml
    render: true
    actions:
      - click "#load-more" x3 wait 1.2   # 点 3 次，每次等 1.2 秒
      - scroll bottom                    # 再滚到底，触发懒加载
      - wait 0.8                         # 给异步请求留点时间
    detail_actions:
      - click ".tab-reviews"             # 详情页先切到「评论」标签
      - scroll bottom x2 wait 0.5
```

一行一条，动作后面可以跟 `xN`（重复次数）和 `wait 秒`（每次之后等待），顺序不限；
也可以写成映射：

```yaml
    actions:
      - {action: click, selector: ".load-more", repeat: 3, wait: 1.2}
```

| 动作 | 作用 |
|---|---|
| `click <选择器>` | 点一下元素（会先滚动到可视区域） |
| `hover <选择器>` | 鼠标移上去，展开悬停菜单 |
| `type <选择器> <文字>` | 往输入框里填字，触发 `input` / `change` |
| `press <按键>` | 在当前焦点按键：`Enter` / `Tab` / `Escape` / `ArrowDown` / `Space` 等 |
| `scroll [bottom\|top\|<像素>]` | 滚到页面底部 / 顶部，或滚动指定像素 |
| `wait <秒>` | 单纯等待 |
| `waitfor <选择器>` | 等元素出现再继续（`timeout 15` 改超时，默认 10 秒） |

规则：

- 选择器里有空格（如 `div.card > a`）要加双引号：`click "div.card > a"`
- 找不到元素只记一条警告并跳过这条动作的剩余重复，不会让整页抓取失败
  （「加载更多」点到最后按钮消失是正常的）
- 无限流可以写 `scroll bottom stable x20 wait 0.6`：反复滚到底，页面高度
  不再增加时提前停止，不用猜该滚几次
- `waitfor` 用于「点了之后要等某个区块出现」：`waitfor ".list" timeout 15`
- 单页最多 20 条动作、单条最多重复 20 次、整组动作最多 90 秒；超时后
  剩余动作跳过、继续抓取
- 界面站点编辑器的「页面动作 / 详情页动作」就是这两个键，填了会自动打开 JS 渲染
- 只会做点击 / 滚动 / 输入这类页面操作，不执行任意 JS，也不碰验证码

**9. 结构不规整，CSS 选不到（XPath）**：

字段和容器都可以写 `xpath:` 前缀，例如「取第 2 个兄弟节点」「取某个文本等于 X 的父节点」这类
CSS 表达不了的结构：

```yaml
    list:
      container: "xpath://div[@class='row' and .//span[text()='标题']]"
      fields:
        title: "xpath:.//b"
        link:
          selector: "xpath:.//a"
          attr: href
        price: "xpath:.//span[starts-with(@class,'price')]/text()"
```

XPath 结果可以是元素，也可以是 `text()` / 属性字符串；`attr: href` 等规则照常生效。
渲染时如果内容在 iframe 或 Shadow DOM 里，加上 `include_frames: true` /
`include_shadow: true`，程序会把它们的内容并回主文档，原 class 选择器继续可用。

**10. 下载附件（PDF / 图片 / 压缩包）**：

```yaml
    list:
      container: "div.item"
      fields:
        title: "h2"
        file:
          selector: "a[href$='.pdf']"
          attr: href
    download:
      url_from: file            # 必须是上面的字段名
      dir: data/files           # 相对程序目录；也可写绝对路径
      name: "{title}"           # 命名模板，支持字段与 {index}
      max_size: 20480           # KB，单个文件上限（默认 20 MB）
      min_size: 1024            # 小于该字节数跳过（可选）
      overwrite: false          # 同名文件默认加 _2 后缀
      concurrency: 2            # 并发下载 1–4（默认 1），失败重跑按 Range 续传
```

下载走与抓取相同的登录态 / 代理 / UA 与限速，并遵守 robots；写入用 `.part`
中转，中断后下次运行能按 HTTP Range 续传；失败只记统计，不影响条目落盘。
运行摘要会多一行「附件下载 N 个（X MB）· 续传 M · 失败 K」。

## 接口识别：HAR 导入与 probe

很多「必须渲染」的页面，数据其实是页面自己调的一个 JSON 接口。直接抓接口比
渲染整页快得多、稳得多，也不会因为改版丢了样式选择器。这一节的两个命令都做同一件事：
**把浏览器已经成功发出的请求，变成 `source: json` 的站点配置**。

### 方式一：HAR 导入（推荐，能带登录态）

1. 浏览器里正常打开页面、登录、点到列表出来；
2. F12 → Network → 右键任意请求 → **Save all as HAR with content**；
3. 导入：

```powershell
# 先看有哪些 JSON 接口候选
WebCrawler.exe --cli har capture.har --filter api.example.com

# 选第 1 个候选写成站点 my_api（URL 上的页码会变成 {page}，页数上限 3）
WebCrawler.exe --cli har capture.har --write my_api --pages 3

# 只想先看看生成的 YAML，不写进 sites.yaml
WebCrawler.exe --cli har capture.har --out my_api.yaml
```

### 方式二：probe 捕获（不用导 HAR）

```powershell
# 打开页面，等 3 秒，捕获它发出的 XHR / fetch JSON 接口
WebCrawler.exe --cli probe "https://example.com/list" --wait 3

# 选中第 2 个候选写成站点
WebCrawler.exe --cli probe "https://example.com/list" --wait 3 --index 2 --write my_api
```

界面里也有入口：站点编辑器 →「识别接口（XHR）」，捕获后会弹出候选列表，
选一个就自动把「数据源 = JSON 接口、容器、字段、请求头、POST 体」填进表单。

### 生成出来的配置长这样

```yaml
my_api:
  name: 接口 my_api
  start_urls: ["https://api.example.com/list?page={page}&size=20"]
  source: json
  max_pages: 3
  list:
    container: data.list
    fields:
      id: id
      title: title
      owner.name: owner.name
      stat.view: stat.view
  headers:
    x-sign: "abc"
    accept: "application/json"
  request:
    method: POST
    json:
      page: "{page}"
      size: 20
  output: data/my_api
```

自动识别的规则：

- 在响应 JSON 里找对象数组，取元素最多、字段最全的那个；根就是数组时容器写 `$`；
- 标量字段直接取，嵌套对象展开成 `owner.name` 这种点路径，每层最多 15 个字段；
- URL 里 `page` / `pn` / `pageNum` / `current` 等分页参数换成 `{page}`，
  POST 体里同名字段也会换成 `{page}`，并自动把 `max_pages` 设成 `--pages`；
- 保留 `x-*` 签名头与 `accept` / `referer` / `origin` / `content-type` 等必要请求头；
- **Cookie / Authorization 默认不写进配置**——登录态建议用 `login` 或账号库
  （DPAPI 加密），确实需要时再加 `--secrets`，注意那会把明文凭证写进 `sites.yaml`。

边界：签名（WBI 之类）不会逆向；HAR 里没有响应正文（导出时没勾 content）、
`base64` 压缩响应、非 JSON 响应都会跳过。需要点击才发请求的页面，先用 HAR
方式（在浏览器里点一遍再导出）最稳。

## 实验功能（1.38.0）

三个还在验证阶段的能力，默认都不开；配置写错会在启动时报错，不会静默失效。
接口与落盘格式可能在后续版本调整，正式使用前建议先小规模试跑。

### 结构化字段源：`jsonld:` / `meta:` / `microdata:`

字段选择器除了 CSS 与 XPath，还能直接读页面级结构化数据（很多站点为了 SEO 都会写）：

| 写法 | 取什么 | 例子 |
|---|---|---|
| `jsonld:headline` | JSON-LD 点路径，数字段表示数组下标 | `jsonld:author.name`、`jsonld:@graph.0.name` |
| `meta:og:title` | `<meta property / name / itemprop>` 的 content | `meta:description`、`meta:og:image` |
| `microdata:name` | schema.org 微数据的 `itemprop` 值 | `microdata:datePublished` |

- 结构化字段永远按整页找，写在容器字段里也能读到；
- 相对地址自动补成绝对地址，坏 JSON-LD 直接跳过，不会让整页失败；
- 配 `multiple: true` 可以把多作者 / 多图片收成列表。

### sitemap 模式：把 sitemap 当页面列表

```yaml
sitemap:
  url: https://example.com/sitemap.xml
  follow_index: true      # 递归跟 sitemapindex（默认 true）
  max_urls: 200           # 最多抓多少页（默认 200）
  include: "/post/"       # 只抓地址里含这段的
  exclude: "/tag/"        # 跳过含这段的（优先于 include）
```

- 每个 URL 当一页、用 `list` 的容器与字段抽取，**不再翻页**；这种模式下 `max_pages` 不生效，
  页数上限看 `max_urls`；
- 支持 `.xml.gz`、GBK 编码与 `sitemapindex` 递归；单个 sitemap 失败只跳过并告警；
- 配了 `sitemap` 后 `start_urls` 可以省略。界面会把「页数上限」输入框置灰并显示 `sitemap.max_urls`，
  站点库卡片和定时任务窗口显示的也是这个值；要调整请改 YAML；
- 省略 `start_urls` 时，选择器检查默认取 Sitemap 中第一个符合过滤条件的内容页。命令行可用
  `check --url` 指定样例页；界面点选会复用最近一次检查打开的页面，没有检查结果时提示填一个样例页；
- 命令行临时试：`python -m crawler run 站点 --sitemap https://example.com/sitemap.xml`

### 正文与 Markdown：给大模型准备的两列

```yaml
extract:
  main: true          # 写 _text（正文纯文本）
  markdown: true      # 再写 _markdown（标题 / 链接 / 列表 / 代码 / 表格）
  min_chars: 200      # 正文太短的页面不写这两列
```

- 有 `detail` 时从详情页取，没有 `detail` 时从当前页取（适合「一页一篇」的 sitemap 站点）；
- 先剔除导航 / 页脚 / 侧栏 / 脚本，再按文本量与标点密度选正文容器；
- 单条上限：`_text` 20000 字符、`_markdown` 40000 字符，避免把 CSV 撑爆；
- 命令行临时开：`--extract`。

> 请在 YAML 里编辑 `sitemap` 和 `extract`。站点编辑器保存时会保留这两个配置项。

## 站点模板市场

内置 8 个可直接跑的模板：名言 / 书店练习站（静态页）、GitHub / Stack Overflow /
Hacker News 搜索（JSON 关键词）、B 站搜索 / 热门、XPath 版名言（演示 `xpath:`）。
每个模板都带分类、说明、标签和「需要哪些变量」，添加前会完整校验。

```powershell
# 看全部模板（--json 给程序读）
WebCrawler.exe --cli templates list
WebCrawler.exe --cli templates list --category 视频

# 看某个模板的完整 YAML
WebCrawler.exe --cli templates show quotes

# 添加到站点配置：默认 key 用模板 id，输出前缀自动改成 data/<key>
WebCrawler.exe --cli templates add quotes
WebCrawler.exe --cli templates add bilibili_search --key bili_cat
WebCrawler.exe --cli templates add quotes --keep-existing   # 同名不覆盖
```

界面入口：站点库 → 右上角「模板市场」。左侧搜索 / 分类过滤，右侧看说明和
完整 YAML，点「添加到站点」填个 key 即可；添加完主界面会自动刷新并选中新站点。

### 模板文件格式

```yaml
id: my_blog                    # 字母/数字/下划线，不能和已有模板重名
name: 我的博客
category: 静态站
description: 列表 + 翻页
tags: [静态页, 翻页]
requires: [keyword]            # 可选：需要运行时填的变量
site:                          # 下面是原样的站点配置
  start_urls: ["https://example.com/?q={keyword}&page={page}"]
  list:
    container: "div.post"
    fields:
      title: "h2"
      url: {selector: "a", attr: href}
  next: {selector: "a.next", attr: href}
  max_pages: 3
  output: data/my_blog
```

### 导入 / 导出

```powershell
# 把现有站点导出成模板（带当前所有选择器 / 请求头 / 最新高级项）
WebCrawler.exe --cli templates export quotes my_quotes.yaml

# 从本地文件或 URL 导入模板，存到 data/templates/<id>.yaml
WebCrawler.exe --cli templates import my_quotes.yaml
WebCrawler.exe --cli templates import https://example.com/templates/my_quotes.yaml
```

用户模板放在 `data/templates/`，同名 id 会覆盖内置模板；界面里「打开模板目录」
可以管理这些文件。模板只搬站点配置，不含账号 / 登录态 / 抓取结果，也不执行任何脚本。

### 离线站点包

站点包是带样本的模板：一个 zip 里有 `site.yaml`（模板，或只含一个站点的配置）、`fixtures/` 下的 HTML / JSON，以及 `README.md`。导入后站点写进 `sites.yaml`，样本写到 `data/fixtures/<站点>/`，抓取读本地文件，不访问原网站，也不执行包里的脚本。

```powershell
# 试仓库里的示例包
python -m crawler templates import-pack examples/packs/quotes-offline.zip
python -m crawler run quotes_offline

# 把现有站点打成包。样本目录里放该站点会请求到的 HTML / JSON
python -m crawler templates export-pack demo quotes-offline.zip --fixtures tests/fixtures -c examples/sites.demo.yaml

# 站点已经配置了 fixtures 目录时可以不写 --fixtures
python -m crawler templates export-pack quotes_offline again.zip
```

界面在模板市场底部：「导入站点包…」「导出站点包…」。导出时如果站点还没有样本目录，会再问一次文件夹。

导入会把起始地址改成 `http://pack.invalid/<样本相对路径>`，并把间隔、抖动、重试设为 0、关闭 robots，避免离线回放还去访问原站。`pack.invalid` 不会真的发起连接。同名站点默认覆盖；`--keep-existing` 只跳过已有站点，也不替换它的样本。

## B 站公开接口怎么用

B 站的数据大多在公开 JSON 接口里，不需要浏览器渲染。项目内置 8 个预设，其中 7 个匿名可用，第 8 个是游标翻页示例：

| 站点 key | 内容 | 关键词 |
|---|---|---|
| `bilibili_search` | 视频搜索（BV 号、标题、UP 主、播放、弹幕） | 关键词 |
| `bilibili_ranking` | 全站热门排行榜 | 无 |
| `bilibili_popular` | 综合热门（按页翻） | 无 |
| `bilibili_video` | 单个视频详情（播放 / 点赞 / 投币 / 收藏 / 简介） | BV 号 |
| `bilibili_related` | 相关推荐列表 | BV 号 |
| `bilibili_comments` | 一级评论（rpid、用户、内容、点赞、楼中楼条数），支持 `{page}` 翻页 | 视频 BV 号或 aid |
| `bilibili_comment_replies` | 楼中楼（二级评论） | 主评论 rpid（视频号在「变量 oid」里） |
| `bilibili_reply_main` | 评论主接口，`next` 游标翻页示例（匿名通常 3 条且 `is_end=true`） | 视频 BV 号或 aid（变量 oid） |

```powershell
WebCrawler.exe --cli run bilibili_search --keyword 猫 --max-pages 1 --limit 20
WebCrawler.exe --cli run bilibili_video --keyword BV1GJ411x7h7
WebCrawler.exe --cli run bilibili_comments --keyword BV1GJ411x7h7 --max-pages 2
WebCrawler.exe --cli run bilibili_comment_replies --keyword 318675704769 --var oid=BV1GJ411x7h7
WebCrawler.exe --cli run bilibili_reply_main --var oid=BV1GJ411x7h7
```

`bilibili_comments` 的关键词就是视频号（BV 号或 aid），换视频只改关键词；
输出里的 `rpid` 列就是楼中楼的 `--keyword`。楼中楼还需要视频号，放在站点变量
`oid` 里：界面切到该站点会多出一行「变量 oid」，命令行用 `--var oid=...` 覆盖，
默认值写在 `sites.yaml` 的 `variables` 里。

`bilibili_reply_main` 是游标翻页的教学示例：匿名请求第一页就返回
`data.cursor.is_end=true`，通常只有 3 条；想翻更多需要先 `login` 保存登录态，
再带 `--storage-state` 运行。置顶评论在 `data.top_replies`，这条预设不包含。

![B 站楼中楼的变量输入](docs/bili-vars.png)

> 变量是可复用的通用能力：站点里声明 `variables: {oid: "117528072358675"}`，
> `start_urls` 就能写 `{oid}`；界面自动生成输入行，`--var` 在命令行覆盖。

几个已经踩过的坑，项目里都处理了：

- **buvid Cookie**：评论等接口没有 `buvid3` 会返回 `-352`。现在首次请求前自动从
  `/x/frontend/finger/spi` 获取并注入；自己配了 `Cookie` 时优先保留，只在缺失时补齐。
- **不要用 `wbi/search/type`**：不带 WBI 签名时它只返回 `v_voucher` 占位、0 条数据。
  搜索预设改用旧版 `/x/web-interface/search/type`，匿名可返回 20 条/页。
- **412 / 风控码**：HTTP 412 或 `code=-352/-403/-412/-799` 时会刷新匿名 Cookie、
  退避重试一次；仍失败会提示「调大 delay / 减少页数 / 换无签名接口」。
- **风控观测**：一轮里触发了几次风控、刷新了几次 Cookie，会写进日志、命令行摘要
  （`风控 : N 次（刷新 Cookie M 次）`）和界面 Toast，方便判断是不是该降频。
- **频率**：默认 `delay: 1.0`，B 站接口建议不低于 1 秒；不要开多页并发猛刷。
  `api.bilibili.com` 的 robots.txt 禁止全部路径，预设里显式 `respect_robots: false`
  只用于低频演示；正式使用请自行确认授权。
- **不做的事**：不登录、不绕验证码、不生成 WBI 签名；需要签名的接口请改用公开替代。

## 合规与礼貌

- 默认遵守 `robots.txt`，默认限速 1 秒 + 随机抖动
- 只抓公开页面；不内置登录流程、验证码绕过；代理池与 UA 轮换只是可选的网络配置，默认关闭，不改变 robots 与限速规则
- 代理池 / UA 轮换用于合法授权的采集场景，不要用它绕过封禁、压测接口或伪造 TLS 指纹
- 控制频率，别把对方服务器压垮；这也是最有效的"防封"手段
- 注意版权、站点服务条款和个人信息保护相关规定
- 练习优先用官方练习站：`quotes.toscrape.com`、`books.toscrape.com`、`scrapethissite.com`

## 排错

| 现象 | 常见原因 | 处理 |
|---|---|---|
| `check` 命中 0 条 | 选择器写错 / JS 渲染 / 内容在 iframe | 对照 Elements、看 Network、配 `render: true` |
| `render: true` 报「没有找到可用的浏览器」 | 系统没有 Edge / Chrome，或 `WEBCRAWLER_BROWSER` 路径写错 | 安装 Edge 或 Chrome；Windows 11 自带 Edge。非默认安装位置用环境变量指定 |
| 点选窗口打不开 / 启动后立即退出 | 浏览器被安全软件拦截，或企业策略禁用远程调试 | 先手动打开浏览器确认可用；受限环境需管理员放开 `--remote-debugging-port` |
| `networkidle` 一直超时 | 页面有长轮询、视频流等持续请求 | 改用 `wait_selector` 或 `wait_until: load` |
| 403 / 429 | UA、Referer、频率、Cookie | 补 `headers`、调大 `delay`、确认是否允许抓 |
| 乱码 | 站点用 GBK/GB18030 且响应头没写 charset | 配 `encoding: gbk` |
| 只抓到第一页 | 没配 `next` 或 `max_pages: 1` | 补 `next`、调大 `max_pages` |
| 某字段为空 | 该字段在详情页 / 在属性里 / 懒加载 | 用 `detail` 补、改 `attr`、换选择器 |
| CSV 中文乱码 | Excel 按 ANSI 打开 | 本项目已用 `utf-8-sig`，若仍异常用「数据 → 从文本导入」 |
| 证书错误 | 公司代理 / 自签证书 | 用系统证书或联系网络管理员，不建议全局关闭校验 |
| exe 启动报 `Could not create temporary directory` | onefile 需要先解压到 `%TEMP%`；临时目录不可写、被安全软件拦截，或 exe 带 **Low 完整性标签**导致进程被降权 | 先试 `icacls WebCrawler.exe /setintegritylevel Medium`，或把 `TEMP` 指到可写目录；长期方案是改用 `--onedir` 打包，或直接用源码运行 |

## 自己打包 exe

```powershell
.\build_exe.ps1
```

> 如果提示「禁止运行脚本」（PowerShell 默认执行策略是 Restricted），改用：
> `powershell -ExecutionPolicy Bypass -File .\build_exe.ps1`

脚本会创建虚拟环境、安装 PyInstaller，并生成：

| 产物 | 说明 |
|---|---|
| `WebCrawler\WebCrawler.exe` | 图形 + 命令行统一入口，单文件（约 21 MB）：双击开界面，`--cli` 走命令行 |
| `WebCrawler\config\`、`WebCrawler\examples\` | 可直接编辑的配置和示例 |
| `WebCrawler\assets\`、`WebCrawler\docs\` | 图标、角色素材、界面截图与交接说明 |
| `WebCrawler\installer\WebCrawler-setup-*.exe` | 安装包（仅构建机装有 Inno Setup 6 时自动生成） |

成品目录合计约 **23 MB**（exe 21.5 MB + 配置 / 素材 / 说明约 1.5 MB），不再有 `picker_deps`。

### 存档与转移

想整体保存一份、或换一台电脑继续用 / 继续改，用存档脚本一次打全：

```powershell
python tools\make_archive.py                  # 输出到项目上一级目录
python tools\make_archive.py --out D:\存档     # 指定输出目录
python tools\make_archive.py --no-extras      # 不带 design\ 与 .screenshots\（小 13 MB）
python tools\make_archive.py --no-git         # 不带 .git 历史（小 3.5 MB）
python tools\make_archive.py --full           # 完整快照：连 .venv\、data\、settings.json 一起打
```

- 产物名一眼能分清：`WebCrawler-<版本>-标准包-<日期>.zip`（给别人的干净包）与
  `WebCrawler-<版本>-全量包-<日期>.zip`（本机完整快照），解压后目录统一是 `WebCrawler-<版本>\`；
  同级再写 `.sha256.txt` 便于转移后校验，以及同内容的 `<包名>-说明.md`（不用解压就能看、也能一起发出去）；
- 包内自带 `ARCHIVE-README.md`（怎么用、目录说明、换电脑要重做哪三件事）和可直接双击的 `WebCrawler\`；
- 故意不带：`.venv\`、运行数据 `data\`、`settings.json`（含 MySQL 密码 / 代理池 / Webhook / API 令牌）、
  缓存与日志——前两项与机器绑定，后一项不该跟着包走；
- 解压后 `git status` 是干净的（包内说明已列进 `.gitignore`），可以直接接着提交；
- `--full` 是「本机完整快照」：额外带 `.venv\`（约 82 MB）、`data\`、`settings.json`——
  里面有**明文密钥**（数据库密码、Webhook、API 令牌），只在自己机器 / 加密盘之间转移，别公开分享；
  `.venv\` 与本机 Python 路径绑定，换机后按上面的步骤重建即可。

### 包体为什么从 128 MB 降到 23 MB

1.15.3 之前的点选与 JS 渲染由 Playwright 提供。Playwright 的 Python 包本身不大，但它依赖一个自带的 Node 运行时，仅 `node.exe` 就约 90 MB；打包脚本为了保留点选和 `render: true`，把这套依赖原样复制到 `WebCrawler\picker_deps\`，成品因此约 128.3 MB。

现在改为 `crawler/cdp.py`：直接启动系统已装的 Edge / Chrome，通过 DevTools 协议控制页面。浏览器本体由 Windows 提供，exe 里只多了一个纯 Python 的 `websocket-client`（约 0.2 MB），所以：

- 单 exe 仍约 21.5 MB，成品目录约 23 MB（含交接文档）
- 点选、JS 渲染、`wait_selector`、`storage_state` 能力都保留
- 不需要 `pip install playwright`，也不需要 `playwright install chromium`
- 点选和渲染仍然按需启动：普通静态抓取不会拉起浏览器

说明：

- onefile 模式首次启动会把依赖解压到临时目录，比源码启动慢 1~2 秒，属正常现象；启动画面用于遮住这段等待
- 单实例：重复双击 exe 会把已打开的窗口调到前台，不会启动第二个进程
- 改完代码要重新执行一次打包脚本才会生效
- 成品统一放在根目录的 `WebCrawler\` 文件夹，不再埋在 `dist\`；构建结束后会自动删除 `build\`、`*.spec` 与源码里的 `__pycache__`，只保留可分发文件和配置。需要现场排查时，可注释掉 `build_exe.ps1` 末尾的清理段
- 如果目标电脑限制临时目录，可把脚本里的 `--onefile` 换成 `--onedir`，生成免解压的文件夹版本
- 脚本最后会把 exe 的完整性标签设为 **Medium**。某些沙箱或安全软件会给构建产物打上 Low 标签，带 Low 标签的 exe 双击后进程也被降权，写不进 `%TEMP%`，启动时会报 `Could not create temporary directory`

### 可选：代码签名与安装包

```powershell
# 1) 代码签名：配置证书后，build_exe.ps1 会自动调用 signtool
$env:WEBCRAWLER_SIGN_CERT = "C:\certs\codesign.pfx"
$env:WEBCRAWLER_SIGN_PASSWORD = "证书密码"
.\build_exe.ps1

# 也可以填证书指纹，或按主题查找：CN=发布者名称
$env:WEBCRAWLER_SIGN_CERT = "A1B2C3..."

# 2) 安装包：安装 Inno Setup 6 后，脚本会自动编译 installer.iss
#    也可以手动执行：
ISCC.exe installer.iss
```

没有证书 / 没装 Inno Setup 时脚本会跳过对应步骤，不影响 exe 本身。

### 图标与版本信息

- 图形版、窗口、任务栏和安装包统一使用石墨底 + 酸柠檬放大镜图标；源文件在 `assets/theme/app.png` 与 `assets/theme/app.ico`
- 图标由 `tools/make_icon.py` 生成，根目录 `assets/app.ico` 是同一枚图标的回退副本；改图标后重新运行该脚本并重打包即可
- README 里引用的界面截图由 `tools/capture_ui.py` 生成：改完界面跑一次 `python tools/capture_ui.py` 就会更新 `docs/gui.png`，打包时自动复制到 `WebCrawler\docs\`
- 版本资源由 `version_gui.txt` 提供。右键 exe → 属性 → 详细信息，可以看到「文件说明」「产品名称」「文件版本」
- 版本号本身在 `crawler/__init__.py` 的 `__version__`，GUI 标题栏和 `WebCrawler.exe --cli --version` 都读它；改版本时同步 `version_gui.txt` 与 `installer.iss`

## 主题与素材授权

主窗口现在用纯色页面标题带，不再铺主视觉黑条。虚化立绘 `assets/theme/hero-blur.png`（由 `tools/make_hero_backdrop.py` 从 `design/source/hero-source.png` 生成）暂时留在仓库里，方便回退或给启动画面复用。

- 该立绘由用户提供、AI 生成；仅用于本地个人用途，不适用项目根目录的 MIT 许可
- 公开分发前请删除 `assets/theme/` 中的角色素材（`hero.png`、`hero-band.png`、`avatar.png`、`hero-blur.png`），或替换成自有素材；纯几何的应用图标可以保留
- 详细来源与使用限制见 [`assets/theme/NOTICE.md`](assets/theme/NOTICE.md)

要公开分发的话，只删角色素材即可；如果整个 `assets/theme/` 都删掉，把打包脚本的 `--icon` 改回 `assets\app.ico`，图标仍是同一枚放大镜。
程序找不到 `theme/hero-blur.png` 时会自动回退到纯石墨标题栏。
`assets/mascot.png` 是另做的原创「鲸鱼女仆」吉祥物，可随 MIT 代码一起分发。

## 测试

```powershell
python -m unittest discover -s tests -t . -v
```

- `test_config.py`：默认值合并、字段简写、各类错误配置是否在启动时报错
- `test_parser.py`：多值、正则、属性取值、相对链接、空白压缩、翻页链接
- `test_pipeline.py`：CSV 列顺序、列表序列化、去重、空结果也建文件、格式别名、SQLite 跨次去重
- `test_storage.py`：SQLite 唯一键、跨次持久化、按站点计数
- `test_mysql.py`：MySQL 标识符校验、长唯一键摘要、缺少连接配置时提前报错
- `test_spider.py`：起本地 HTTP 服务，完整走一遍翻页 + 详情页 + 去重 + 落盘；暂停 / 停止回调
- `test_runner.py`：命令行和界面共用的一轮抓取；条数上限、失败清单、快照，以及临时页数不写回站点配置
- `test_fetcher.py`：重定向逐跳检查 robots、`Crawl-delay` 记录与限速、代理池轮换与 UA 池切换
- `test_cdp.py`：浏览器路径选择、`WEBCRAWLER_BROWSER` 覆盖、启动参数与点选回调数据解析（不启动浏览器）
- `test_cli.py`：`check` 命中 0 条 / 出错时的退出码、SQLite / MySQL 写库失败的友好提示、环境变量端口回退
- `test_autodetect.py`：容器/字段/下一页识别、无 class 列表、导航区域排除、低填充率字段过滤
- `test_selector_check.py`：选择器校验的命中统计、样例和下一页解析
- `test_settings.py`：设置文件缺失 / 损坏 / 类型错误都回退默认值，扩展偏好（主题 / 缩放 / 代理池 / 历史）可原样读回，写入是原子的
- `test_preview.py`：单元格格式化、排序、关键字过滤、导出 CSV、500 行上限（无图形环境时自动跳过控件用例）
- `test_editor.py` / `test_wizard.py`：站点表单 → YAML 的读写往返与校验；编辑保存时会保留表单未覆盖的高级键（`headers`、`user_agent`、`wait_until`、`storage_state` 等）
- `test_settings_guide.py`：引导卡片折叠状态的持久化
- `test_launcher.py`：启动前的主题 / 动效偏好写入环境变量，坏设置文件不影响启动
- `test_update.py`：版本号比较与更新清单文案
- `test_login.py`：登录态保存 / 读取、域名过滤、过期 Cookie、HTTP 复用、自动续期回写
- `test_cookie_view.py`：`cookies` 命令的打码 / 明文 / JSON 输出、坏密文退出码、明细窗口切换与复制
- `test_retry.py`：详情页 / 列表页补跑、只追加不覆盖、SQLite / MySQL upsert
- `test_scheduler.py` / `test_scheduler_kinds.py`：任务命令拼装（含变量 / 登录态 / 类型）、频率校验、PowerShell 脚本
- `test_xlsx.py`：xlsx 结构、Pipeline 输出、`all` 展开、Excel 回写
- `test_urlfill.py`：`{keyword}` / `{page}` / 站点变量的替换与编码
- `test_multi_post.py`：多容器合并去重、POST JSON / 表单、请求体页码与游标、302 / 307 重定向
- `test_quality_snapshot.py`：字段填充率与报告文件、快照基线 / 新增 / 变化 / 损坏文件
- `test_config_check.py`：静态配置体检的警告项、`--strict` 与 `--json` 退出码
- `test_accounts.py`：账号加密存取、Cookie / storage_state / CSV 导入、主账号排序、自动登录与验证码停止
- `test_account_fallback.py`：401 / 登录跳转时切换备用账号，没有备用时报错
- `test_actions.py`：页面动作 DSL 解析 / 回环 / 执行与预算、配置校验、编辑器往返
- `test_login_takeover.py`：人工接管的成功 / 取消 / 无登录页分支、CLI `--takeover` 流程
- `test_history_health.py`：运行历史读写 / 过滤 / 裁剪，任务健康的状态判断与表格
- `test_api.py`：Bearer 鉴权、/health /sites /tasks /jobs、任务提交与参数校验、统计解析
- `test_config_io.py`：配置导出 / 合并 / 覆盖 / 跳过、坏配置不落盘
- `test_cli_admin.py`：`tasks` / `config` / `api` 命令与运行历史写入
- `test_har.py`：JSON 结构推断、HAR 解析、请求头过滤、页码模板、站点生成与 CLI 写回
- `test_advanced.py`：XPath 取值 / 容器 / 翻页、iframe / Shadow JS、附件下载与命名、熔断、请求头预设、编辑器往返
- `test_templates.py`：模板加载 / 覆盖 / 过滤、添加与导出、导入文件、CLI 与 GUI 流程
- `test_site_pack.py`：离线站点包导出 → 导入 → 不联网抓取、示例包、JSON 样本、路径越界与模板市场导入
- `test_patrol_download.py`：附件并发下载与断点续传、任务巡检任务的创建 / 校验 / 命令拼装、CI 与发布工作流 YAML 结构
- `test_experimental.py`：结构化字段（JSON-LD / meta / 微数据）、正文与 Markdown 提取、sitemap 解析与递归、sitemap 模式抓取、CLI 开关
- `test_mysql.py`：MySQL upsert（`ON DUPLICATE KEY UPDATE`）与无唯一键回退

### 系统体检

```powershell
python tools\health_check.py            # 打包版、干净目录、12 个预设、登录、账号、动作、接口捕获、HAR 导入、XPath、附件并发下载、熔断、实验功能、模板市场、任务健康、配置导出、API 令牌、API 余额、质量与变更历史、Excel
python tools\health_check.py --scheduler # 额外创建/执行/删除一个真实 Windows 计划任务
```

体检报告写到 [docs/health-check.md](docs/health-check.md)；计划任务检查会在结束后自动删除，不留系统任务。
外部站点偶发限流会隔几秒重试一次；域名无法解析（本地 DNS 或上游故障）会标记为「跳过」并写进报告，
不会把网络问题算成产品失败。

### 查 API 余额

```powershell
python tools\api_balance.py            # 表格输出
python tools\api_balance.py --json     # 给脚本 / 定时任务
python tools\api_balance.py --proxy http://127.0.0.1:7897
```

- 只调用官方只读接口 `GET /user/balance`，输出里 Key 只露前 6 位与后 4 位；
- Key 查找顺序：`--key` → 环境变量 `DEEPSEEK_API_KEY` → DSH 凭据
  `%USERPROFILE%\.dsh\.credentials.yaml` → 项目 `settings.json` 的 `llm_api_key`；
- 退出码：0 成功、1 请求失败、2 没找到 Key；余额接口只给「还剩多少」，
  消费明细要去 `platform.deepseek.com` 的用量页看。

## 设计说明

- **界面参考**：视觉语言参考《明日方舟：终末地》的设计解析，并进一步收敛为“石墨终端 + 纸面档案”的材料制度；当前外壳是静夜底色加《流浪地球》式的屏幕字（深玄底、发丝分割、加宽方正的拉丁标识与粗黑体中文标题），亮黄只承担信号职责（主按钮、焦点、当前项、运行中）。中文标题用 Noto Sans SC Bold（缺字回退微软雅黑 UI）；拉丁标识、页面小标题与大号读数用随包的 Michroma（加宽方正，Eurostile / Microgramma 一路），小读数用 Chakra Petch SemiBold，两款都是 SIL OFL 开源字体，文件与许可证在 `assets/fonts/`，启动时只以本进程私有方式载入（不装进系统、不要管理员权限）；界面正文仍是 Noto Sans SC 或微软雅黑 UI，等宽用 Cascadia Code；文件缺失时回退到 Bahnschrift / Segoe UI / Consolas，环境变量 `CRAWLER_BUNDLED_FONTS=0` 可关掉随包字体。子窗口统一石墨标题栏。主 / 次按钮略呈胶囊，但仍是桌面工具的密度。主窗口工作区与主视觉同一套卡片节奏：智能搜索单独成行，日志工具栏收成一条，结果预览在没有数据时用居中说明，而不是空表头。动效克制且可选：设置里的「动效强度」分关闭 / 简洁（默认：数字滚动、趋势线画入、卡片悬停、连线流动）/ 丰富（再加运行中呼吸、标题带扫光、轨道卫星、抽屉滑入），关闭系统动画或「减少动效」时一律停掉；「背景」分纯色 / 点阵（默认）/ 星轨，装饰只画在页边距、卡片缝隙、标题带与流水线画布里（窗口底板与标题带用同色 Canvas 实现），卡片仍是实底，选纯色即回到原样。
- **布局参考**：采集首页参考 [Resend](https://resend.com/) 的指标页：留白多，三张大号状态卡加一张整宽趋势，层级少，开始 / 停止始终在任务卡上。流水线参考 [Railway](https://docs.railway.com/quick-start) 的项目画布：点阵底、浮动卡片、折线连接，右侧抽屉放日志与活动；只做轻拖，不做无限缩放或节点编辑。两者都用实底加发丝描边，不模拟模糊或玻璃效果。
- **设计资源**：[Ignoredone 设计导航](https://www.ignoredone.space/)（明日方舟 / 终末地美术资源、字体库、图标库、情绪板、新手教程）；只借鉴信息组织与视觉语言，不直接搬运素材
- **为什么不用 Scrapy**：配置驱动的站点差异用不上 Scrapy 的调度器和中间件，反而增加理解成本。等需要大规模并发、分布式、失败队列时再迁移，本项目的配置结构可以平滑映射过去。
- **为什么列表页顺序、详情页可选并发**：列表页要顺序翻页并解析下一页，逻辑简单、日志清晰；耗时大头通常是一页一页的详情请求，所以只让详情按 1–4 路并发，输出仍按列表顺序合并。每个并发线程各自按间隔请求，robots 的 `Crawl-delay` 是全局限速，不会被并发绕过。
- **为什么边抓边写**：每条 `flush`，按 Ctrl+C 也不丢已抓数据。
- **为什么固定列顺序**：`field_names` 在抓取前就确定，CSV 不会因为某条记录字段缺失而错列。
- **为什么把界面拆成 `ui` 包**：原来一千多行的 `gui.py` 同时管配色、控件、设置和抓取流程，加个功能得把整个文件读一遍。拆成 theme / widgets / settings / preview / palette / app 后，每块只负责一件事；`gui.py` 只剩一行导入，旧的 `from crawler.gui import main` 继续可用。

## 想继续扩展

- 多区域且字段结构不同的列表：`list.containers` 共用一套 `fields`；两段结构差异大时仍建议拆成两个站点
- 定时任务：Linux 服务器可以继续用 cron 调用 `python -m crawler run quotes`
- JSON 接口：带签名的接口（WBI 等）不在项目范围，优先找公开 / 免签名端点
