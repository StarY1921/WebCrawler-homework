# 更新日志

记录每一次面向使用者的改动，方便回溯「哪一版改了什么、为什么改」。

格式参考 Keep a Changelog：按版本与日期分组，每条改动归入
**新增 / 变更 / 修复 / 验证** 四类，一行一条，先写结论再写原因。
版本号跟 `crawler/__init__.py` 的 `__version__` 保持一致；未发布的改动
先放在「未发布」，发版时再改成版本号与日期。

过程记录与决策另见 `DEVLOG.md`：每轮一条，写目标、取舍、验证和下一步，
供上下文压缩或换会话时接手；本文件只保留对使用者可见的结果。
版本号按 SemVer 2.0.0：不兼容改动进 MAJOR，新能力进 MINOR，修复进 PATCH。

## [未发布]

### 修复

- 大批量采集导出 Excel 时按行暂存数据，减少内存占用。新工作簿完整写出后才替换旧文件，导出写入失败时仍可打开上次的结果。

## [1.38.4] - 2026-11-20

> 修复 Release 构建在 CI 上继续失败：`build_exe.ps1` 引用的 `assets/theme/app.ico` 与
> `splash.png` 是本地生成、被 `.gitignore` 排除的，CI 检出后这两个文件不存在，
> PyInstaller 直接返回非 0，脚本随即 `throw "打包失败"`。

### 修复

- `build_exe.ps1`：图标缺失时退回仓库内的 `assets/app.ico`，启动画面缺失时跳过 `--splash`，
  不再因为本地素材缺失而整个打包失败（构建日志会写明用了哪个回退）。
- `launcher_gui.py` / `ui/app.py`：关闭启动画面前先检查 `_PYI_SPLASH_IPC`；没有启动图的构建
  不再往 stderr 打 `pyi_splash` 的报错，命令行输出保持干净。

### 验证

- 模拟 CI（临时移走两个主题素材）重新打包：构建成功，日志打出回退提示，产物
  `--cli --version` / `--smoke` 正常且 stderr 干净；
- 恢复素材后再打一次，本地产物仍使用主题图标与启动画面；
- 673 个离线测试通过、ruff 全绿；打包版 `--cli --version` 输出 `1.38.4`；
- 系统体检 45 项：43 项通过、2 个外网预设 DNS 跳过。

### 说明

- CI 构建的 exe 使用回退图标、且没有启动画面（主题素材不进仓库）；
  本地 `build_exe.ps1` 打出来的仍是完整主题版本。

## [1.38.3] - 2026-11-20

> 修复 Release 工作流打包失败：`build_exe.ps1` 原本是 UTF-8 无 BOM，英文 Windows 上的
> PowerShell 5.1 按 cp1252 解码，中文 UTF-8 字节里的 `0x93 / 0x94` 被当成智能引号 `“ ”`，
> 脚本直接解析失败（`Missing closing '}'`）。本地是 cp936，所以一直没暴露。

### 修复

- `build_exe.ps1`、`tools/check.ps1` 存成 **UTF-8 with BOM**：PowerShell 5.1 遇到 BOM 才按
  UTF-8 解码，中文不会再被拆成引号；两个脚本的运行方式不变。
- 新增回归测试：仓库内所有含非 ASCII 的 `.ps1` 必须带 UTF-8 BOM。

### 验证

- 模拟英文 runner（cp1252 解码 + PS 5.1 解析器）：修复前
  `PARSE FAIL … The string is missing the terminator`，修复后 `PARSE OK`；
- 673 个离线测试通过（新增 1 个脚本编码用例）；ruff 全绿；
- 本地重新执行 `build_exe.ps1` 打包成功，打包版 `--cli --version` 输出 `1.38.3`、`--smoke` 0；
- 系统体检 45 项：43 项通过、2 个外网预设 DNS 跳过。

### 说明

- `1.38.2` 的 tag 里脚本仍然没有 BOM，那个 Release 构建会继续失败；以 `1.38.3` 为准。

## [1.38.2] - 2026-11-20

> 修复 GitHub Actions 上的 2 个测试失败：英文 Windows 被重定向的 stdout 是 cp1252，
> 打印中文 / emoji 会抛 `UnicodeEncodeError`。本地控制台是 cp936，所以一直没暴露。

### 修复

- CLI 启动时把被重定向的 stdout / stderr 切到 UTF-8（`errors="replace"`）：
  管道、日志、CI 里打印中文不再崩；真实控制台在 Python 3.6+ 本来就是 UTF-8，不受影响。
- CI 工作流加 `PYTHONUTF8: "1"` 与 `PYTHONIOENCODING: "utf-8"`，
  让测试、子进程与日志都按 UTF-8 跑。
- 新增回归测试：把 stdout 换成严格的 cp1252 流后，`check-config` 仍能正常输出中文。

### 验证

- 672 个离线测试通过（新增 1 个编码回归用例）。
- 用 `PYTHONIOENCODING=cp1252` 复现原 CI 场景：修复前 `FAILED (errors=2)`，
  修复后 `Ran 672 tests … OK`。
- ruff 全绿；打包版 `--cli --version` 输出 `1.38.2`，`--smoke` 退出码 0。
- 系统体检 45 项：43 项通过、2 个外网预设因本地 DNS 跳过。

## [1.38.1] - 2026-11-20

> 补丁版：加一个查 API 余额的小工具，并把余额挂进系统体检，顺手把 1.38.0 的实验功能
> 文档补齐。

### 新增

- `tools/api_balance.py`：只读查询 DeepSeek API 余额（`GET /user/balance`），
  支持表格 / `--json` / `--proxy`；Key 自动按「`--key` → 环境变量 → DSH 凭据 →
  项目 settings」顺序查找，输出只露头尾。
- 系统体检新增「API 余额」一项（共 45 项）：没配 Key 或网络不通时标记为跳过，
  不把网络问题算成产品失败。

### 变更

- README 补「查 API 余额」小节，目录树与体检命令说明同步。

### 修复

- 无产品代码改动；1.38.0 的 `sitemap` 模式在体检里暴露的 `get_bytes` 返回值问题
  已在 1.38.0 内修复（本版体检会覆盖到）。

### 验证

- 671 个离线测试通过，ruff `All checks passed`。
- 余额工具实测：`sk-d4e…4d56`（DSH 凭据），CNY 29.54（充值 29.54 / 赠送 0.00）。
- 打包版 `--cli --version` 输出 `1.38.1`，`--smoke` 退出码 0。
- 系统体检 45 项：43 项通过、2 个外网预设因本地 DNS 跳过。

## [1.38.0] - 2026-11-20

> 实验性功能版本：从主流爬虫项目（Crawlee / Scrapy / Firecrawl / Trafilatura）的方向里
> 挑了三件本地能验证、对真实站点有用的能力——结构化字段、sitemap 页面列表、
> 正文与 Markdown 两列。全部默认关闭，配置写错会直接报错。

### 新增

- 结构化字段源：选择器支持 `jsonld:路径`、`meta:键`、`microdata:属性`，直接读页面里的
  JSON-LD / OpenGraph / schema.org 微数据；相对地址自动补全，坏 JSON-LD 跳过，
  配 `multiple` 可收多值。
- sitemap 模式：站点配 `sitemap: {url, follow_index, max_urls, include, exclude}` 后，
  把 sitemap 列出的网址逐个当一页抽取、不再翻页；支持 `sitemapindex` 递归、`.xml.gz`、
  GBK 编码；配了 sitemap 后 `start_urls` 可以省略。
- 正文提取：`extract: {main, markdown, min_chars}` 给每条数据补 `_text` 与 `_markdown`
  两列（有 `detail` 从详情页取，没有就从当前页取），先剔导航 / 页脚 / 脚本，
  再按文本量与标点密度选正文容器。
- 命令行开关：`run --sitemap URL`、`run --extract`，临时试跑不用改 YAML。
- 系统体检新增「实验：sitemap 模式」「实验：结构化字段与正文列」两项（共 44 项）。

### 变更

- 站点编辑保存时允许没有 `start_urls`（前提是该站点已有 `sitemap` 配置）；
- 原理·代码导读里 `extract` 的签名同步到新版本；
- 实验期行为：sitemap 模式下 `max_pages` 不生效，页数上限改用 `max_urls`；
  界面站点编辑器还没有 `sitemap` / `extract` 的输入框，需要在 YAML 里写
  （保存不会丢这两个键，但界面上看不到）。

### 修复

- 无抓取主链路改动；结构化字段的 `_document` 兜底让写在容器里的字段也能读到页面级数据。

### 验证

- 671 个离线测试通过（新增 27 个：结构化字段、正文 / Markdown、sitemap 解析与递归、
  sitemap 模式抓取、CLI 开关）。
- ruff `All checks passed`、compileall 通过；打包版 `--cli --version` 输出 `1.38.0`，
  `--smoke` 退出码 0，`--cli check-config` 12 个站点 0 错误。
- 系统体检 44 项：42 项通过、2 个外网预设因本地 DNS 跳过。

## [1.37.1] - 2026-11-20

> 补丁版：不碰抓取逻辑，把「交付与维护」这条线补齐——存档打包工具、能直接交接的
> 存档说明（含怎么升级、后续计划），以及 CI 的手动触发与超时保护。

### 新增

- `tools/make_archive.py`：一条命令打出可转移的存档，产出 zip、包内外两份说明与
  `.sha256.txt` 校验值；固定排除 `.venv`、运行数据 `data/`、`settings.json` 等
  与机器绑定或含密钥的内容。
- 存档说明 `ARCHIVE-README.md`（12 章）：怎么用、目录说明、故意没带什么、换电脑要重做
  哪三件事、校验状态、常见问题、**怎么升级**（成品 exe / 源码两条路径、兼容承诺、
  内置检查更新的清单格式）、**后续计划**（8 条待做按优先级、4 条明确不做、发版节奏、
  接手建议）。

### 变更

- CI 工作流：`ci.yml` 加 `workflow_dispatch`（Actions 页可手动跑）、`concurrency`
  （同分支新推送取消上一轮）、`timeout-minutes: 20`，测试日志去掉 `-v`；
  `release.yml` 构建 job 加 `timeout-minutes: 45`。
- README 新增「存档与转移」小节；`.gitignore` 忽略存档包内的 `ARCHIVE-README.md`，
  解压后 `git status` 保持干净。

### 修复

- 存档说明在压缩包外单独输出时改用字节写入，保证和包内那份逐字节一致
  （文本模式在 Windows 上会把换行改成 CRLF）。

### 验证

- 644 个离线测试通过，ruff `All checks passed`，compileall 通过。
- 打包版：`--cli --version` 输出 `1.37.1`，`--smoke` 退出码 0，
  `--cli check-config` 12 个站点 0 错误 0 警告。
- 存档实测：`testzip` 无损坏、包内外说明逐字节一致、解压后 `git status` 干净，
  包内 exe 直接可跑（版本 / 冒烟 / 体检命令均正常）。
- 系统体检 42 项：40 项通过、2 个外网预设因本地 DNS 跳过。

## [1.37.0] - 2026-11-19

> 让人值守的部分再少一点：附件下载支持并发与断点续传，定时任务多出「任务巡检」
> 类型，仓库补上 GitHub Actions 的 CI 与「打 tag 自动出包」。

### 新增

- 附件并发下载：`download.concurrency`（1–4，默认 1）用线程池并行拉附件；
  路径先预订再写入，同名冲突自动换后缀，失败只记账不影响条目落盘。
- 断点续传：下载先写 `.part`，中断后重跑带 `Range` 续传（服务器回 206 则追加、
  回 200 则重写），运行摘要多一项「续传 M」。
- 任务巡检：定时任务新增类型 `health`，每天检查运行历史与 Windows 计划任务，
  正常不打扰、异常才发 Webhook；CLI `tasks --create-task --webhook URL`
  （可选 `--task-time 09:00` / `--task-title 任务巡检`）一条命令注册，
  界面任务类型里有同名选项，巡检任务不需要站点与关键词。
- CI：`.github/workflows/ci.yml` 在 Windows 上跑 compileall + ruff + 644 个测试
  + 模板校验并上传产物；`release.yml` 在打 `v*` tag 时打包 exe 并发 Release。

### 变更

- 运行摘要与日志新增「附件下载 N 个（X MB）· 续传 M · 失败 K」一行。
- 体检新增「附件并发下载」等检查项，模板相关检查保留。

### 修复

- 并发下载时扩展名修正可能互相覆盖：改名与后缀预订收进同一把锁，按唯一后缀重试。
- 计划任务类型校验把 `health` 的告警条件误判为非法：改用 `HEALTH_ALERT_MODES`
  按类型分别校验。

### 验证

- 644 个离线测试通过（新增 12 个：并发下载 / 断续传、巡检任务的创建 / 校验 /
  命令拼装、工作流 YAML 结构）。
- ruff `All checks passed`；源码与打包版 `--smoke` 退出码 0；打包版
  `--cli --version` 输出 `1.37.0`，`tasks --create-task` 能注册并删除真实计划任务。
- 系统体检 42 项：40 项通过、2 个外网预设因本地 DNS 跳过。

## [1.36.0] - 2026-11-19

> 站点模板市场：把「常用站点怎么配」沉淀成模板。内置 8 个可直接跑的模板，
> 界面点一下、命令行一行命令就能加进站点配置；也能把现有站点导出成模板，
> 从文件或 URL 导入别人的模板。

### 新增

- 内置模板 8 个：名言 / 书店练习站、GitHub / Stack Overflow / Hacker News 搜索、
  B 站搜索 / 热门、XPath 版名言；每个带分类、说明、标签与「需要哪些变量」。
- 模板市场界面：站点库 →「模板市场」，左侧搜索 / 分类过滤，右侧看完整 YAML，
  一键添加站点并自动刷新主界面。
- CLI `templates`：`list`（`--json` / `--category`）、`show <id>`、
  `add <id> [--key] [--keep-existing]`、`import <文件|URL>`、
  `export <站点> <文件>`。
- 用户模板目录 `data/templates/`：同名 id 覆盖内置模板，界面可一键打开目录。
- 模板添加前用 `load_config` 完整校验，坏模板不落盘；添加时输出前缀自动改为
  `data/<key>`，避免和模板自带路径撞车。

### 变更

- 站点库头部新增「模板市场」入口；模板添加后主界面自动重载配置并选中新站点。
- README 新增「站点模板市场」一节（模板格式、导入导出、用户模板覆盖规则）。

### 验证

- 632 个离线测试通过（新增 18 个：模板加载 / 覆盖 / 过滤、安装与跳过、
  导出 / 导入、CLI 全流程）。
- 系统体检 42 项：新增「内置模板可加载」「模板添加到站点」两项；
  本次 40 项通过、2 个外网预设因本地 DNS 跳过。
- ruff `All checks passed`；源码与打包版 `--smoke` 退出码 0；
  打包版 `templates list` 看到 8 个模板；GUI 探针验证模板窗口与添加回调。

## [1.35.0] - 2026-11-19

> 抓取能力再加强：解析、下载、抗封禁三块一起补。XPath 对付不规整结构，
> iframe / Shadow DOM 内容可以并回主文档，附件（PDF / 图片）能直接下载归档，
> 请求头预设、严格限速与连续失败熔断让大批量运行更稳。

### 新增

- XPath 选择器：字段、容器、`next` 都支持 `xpath:` 前缀，CSS 表达不了的
  兄弟节点 / 文本匹配 / 属性过滤可以换 XPath；结果支持元素、`text()` 与属性字符串。
- 渲染合并：`include_frames` / `include_shadow` 把同源 iframe 与 Shadow DOM
  的内容拼回主文档，原 class 选择器继续命中；跨域 iframe 自动跳过。
- 附件下载：`download` 规则支持 `url_from` / `dir` / `name` 模板 / `ext` /
  `max_size` / `min_size` / `overwrite`；走登录态与限速，文件名去重，
  失败只记统计不影响条目落盘；CLI 摘要与 GUI 日志都会显示下载数量与体积。
- 请求头预设：`header_preset` 可选 `none` / `chrome` / `api` / `mobile`，
  补齐 `Sec-Fetch-*`、`Sec-Ch-Ua` 等常见声明头（不伪造 TLS 指纹）。
- 严格限速：`strict_delay: true` 让同域名请求全局排队，详情并发时也不会
  把 delay 拆成 N 份。
- 连续失败熔断：`max_consecutive_errors`（默认 8）达到就停止本轮并返回非零，
  摘要与运行历史写明熔断原因；避免站点整体不可用时继续空转。

### 变更

- GUI 站点编辑器新增「请求头预设 / 严格限速 / 合并 iframe / 合并 Shadow DOM /
  连续失败熔断」和「附件下载」一组字段，与 YAML 双向等价。
- 配置表与「常见站点怎么配」补充第 9、10 节（XPath、附件下载）。

### 验证

- 614 个离线测试通过（新增 20 个：XPath 取值 / 容器 / 翻页、JSON 结构、
  下载命名与去重、熔断、请求头预设、严格限速、GUI 表单往返）。
- 系统体检 40 项：新增「XPath 选择器」「附件下载」「连续失败熔断」三项本地
  端到端检查；本次 38 项通过、2 个外网预设因本地 DNS 跳过。
- ruff `All checks passed`；源码与打包版 `--smoke` 退出码 0；
  GUI 探针验证新增字段回填与收集。

## [1.34.0] - 2026-11-19

> 抓取能力加强：JS 页面里藏着的 JSON 接口可以直接变成站点配置。
> 浏览器导出的 HAR 或 probe 捕获的 XHR，都能自动推断容器、字段、分页参数
> 与请求头，生成可运行的 `source: json` 站点。

### 新增

- `har` 命令：读取浏览器 HAR（Network → Save all as HAR with content），
  分析其中的 JSON 响应，生成站点配置；支持 `--filter` / `--index` /
  `--write` / `--out` / `--pages` / `--secrets`。
- `probe` 命令：用系统 Edge / Chrome 打开页面，捕获页面自己发出的
  XHR / fetch JSON 响应并生成站点配置；支持 `--wait` 控制等待时间。
- 界面站点编辑器新增「识别接口（XHR）」按钮和候选选择窗口，选中后自动回填
  JSON 数据源、容器、字段、请求头与 POST 体。
- JSON 源的容器支持 `$`：表示响应根就是数组 / 对象（单条详情接口也能直接用）。
- 自动识别分页参数（`page` / `pn` / `pageNum` / `current` 等），
  URL 与 POST 请求体里的页码同时换成 `{page}`，`max_pages` 按 `--pages` 设置。
- 请求头处理：保留 `x-*` 签名头与 `accept` / `referer` / `origin` /
  `content-type` 等；Cookie / Authorization 默认不写入配置（登录态走
  login / 账号库），`--secrets` 才带上明文。

### 变更

- 生成的配置写回 `sites.yaml` 前会完整跑一遍 `load_config` 校验，
  不合法直接报错、不落盘。
- README 新增「接口识别：HAR 导入与 probe」一节；配置表的 JSON 容器补充 `$` 说明。
- 体检新增「接口捕获生成配置」「HAR 导入识别接口」两项本地端到端检查。

### 验证

- 594 个离线测试通过（新增 23 个：JSON 结构推断、HAR 解析、请求头过滤、
  页码模板、站点生成 / 写回、`har` 与 `probe` CLI）。
- 系统体检 37 项：新增的两项接口检查均在本地服务上真跑（probe 生成配置后
  再执行一次抓取，HAR 导入校验候选容器与条数）；本次 35 项通过、2 个外网
  预设因本地 DNS 跳过。
- ruff `All checks passed`；源码与打包版 `--smoke` 退出码 0；
  GUI 探针验证「识别接口」按钮、候选窗口与表单回填。

## [1.33.0] - 2026-11-19

> 把上一版的可观测数据接到界面上，并补上「没人看着也能报警」的闭环：
> 运行历史窗口与近 7 天汇总、任务健康 Webhook 巡检、API 只读监控页。

### 新增

- 运行历史窗口：界面「最近运行 → 全部」列出命令行 / 界面 / 计划任务 / API
  触发的每一轮（时间、来源、类型、站点、条数、失败、耗时），可按当前站点过滤。
- 「最近运行」卡片新增一行近 7 天汇总（轮数 / 条数 / 失败数），跑完自动刷新。
- 界面运行结束时也写 `data/run-history.jsonl`（来源记为 `gui`），
  与 CLI、计划任务、API 的记录汇总到同一份历史。
- 任务健康告警：`crawler tasks --webhook <地址> [--alert-on any|fail|stale|missing|never]`，
  有异常任务时发一条纯文本告警（飞书 / 企业微信 / 自定义端点），
  可以放进计划任务做每日巡检。
- API 只读监控页：浏览器打开 `http://127.0.0.1:8799/dashboard?token=<令牌>`
  即可看版本、运行中任务数、任务健康表与最近运行，每 30 秒自动刷新；
  页面数据仍走 Bearer 接口，不新增写操作。

### 变更

- 任务健康表、`tasks` 命令、API `/tasks` 与告警共用同一套状态判断。
- 测试退出前在主线程统一回收 Tk 对象，避免多线程测试触发
  `Tcl_AsyncDelete` 崩溃（测试基础设施改动，不影响运行时代码）。
- README 补充运行历史、任务健康告警与监控页用法；`/dashboard` 写进 API 端点表。

### 验证

- 571 个离线测试通过（新增 14 个：历史汇总、任务告警条件与正文、
  文本告警、`tasks --webhook`、监控页鉴权与内容）。
- 系统体检 35 项保持通过（33/33 + 2 个外网预设 DNS 跳过）。
- ruff `All checks passed`；源码与打包版 `--smoke` 退出码 0；
  GUI 探针验证运行历史窗口与近 7 天汇总。

## [1.32.0] - 2026-11-19

> 把「跑完就忘」补成「可观测、可调用、可迁移」：运行历史与任务健康面板、
> 本地 HTTP API、变更历史时间线、配置导入导出，外加两个页面动作增强
> （等待元素、滚动到底自动停）和登录态过期提醒。

### 新增

- 运行历史：每轮 `run` / `retry` / `refresh` 往 `data/run-history.jsonl`
  追加一条（时间、站点、条数、失败数、耗时、来源、任务名），最多保留 500 条。
- 任务健康：`crawler tasks` 打印定时任务的上次运行、条数、状态；
  `--check-system` 顺带核对 Windows 计划任务是否存在；`--json` 给程序读。
  状态包含正常 / 有错误 / 上次失败 / 未运行 / 超期未运行 / 计划任务不存在。
  界面「定时任务 → 任务健康」是同一张表。
- 本地 API：`crawler api` 启动只监听 `127.0.0.1` 的 HTTP 服务，Bearer 令牌
  首次启动随机生成并存 `data/api-token.txt`；提供 `/health` `/sites` `/tasks`
  `/history` `POST /run` `/jobs` `/jobs/<id>`。抓取在子进程里执行，
  任务记录写 `data/api-jobs.json`（最近 50 个）。界面「设置 → 本地 API」
  可启停、复制令牌、随程序启动。
- 变更历史：每轮比较追加 `<输出前缀>.changes.history.jsonl`（保留最近 100 轮）；
  变更窗口左侧时间线可逐轮回看。
- 配置导入导出：`crawler config export <文件>` / `config import <文件>`
  （`--keep-existing` / `--replace`）；导入前完整校验，坏配置不落盘。
  界面「设置 → 站点配置迁移」同款入口，导入后立即刷新站点列表。
- 页面动作新增 `waitfor <选择器>`（`timeout N` 默认 10 秒）与
  `scroll bottom stable xN wait S`（高度不再增加就提前停止，适合无限流）。
- 登录态三天内到期时，界面登录卡片显示「⚠ 即将过期（3 天内）」。

### 变更

- 计划任务命令会带上 `--run-source scheduled --task-name <任务名>`，
  运行历史据此按任务汇总；手工运行记为 `cli`，界面记为 `gui`，API 记为 `api`。
- 变更告警 / 差异窗口仍只报新增与变化；历史文件是追加式，不会覆盖旧轮次。
- README 新增「任务健康与运行历史」「本地 API」「配置导入导出」三节。

### 验证

- 557 个离线测试通过（新增 39 个：历史与健康、API 鉴权 / 端点 / 校验、
  配置导入导出、CLI 管理命令、waitfor / 稳定滚动）。
- 系统体检 35 项：新增「任务健康命令」「站点配置导出」「本地 API 令牌」
  「质量报告与变更历史」四项本地检查；本次执行 33 项通过、2 个外网预设
  因本地 DNS 跳过。
- ruff `All checks passed`；源码 `--smoke` 与打包版 `--smoke` 退出码 0。

## [1.31.0] - 2026-11-18

> 两个卡住「抓不全」的问题：懒加载页面需要先点一下才出内容，验证码登录
> 之前只能整个流程停下。本版给站点加了页面动作，并让账号登录可以人工接管。

### 新增

- 页面动作：`render: true` 的站点可配置 `actions`（列表页）与
  `detail_actions`（详情页），渲染后依次执行 `click` / `hover` / `type` /
  `press` / `scroll` / `wait`，再取 HTML。一行一条，支持 `x3` 重复与
  `wait 1.2` 等待，也可以写成映射。
- 找不到元素只记警告并跳过该动作的剩余重复，不中断整页抓取
  （「加载更多」点到最后自然会消失）。
- 界面站点编辑器新增「页面动作 / 详情页动作」两个输入框，与 YAML 双向等价；
  填了动作会自动打开 JS 渲染。
- 登录接管：自动登录遇到验证码 / 短信 / 扫码时，账号窗口可点「人工接管」，
  打开可见浏览器由本人完成登录，完成后把这份账号的 Cookie + localStorage
  加密存进账号；也可以提前手动点。
- CLI `accounts login <站点> <账号> --takeover`：同上，终端按 Enter 表示完成；
  `--timeout` 控制最长等待（默认 300 秒）。

### 变更

- 账号自动登录失败时，界面会询问「现在人工接管吗」，不再只提示去跑 `crawler login`。
- `check-config` / 配置校验新增动作规则检查：动作必须在 `render: true` 下使用，
  JSON 接口源与缺少 `detail` 的 `detail_actions` 会直接报错。

### 验证

- 518 个离线测试通过（新增动作解析 / 执行 / 配置接入 / 编辑器 / 接管流程 35 个）。
- 系统体检 31 项：新增「页面动作点击加载更多」本地端到端检查；本次执行
  29 项通过、2 个外网预设因本地 DNS 跳过。
- ruff `All checks passed`；打包版 `--smoke`、`--cli list`、`--cli check-config` 正常。

## [1.30.0] - 2026-11-17

> 选择器自愈 + 变更差异：站点小改版不再直接 0 条，变更告警能直接看到
> 哪个字段从什么变成了什么。

### 新增

- 字段 `alternates`：主选择器取不到值时按顺序尝试备用选择器 / JSON 路径；
  单选、多选与 JSON 源都支持，最多 6 个。
- 快照升级到 v2：同时保存字段值；新增 `<输出前缀>.changes.json`，记录本轮
  新增条目与字段级旧值 → 新值。
- GUI「最近运行 → 变更」窗口：表格展示新增 / 字段变化，可打开输出目录。
- 变更告警正文附带最多 2 条字段差异（旧值 → 新值）。

### 变更

- 快照比较兼容 v1 纯指纹文件；旧快照首次升级会按字段值重建差异。
- README 字段规则新增 `alternates`，变更告警章节补充 `.changes.json` 与差异窗口。

### 验证

- 483 个离线测试通过（新增选择器回退、JSON 备用路径、快照 v2 / v1 兼容）。
- 系统体检 30 项：29 项通过、1 项跳过（quotes 域名当前无法解析）。
- ruff `All checks passed`；`--smoke` 退出码 0。

## [1.29.0] - 2026-11-17

> 多账号与保底：一个站点可以导入多个 Cookie / 登录态 / 账号密码，
> 运行时按主账号 → 备用账号 → 匿名选择；账号密码可在无验证码时自动登录。

### 新增

- 账号库：`data/accounts/<站点>/`，每个账号独立保存用户名 / 密码（整包 DPAPI
  加密）与登录态（沿用 login 的加密格式）；`index.json` 记录主账号与顺序。
- 导入：Cookie 头、Playwright storage_state JSON、账号密码、CSV / JSON 批量导入；
  命令行 `accounts import / list / use / remove / login`，界面「登录态 → 账号」。
- 自动登录：站点配置 `login: {url, username, password, submit?, success?, captcha?}`，
  无验证码时自动填表、提交并保存 Cookie；检测到验证码 / 2FA 立即停止，
  交回 `login` 人工完成，不破解。
- 保底选号：运行前主账号不可用时自动登录或换备用账号；请求遇到 401 / 403 /
  登录跳转时，切到下一个账号的登录态并重试一次；全部失败回退匿名并给出日志。
- CLI 新增 `--account`（可重复）、`--no-auto-login`、`--no-accounts`；
  定时任务和界面抓取自动使用账号库主账号。
- 体检新增「账号导入与列表」「账号保底切换」两项。

### 变更

- GUI 登录态卡片新增「账号」入口；登录态明细、刷新、抓取都优先使用主账号。
- README 新增「账号导入与保底」章节，说明加密位置、导入命令、`login` 配置与
  保底顺序；旧版 `data/<站点>.storage.json` 继续作为「默认」账号。
- 账号密码只用于自动登录，不写日志、不回显；批量 CSV 含明文密码，导入后应删除。

### 验证

- 478 个离线测试通过（账号加密、导入、排序、自动登录、验证码停止、401 切换）。
- 系统体检 30 项：29 项通过、1 项跳过（quotes 域名当前无法解析）；
  新增账号导入与保底切换检查，其余链路保持通过。
- ruff `All checks passed`；`--smoke` 退出码 0。

## [1.28.0] - 2026-11-17

> 界面现代化：保留石墨酸柠 / 冷钢灰两套配色，换成圆角卡片、胶囊按钮和
> 更松的排版，整体更接近网页仪表盘。

### 新增

- 卡片统一改为圆角面板：用 Canvas 四分之一圆裁切实现，不引入图片或新依赖；
  悬停时描边提亮，交互卡片保留反馈。
- 主按钮、次级按钮、软按钮改为胶囊形，悬停光环与点击涟漪同步改成圆角。
- 日志区从裸背景升级为独立卡片，与结果预览、任务卡保持同一种面板。
- 导航栏选中态改为「浅底 + 竖条 + 亮色图标」，不再是整块反白。

### 变更

- 中文字体改 Microsoft YaHei UI，拉丁 / 数字改 Segoe UI / Segoe UI Variable Display；
  卡片描边与底色略微提亮，间距加大，去掉切角与角括号。
- 主题仍是 `orbital` / `steel` 两套，颜色与信号色（酸柠）不变。
- 界面截图 `docs/gui.png` 更新；`tools/capture_ui.py` 仍可一键重拍。

### 验证

- 459 个离线测试通过；ruff `All checks passed`；`--smoke` 退出码 0。
- 系统体检 28/28：版本、干净目录、12 个预设、登录、Cookie 明细、多容器、
  POST、check-config、游标、Excel、计划任务全部通过。
- 深色截图与 `capture_ui.py` 均正常，无 Tk 报错。

## [1.27.0] - 2026-11-16

> 抓取覆盖与自动化补齐：多容器、POST 请求、任务类型、变更告警、
> MySQL 回写、配置体检与字段质量报告。

### 新增

- 列表多容器：`list.containers` 按顺序合并主列表与置顶 / 推荐位；HTML 按节点去重，
  JSON 按整行内容去重。B 站评论主接口预设已把 `data.top_replies` 一并纳入。
- POST / JSON 请求：站点配置 `request: {method, json / form}`，请求体支持
  `{keyword}` / `{page}` / `{cursor}` 与站点变量；页码或游标可以只放在请求体里。
  302 / 303 重定向退化为 GET，307 / 308 保留方法与请求体。
- `check-config` 命令：不联网检查登录态文件、POST+robots、输出撞车、cursor 缺
  `end_path`、多容器重复选择器等；`--strict` 让警告也返回非零，`--json` 供 CI 使用。
- 体检容错：外部预设偶发限流会重试一次；域名无法解析时标记为「跳过」而不是
  产品失败，报告里仍会显示具体站点。
- 变更告警：每轮写 `<输出前缀>.snapshot.json`，`--alert-on changed` 只在有新增 /
  内容变化时发 Webhook；首次运行只建基线，失败或空跑不更新快照。
- 字段质量报告：每轮写 `<输出前缀>.quality.json`（filled / empty / rate），
  命令行摘要给出填充率最低的三个字段。
- 计划任务类型：`kind` 支持 `crawl` / `refresh` / `retry`，界面新增「任务类型」，
  列表里标注类型；保活任务只访问一次站点续期，补跑任务只读失败清单。
- MySQL 失败回写：`MysqlStore.upsert()` 按唯一键覆盖 `data`；`retry --mysql`
  把补跑结果同时写回 MySQL，`retry` 也支持 `--storage-state`。
- 站点编辑器新增「额外容器」输入框；高级键 `request` 在保存时原样保留。

### 变更

- `retry` 帮助与 README 补充 MySQL 回写；`check-config` 加进命令表。
- 告警条件增加「有新增或变化」，定时任务与一句话建任务面板同步。
- 系统体检新增多容器、POST 翻页、check-config 三项，共 28 项。
- 导读第 02 / 03 / 06 章的代码片段随 `Fetcher.request`、多容器解析、
  `_send` 更新锚点。

### 验证

- 459 个离线测试通过（新增多容器 / POST / 请求体游标 / 质量报告 / 快照 /
  任务类型 / MySQL upsert / 配置体检）。
- 系统体检：28 项中 27 项通过、1 项跳过（quotes 预设在当前网络无法解析域名）；
  多容器、POST、check-config、登录、Cookie 明细、游标、Excel、计划任务全部通过。
- ruff `All checks passed`；`--smoke` 退出码 0。

## [1.26.0] - 2026-11-13

> Cookie 明细：登录态里到底存了什么，现在能直接看。默认打码，
> 需要时才展开或复制，CLI 与图形界面同一套读取逻辑。

### 新增

- `crawler cookies <站点>`：读取登录态并列出全部 Cookie（名称 / 域 / 路径 /
  过期 / HttpOnly/Secure/SameSite），默认打码；`--show-values` 显示明文并给出警告，
  `--json` 输出结构化结果（localStorage 值同样默认打码），
  `--storage-state` 可指定其他登录态文件。
- GUI「登录态」卡片新增「明细」链接：只读窗口用表格展示同样字段，
  「显示值」切换明文，「复制 Cookie 头」直接写剪贴板，Esc 关闭。
- `login.state_cookies()`：统一读出「过滤无名称项 + 按域 / 名称排序」的 Cookie 列表，
  DPAPI 加密文件与旧明文文件都支持。
- 命令面板新增「查看登录态 Cookie」；教程第 08 章补充明细入口。

### 变更

- 登录态卡片链接改为「明细 / 登录 / 刷新 / 清除」；刷新与清除的位置不变。
- 体检新增「登录态 Cookie 明细」：真实打包版跑 `cookies --json`，确认条数正确且默认打码。

### 验证

- 423 个离线测试通过（新增 CLI 打码 / 明文 / JSON / 坏密文、明细窗口、排序过滤）。
- 系统体检 25/25：版本、smoke、clean-dir、12 预设、登录助手、加密落盘、
  Cookie 明细、run 复用、refresh、游标、Excel、计划任务。
- ruff `All checks passed`；`--smoke` 退出码 0。

## [1.25.0] - 2026-11-13

> 登录态安全：storage_state 改为 DPAPI 加密落盘，右侧新增登录态看板，
> 支持查看有效期、刷新与清除。

### 新增

- `storage_state` 加密：保存时用 Windows DPAPI 加密成
  `{"version":1,"encrypted":"dpapi:..."}`，只有当前 Windows 用户能解密；
  保存后尽力把文件 ACL 收成仅当前用户可读写。
- 旧明文 `storage_state` 仍可读取；下次登录 / 刷新会自动转成加密格式。
- GUI 右侧「登录态」卡片：显示 Cookie 数、是否加密、最早过期时间，
  提供「登录 / 刷新 / 清除」；`Ctrl+K` 命令面板也加了刷新 / 清除。
- 刷新登录态：用当前登录态访问一次站点，触发服务端续期并回写加密文件。

### 变更

- `login.py` 新增 `read_state_data()` / `state_summary()`；`cookie_dict_from_data()`；
  CDP 新增 `storage_state_data` 参数，render 直接吃解密后的内存数据，不再落明文临时文件。
- 登录成功提示改为「已加密」；体检增加「登录态加密落盘」检查（24 项）。
- README 新增「登录态安全」小节，说明 DPAPI、ACL、看板与换机限制。

### 验证

- 406 个离线测试通过（新增加密往返 / 旧明文兼容 / 损坏密文 / 看板 / CDP 注入）。
- 系统体检 24/24：登录助手、加密落盘、run 复用、refresh、11 预设、游标、Excel、计划任务。
- 真实登录态文件内容不再包含明文 Cookie；Excel / B站预设等原有能力不受影响。
- ruff `All checks passed`；`--smoke` 退出码 0。

## [1.24.0] - 2026-11-12

> 新增 B 站游标预设 `bilibili_reply_main`，把 cursor 翻页能力用到真实接口上。

### 新增

- 预设 `bilibili_reply_main`：`/x/v2/reply/main` + `next` 游标，
  `oid` 是站点变量，`data.cursor.next` / `data.cursor.is_end` 控制翻页。
- 字段：rpid / user / comment / likes / rcount / ctime，`unique_by: [rpid]`。
- 健康检查预设矩阵加这一项，共 12 个内置站点、23 项体检。

### 变更

- B 站预设从 7 个变为 8 个；README 标明匿名只返回 3 条且 `is_end=true`，
  想翻更多需要先 `login` 再用登录态。
- 置顶评论 `data.top_replies` 不在该预设内（单 container 限制）。

### 验证

- 402 个离线测试通过（新增预设解析校验）。
- 真实接口匿名实测：1 页、3 条、0 失败，日志「游标翻页结束（data.cursor.is_end）」。
- 计划任务 / 登录 / Excel / 其余 11 个预设仍全部通过（体检 23/23）。
- ruff `All checks passed`；`--smoke` 退出码 0。

## [1.23.0] - 2026-11-12

> JSON 游标翻页：从响应里取下一页 cursor，支持 `is_end` 停止；
> 覆盖 B站 `x/v2/reply/main` 这类没有页码的接口。

### 新增

- 站点配置新增 `cursor: {path, start, end_path}`，配合 `start_urls` 里的
  `{cursor}` 占位符：从 JSON 响应按点路径取下一页游标，填回网址继续抓。
- 停止条件：游标为空 / `0` / `false`、`end_path` 为 true、游标没有前进、
  达到 `max_pages`，任何一条满足就停。
- `check` / 界面预览使用 `cursor.start` 生成首个网址；`{cursor}` 与 `{page}`
  不能同时使用，配置阶段直接报错。
- 配置解析支持 `cursor` 的校验，`max_pages > 1` 时 JSON 源可以只靠 cursor 翻页。

### 变更

- README 新增「JSON 游标翻页」示例与 B站 `reply/main` 用法；
  站点参数表补充 `cursor`，`max_pages` 说明同步。
- 原理导读「翻页与停止条件」补一段游标说明。

### 验证

- 401 个离线测试通过（新增 10 个：游标配置校验、本地游标接口 3 页、
  `max_pages` 截断、check 首屏游标、编辑器保留 cursor / 允许 JSON `{page}`）。
- 系统体检 22/22 通过（打包版、干净目录、11 预设、登录、游标翻页、Excel、真实计划任务）。
- ruff `All checks passed`；`--smoke` 退出码 0。

## [1.22.1] - 2026-11-12

> 系统体检：打包版、干净目录、11 个预设、登录/续期、Excel、真实计划任务全部跑通；
> 顺带修掉两个启动路径问题。

### 新增

- `tools/health_check.py`：一条命令跑完打包版版本 / smoke、干净目录首次启动、
  11 个预设小样本、登录助手 → run 复用 → refresh、Excel 读回，以及可选的
  真实 Windows 计划任务创建 → 执行 → 删除。
- 体检报告 `docs/health-check.md`：本次 21/21 项通过。

### 修复

- 干净目录首次运行 `--cli` 时，launcher 直接拼 `exe/config/sites.yaml`，
  没有走 `resolve_config`，配置缺失时只报错不自动复制；现在会从内置资源复制。
- 计划任务的 `WorkingDirectory` 里有 `config/sites.yaml` 时，launcher 仍用 exe 旁的
  配置，导致任务找不到站点；现在优先当前目录的 config，再退回 exe 目录。

### 变更

- README 补充系统体检用法，并补齐 test_login / test_retry / test_scheduler / test_xlsx 等说明。

### 验证

- 391 个离线测试通过；ruff `All checks passed`；`--smoke` 退出码 0。
- 系统体检 21/21：11 个预设 0 失败；干净目录自动生成配置；真实计划任务
  执行输出 `{"text": "scheduled"}` 并成功删除。
- 打包版版本号 1.22.1。

## [1.22.0] - 2026-11-12

> Excel 导出：`-f xlsx` / 界面格式选 Excel；不引入 openpyxl，单 exe 体积不变。

### 新增

- `crawler/xlsx.py`：标准库写 OOXML，单工作表、表头加粗、首行冻结、
  自动筛选、列宽按内容估算；数字保持数字，ID / BV 号写成文本。
- 输出格式新增 `xlsx`：CLI `-f xlsx`、界面格式下拉、定时任务格式、
  `all`（现在 = CSV + JSONL + SQLite + Excel）。
- 结果预览「导出」默认 Excel，也可选 CSV；导出的是当前筛选/排序后的视图。
- 失败重跑会同步重写 Excel；只输出 Excel 时也能读回工作簿并套用更新规则。

### 变更

- `FORMAT_ALIASES["all"]` 增加 xlsx；`SUPPORTED_FORMATS` 增加 xlsx。
- README 增加「Excel 输出」章节，更新格式表与预览导出说明。

### 验证

- 391 个离线测试通过（新增 6 个：xlsx 结构、Pipeline 输出、all 展开、
  合并回写、仅 Excel 回写、空工作簿）。
- 用本机 Microsoft Excel 打开生成文件：`A1=text`、`B2=Albert Einstein`，
  UsedRange 3×6，无修复提示。
- CLI `-f all` 同时生成 CSV / JSONL / SQLite / XLSX；`retry` 能重写 Excel。
- ruff `All checks passed`；`--smoke` 退出码 0；打包版重新构建后验证。

## [1.21.0] - 2026-11-12

> 定时任务补齐变量与登录态；失败重跑现在同时支持列表页和详情页。

### 新增

- 定时任务会保存当前站点的 `variables` 与 `storage_state`，注册计划任务时转成
  `--var 名=值` / `--storage-state 路径`；B站楼中楼、登录站点也能无人值守。
- 界面新建 / 编辑定时任务时自动带上这些字段；编辑同一站点会保留任务里已存的值。
- 列表页失败补跑：`retry_list_failures()` 只重新抓失败的那一页，解析出条目后
  只追加新键，不覆盖已有行的详情字段；`retry` 与界面「重跑失败项」同时处理
  详情页和列表页。
- `merge_outputs(only_new=True)`：列表页补抓只补缺失行；普通详情回写也不会再用
  空值覆盖已有字段。

### 变更

- 失败清单不再只在配置了 `detail` 时创建；纯列表站点的失败页也会被记录。
- `retry` 不再要求站点配置 `detail`，但列表页回写仍要求 `unique_by`。
- README 更新失败重跑与定时任务说明。

### 验证

- 385 个离线测试通过（新增 6 个：任务变量/登录态拼装与校验、列表页补跑、
  合并只追加、界面 extras）。
- 列表页端到端：首次 500 → 失败清单 1 条 → `retry` 重新抓取 → 输出新增 2 条，
  清单归零。
- ruff `All checks passed`；`--smoke` 退出码 0；打包版重新构建后验证。

## [1.20.1] - 2026-11-12

> 原理·代码导读新增第 08 章《登录、验证码与自动续期》，把登录助手与
> 会话续期讲成一条可对照源码的链路。

### 新增

- 导读第 08 章：为什么验证码不能绕过、`login_site()` 如何用可见浏览器导出
  `storage_state`、HTTP 与 `render: true` 两种复用方式、`Set-Cookie` 自动回写与
  `refresh` 保活；配 4 段与源码同步校验的代码节选。
- README 增加该章截图与说明；导读章节数 7 → 8。

### 变更

- 左侧索引新增「登录与自动续期」，章节编号 08 / 登录与续期。

### 验证

- 379 个离线测试通过（`test_guide` 校验新章节结构与代码锚点）。
- 导读窗口实拍第 08 章正常渲染、索引高亮与滚动正常。
- ruff `All checks passed`；`--smoke` 退出码 0；打包版重新构建后验证。

## [1.20.0] - 2026-11-12

> 登录态自动续期：每轮抓取结束把服务端刷新的 Set-Cookie 合并回 storage_state；
> 新增 `refresh` 命令用于长时间不抓取时单独保活。

### 新增

- `Fetcher` 在加载登录态后，于 `close()` 时把本轮 `session.cookies` 里新增 / 更新的
  Cookie 合并回 storage_state（保留原有 Cookie 与 origins），站点“访问即续期”的
  会话就能跟着定时任务自动往后延。
- 新增 `crawler refresh <站点> [--url 保活页]`：用登录态访问一次站点并回写 Cookie，
  可注册成独立的 Windows 计划任务做保活。
- README 新增「能全自动吗？」对照表：抓取全自动、会话自动续期、验证码必须人过一次。

### 变更

- 登录态加载仍按站点域名过滤；显式 `headers.Cookie` 与登录态同名时仍以显式值为准。
- `refresh` 复用 `run` 的 `--delay` / `--no-robots` / `--user-agent` 覆盖项。

### 验证

- 379 个离线测试通过（新增 1 个：响应 Set-Cookie 回写登录态）。
- 本地服务端到端：`storage_state` 载入 → 访问设置新 Cookie 的页面 → 关闭后 state
  同时保留旧 Cookie 与新 Cookie。
- ruff `All checks passed`；`--smoke` 退出码 0；打包版 `refresh --help` 正常。

## [1.19.0] - 2026-11-12

> 登录助手：打开真实浏览器由人完成登录 / 验证码，保存 Cookie 后供 HTTP 与
> JS 渲染复用；并补上登录态过期提示与计划任务的默认路径问题。

### 新增

- `crawler login <站点>`：打开可见 Edge / Chrome，人完成账号登录、扫码、短信或
  滑块验证码后按 Enter，把 Cookie + localStorage 存成 `data/<站点>.storage.json`。
- 图形界面：详细模式任务卡「登录」按钮，`Ctrl+K` 命令面板「浏览器登录当前站点」；
  登录完成 / 失败会写日志并弹 Toast。
- `run` / `check` 自动读取 `data/<站点>.storage.json`；也可用 `--storage-state`
  指定其他文件。登录态 Cookie 会按站点域名过滤，避免带给无关请求。
- `storage_state` 现在对普通 HTTP 请求也生效（此前只用于 `render: true`）：
  HTTP 取 Cookie，render 连 `origins.localStorage` 一起恢复。
- 登录态过期提示：加载了登录态却遇到 401/403 或跳到 login / passport 页面时，
  日志提示「登录态可能已过期」并给出 `crawler login <站点>` 命令，每轮只提示一次。
- 默认登录态路径改为从配置文件位置推断（`config/sites.yaml` → 程序目录），
  计划任务、命令行和界面不再因为 cwd 不同而找不到同一份 `data/`。

### 变更

- `Fetcher(..., storage_state=...)`、`run_selector_check(..., storage_state=...)`
  新增参数；CLI `retry` 也会复用默认登录态。
- 配置里的 `storage_state` 仍优先；显式 `headers.Cookie` 与登录态同名时以显式值为准。
- README 新增「登录 / 验证码怎么办」，说明三种方式与能力边界。

### 验证

- 378 个离线测试通过（新增 9 个：登录态保存 / 读取、域名过滤、过期 Cookie、
  HTTP Cookie 注入、显式 Cookie 优先、render 传递、过期提示去重、路径推断）。
- 本地端到端：登录页 `Set-Cookie → storage_state → run` 复用成功
  （无 Cookie 403，带登录态 1 条数据）；CLI `login` 同样跑通。
- 真实浏览器登录窗口可正常打开、导出 Cookie（本地服务验证）；未对真实账号做登录测试。
- ruff `All checks passed`；`--smoke` 退出码 0；打包版 `login --help` 正常。

## [1.18.1] - 2026-11-12

> 界面优化：修掉矮窗口里结果预览被日志挤没的问题，收紧任务卡密度，
> 右侧新增「最近运行」。

### 新增

- 右侧新增「最近运行」卡片：显示最近 3 轮的站点 / 条数 / 耗时，点「打开」直达输出目录。

### 变更

- 任务卡在简单模式下隐藏参数分隔线，输入框 padding 从 7 收到 5，
  关键词 / 变量 / 智能搜索行的留白收紧；任务卡高度约减少 45px。
- 日志与预览改为 1:2 分配：日志保留可读高度，预览至少 90px，
  不再在 820 / 900 高的窗口里消失；分隔条仍可上下拖动。
- 日志区头部 / 工具栏 / 文本内边距收紧，矮窗口下能完整看到两行日志。
- `_fit_vertical` 用根窗口高度推算工作区，拖动窗口时不再拿上一帧的高度做判断。

### 验证

- 369 个离线测试通过（新增 1 个：最近运行卡片渲染）。
- 三种窗口尺寸实拍：1280x820（最小）、1440x900、1280x940（默认）；
  预览均可见，日志至少两行，任务卡无控件重叠。
- 简单 / 详细模式来回切换正常，分隔线随模式显隐。
- ruff `All checks passed`；`--smoke` 退出码 0。
- `docs/gui.png` 与打包目录截图已更新。

## [1.18.0] - 2026-11-09

> 站点变量：把 B 站评论的 oid 变成关键词 / 变量参数，评论可以抓任意视频；
> 顺手做了几处请求与体验优化。

### 新增

- 站点配置新增 `variables`：`start_urls` 里可以写 `{oid}` 这类自定义占位符，
  默认值来自 `variables`；界面切到该站点会自动出现「变量 oid」输入行，
  命令行用 `--var oid=...` 覆盖，`check` 同样支持。
- `bilibili_comments` 的 `oid` 改为关键词：关键词填视频 BV 号或 aid，换视频不用改配置。
- `bilibili_comment_replies` 的视频号改为变量 `oid`（界面输入 / `--var` / 配置默认值），
  关键词仍然填主评论 rpid。
- `crawler/urlfill.py`：`{keyword}` / `{page}` / 站点变量的替换集中到一处，
  Spider、选择器检查与界面预览共用同一套编码与替换顺序。
- 界面会记住本次会话里各站点填过的变量值，切走再切回不用重填。
- `check` 遇到 `--var` 里站点没有的变量名会给出提示，与 `run` 一致。

### 变更

- `bilibili_comments` 默认 `max_pages` 从 2 改为 1：匿名接口第 2 页通常为空，
  少发一次无用请求；需要更多页时显式调大即可。
- 已有 `Cookie` 且包含 `buvid3` 时跳过 `finger/spi` 请求，直接复用用户 Cookie。
- README 补充 `variables` 参数、`--var` 用法与 B 站评论 / 楼中楼的取值方式；
  原理·代码导读里的 `Spider.run` 节选同步到新的 `_fill_vars` 调用。

### 修复

- 配置解析会校验占位符：未定义的 `{xxx}`、保留名（keyword / page）、非法变量名
  都在启动时报错，而不是把占位符原样发给服务器。

### 验证

- 368 个离线测试通过（新增 12 个：变量替换顺序与编码、Cookie 检测、
  跳过 buvid 获取、界面变量记忆、变量解析与 `--var`）。
- 真实接口：`run bilibili_comments --keyword BV1GJ411x7h7` 抓到 2 条；
  `run bilibili_comment_replies --keyword 318675704769 --var oid=...` 抓到 2 条。
- 界面实拍：切到楼中楼出现「变量 oid」输入行，切回评论后自动隐藏，切回来保留输入。
- ruff `All checks passed`；`--smoke` 退出码 0。
- 打包版实测：`--cli run bilibili_comments --keyword BV1GJ411x7h7` 与
  `--cli run bilibili_comment_replies --keyword ... --var oid=...` 均写入 1 条、0 失败。

## [1.17.0] - 2026-11-09

> B 站匿名访问与风控处理：自动获取 buvid、识别 412/风控码并退避重试，新增评论翻页、
> 楼中楼与三个 B 站预设；同时加入失败重跑与风控观测。

### 新增

- `crawler/bilibili.py`：自动从 `/x/frontend/finger/spi` 获取 `buvid3` / `buvid4`，
  识别 HTTP 412 与 `code=-352/-403/-412/-799`、`v_voucher` 占位，并给出可执行提示。
- `Fetcher` 首次请求 `api.bilibili.com` 前自动注入匿名 Cookie；风控时刷新 Cookie、
  退避重试一次；`v_voucher` 这类需要签名的响应不重试，直接提示换公开接口。
- 新增预设 `bilibili_popular`（综合热门，`{page}` 翻页）、`bilibili_video`
  （关键词填 BV 号，单条视频详情）、`bilibili_related`（关键词填 BV 号，相关推荐）、
  `bilibili_comment_replies`（关键词填主评论 rpid，楼中楼）。
- `bilibili_comments` 支持 `{page}` 翻页，并补上 `rpid` / `rcount` 字段，供楼中楼预设使用。
- JSON 接口源的 `container` 支持指向单个对象（如视频详情 `data`），按一条数据处理。
- 失败清单 `crawler/failures.py`：详情页失败时把 URL、原因和列表行快照记到
  `<输出前缀>.failures.sqlite3`，同一 URL 反复失败累加 `attempts`。
- 新增 `crawler retry <站点>` 与界面「重跑失败项（N）」：只补失败详情页，
  按 `unique_by` 重写 CSV / JSONL、upsert SQLite；失败时继续保留在清单里。
- 风控观测：`Fetcher` 记录本轮风控次数与 Cookie 刷新次数，写入日志、命令行摘要
  （`风控 : N 次（刷新 Cookie M 次）`）与界面 Toast。

### 变更

- `bilibili_search` 改用匿名可用的 `/x/web-interface/search/type`，字段补充
  `danmaku` / `pubdate`；不再依赖 WBI 签名。
- `bilibili_comments` 移除写死的 `buvid3/buvid4` Cookie，改由程序自动获取，避免过期后整站 `-352`；
  默认 `max_pages: 2`。
- README 新增「B 站公开接口怎么用」与「失败重跑」，说明 7 个预设、重跑限制与不做的边界。

### 修复

- 修复 `bilibili_search` 实际返回 0 条：未签名的 `wbi/search/type` 只返回 `v_voucher` 占位。
- 修正 README 中「JSON 源不允许 `max_pages > 1`」的过时说明，现已支持 `{page}` 模板。

### 验证

- 348 个离线测试通过（新增 33 个：风控识别、Cookie 合并/刷新、匿名 Cookie 获取、
  Fetcher 风控重试、单对象 JSON 容器、失败清单、重跑回写、SQLite upsert）。
- 真实接口实测（每项 `--limit 3`）：搜索 20 条/页、综合热门 20、视频详情 1、
  相关推荐 40、评论 20（2 页）、楼中楼 20；`check bilibili_search --keyword 猫` 正常。
- 失败重跑端到端：详情页先 500 → 2 条失败入清单；`retry` 补齐 2 条，
  CSV / JSONL 各 2 行且 `born` 已填；界面「重跑失败项」同样补全并把计数归零。
- ruff `All checks passed`；`--smoke` 退出码 0。
- 打包版实测：`--cli --version` 为 `1.17.0`，`retry --help` 正常，
  `run bilibili_search --keyword 猫 --limit 2` 写入 2 条、日志含匿名 Cookie 获取。

## [1.16.0] - 2026-11-09

> 定时任务支持每月 / 每小时、批量删除与默认 Webhook；界面主文件按面板拆分。

### 新增

- 定时任务频率新增「每月」（1–31 号，可写多个，如 `1,15`）与「每小时」
  （每 1–23 小时，带起始时间）；Windows 计划任务分别用 `-Monthly -DaysOfMonth`
  和 `-Once -RepetitionInterval` 注册。
- 一句话建任务支持「每月 1 号和 15 号抓B站猫」「每 2 小时抓B站猫」「每隔 3 小时」，
  自动填好日期或间隔；没有写日期时按 1 号处理。
- 定时任务面板支持 Ctrl / Shift 多选（或按 Delete）批量删除，逐个注销系统计划任务；
  单个注销失败只提示，不影响其余任务与本地记录。
- 设置面板新增「定时任务 → 默认 Webhook」；新建任务和一句话确认卡会自动预填。
- 定时任务面板新增「立即运行」：不注册计划任务，先用当前参数跑一次，方便验证站点与关键词。
- 任务列表每行显示完整频率，如「名言每月 · 每月 1、15 日 08:30」。

### 变更

- `crawler/ui/app.py` 拆分（行为不变）：卡片构建、抓取流程、站点视图、运行历史、
  设置持久化、仪表盘六块移到 `crawler/ui/panels/`，`CrawlerApp` 用六个 mixin 组合；
  数字解析、`clip_url` 与 `open_path` 移到 `crawler/ui/common.py`，app 与面板共用。
  主文件从约 4.2k 行降到约 2.6k。
- `settings.json` 新增 `default_webhook`；`scheduled_tasks` 新增 `days_of_month` 与
  `interval_hours`，旧任务缺这两个字段时仍按每天 / 每周正常工作。
- 删除任务的确认框与状态提示改为按选中数量显示。

### 修复

- 一句话解析里「每 2 小时」的「2 时」不会再被当成 02:00 的时间。
- 每个月的多选日期会去重、排序，`0`、`32`、非数字等非法值在保存前给出明确错误。

### 验证

- 315 个离线测试通过（新增 19 个）；ruff `All checks passed`；`--smoke` 退出码 0。
- 拆分后用离线示例跑通一轮：完成 5 条、历史 1 条、吞吐 40 条/s、错误率 0%、站点表 4 行；
  界面截图与拆分前一致。
- 定时任务面板实拍：每月显示「1,15」、每小时显示「3 小时」，行切换正确；
  批量删除 2 条后剩 1 条并写入设置成功。

## [1.15.3] - 2026-11-08

> 点选与 JS 渲染改用系统 Edge / Chrome 的 DevTools 协议，成品从约 128 MB 降到约 22 MB。

### 变更

- JS 渲染和页面点选不再依赖 Playwright：新增 `crawler/cdp.py`，直接启动系统已装的
  Microsoft Edge / Google Chrome，通过 DevTools 协议导航、等待元素、取 HTML 和接收点选回调。
  浏览器仍然只在 `render: true` 或打开点选窗口时启动，普通静态抓取不受影响。
- 成品目录 `WebCrawler\` 从约 128.3 MB 降到约 22.30 MB（单 exe 21.06 MB）；
  `picker_deps\` 整目录移除，exe 里新增的 `websocket-client` 约 0.2 MB。
- `requirements.txt` 增加 `websocket-client`，移除 Playwright 的可选安装说明；
  `build_exe.ps1` 不再安装 / 复制 Playwright，也不再生成 `picker_deps\`；
  `installer.iss` 同步移除该目录。
- `render: true` 的等待策略保持兼容：`commit` / `domcontentloaded` / `load` / `networkidle`；
  `networkidle` 按连续 0.5 秒没有新请求判定。`wait_selector`、`render_wait`、
  `storage_state` 继续可用；`storage_state` 支持 Playwright 格式的 cookies 与 localStorage。
- 新增 `WEBCRAWLER_BROWSER` 环境变量：浏览器不在默认安装位置时，可直接指向
  `msedge.exe` / `chrome.exe` 的绝对路径。
- README 补充包体构成、瘦身原因、浏览器要求、JS 渲染参数与排错说明；测试数量更新为 292。

### 新增

- `crawler/cdp.py`：浏览器查找、CDP WebSocket 会话、页面导航与事件分发。
- `tests/test_cdp.py`：浏览器路径选择、启动参数与点选回调解析的离线测试。

### 修复

- 点选回调改为通过 CDP binding 传递 JSON 字符串，避免对象参数被序列化成
  `[object Object]`；浏览器关闭、页面超时与启动失败都会回到点选窗口并给出提示。

### 验证

- 292 个离线测试通过；ruff `All checks passed`；`compileall` 通过。
- 本地 HTTP 页面实测 CDP：200 页面取到 JS 渲染后的 HTML，302 跟随到最终地址，
  404 按失败处理；点选窗口自动点击列表项后收到 `div.item`（命中 2 处）。
- 打包版 `WebCrawler.exe --cli --version` 输出 `1.15.3`；`--smoke` 退出码 0；
  成品 `WebCrawler\` 实测 22.30 MB，单 exe 21.06 MB。

## [1.15.2] - 2026-11-08

> 网址一键抓改为后台识别，补上任务数量上限提示与静态检查工具。

### 变更

- 「网址一键抓」的页面读取与结构识别改到后台线程：点击后立即返回，
  窗口可继续操作；识别期间按钮禁用，完成后自动恢复并弹出候选。
- 关闭窗口时后台线程不会阻塞退出；识别结果只会回到仍然存在的窗口。
- 新增 `ruff.toml`、`requirements-dev.txt` 与 `tools/check.ps1`：
  `check.ps1` 依次跑 `compileall`、`ruff` 和全量离线测试，ruff 只保留
  语法 / 未定义名 / 未使用导入等高信号规则。
- 定时任务最多 20 条的限制现在在新增时提示：一句话建任务与定时任务面板
  都会在满额时给出明确说明，而不是先创建系统任务再被设置截断。

### 修复

- 打包版 `--cli` 从资源管理器启动时，`_show_console()` 使用了未导入的 `ctypes`，
  NameError 被兜底异常吞掉，控制台不会重新显示。已补上 `import ctypes`。
- 修复 ruff 发现的未使用导入、空 f-string 与测试里的无用变量；当前静态检查全绿。

### 验证

- 286 个离线测试通过；ruff `All checks passed`；`compileall` 通过。
- 后台识别实测：`_detect()` 11ms 返回，随后在后台完成识别并拿到 1 个候选，
  期间 Tk 事件循环持续响应。
- 打包版 `--cli --version` 输出 `1.15.2`，`--smoke` 退出码 0。

## [1.15.1] - 2026-11-08

> 全量检查后的小优化：设置保存不再丢自动去重开关，解析回退更早停止。

### 修复

- 主界面保存设置时丢失 `auto_dedupe`：`_collect_settings()` 没有复制这个字段，
  在设置面板关闭自动去重后，下一次保存又会悄悄打开。已补上并加入回归测试。
- 一句话建任务的时间解析先去掉 URL 再判断，避免把端口里的数字误当成时间。
- 创建计划任务后如果 `settings.json` 写入失败，会撤销刚注册的系统任务，
  不再留下任务计划里看得见、程序里却找不到的孤儿任务。

### 优化

- 单值字段回退到全量查找时，找到第一个非空值就停止，不再为后面的节点逐个取值；
  字段填充率低的长列表可以少做无意义的解析。
- 清理未使用的导入，原理导读中的解析器代码节选同步到新实现。

### 验证

- 285 个离线测试通过；新增 1 个 URL 端口不影响时间的解析用例，
  并把设置保存回归用例扩展到 `auto_dedupe`。
- 落盘基准：CSV+JSONL+SQLite 写入 1000 条约 0.06 秒，当前实现不是瓶颈。
- 打包版 `--cli --version` 输出 `1.15.1`，`--smoke` 退出码 0。

## [1.15.0] - 2026-11-08

> 一句话建任务：在智能搜索里说「每天9点抓B站猫，失败发飞书」，确认后直接创建计划任务。

### 新增

- 简单模式「智能搜索」支持定时意图：识别到「每天 / 每周几 / 工作日 / 周末」时，
  不再直接开抓，而是弹出预填确认卡。
- 本地规则解析时间（`9点` / `早上8点` / `晚上8点` / `9:30` / `9点半`）、
  频率（每天 / 每周一和周四 / 工作日 / 周末）、站点与关键词，不调用大模型。
- 识别告警意图（失败 / 没有新数据 / 每次 / 仅错误）与句子里的 Webhook 地址；
  没有地址时可以在确认卡里粘贴。
- 确认卡保留站点、关键词、最多页数、频率、时间、星期、Webhook 与告警条件，
  「创建定时任务」直接注册 Windows 计划任务并写入 `settings.json`；
  「现在抓一次」则按同一组参数立即运行。
- 识别不到列表结构不影响的普通搜索：没有频率词时仍走原来的智能搜索 / DeepSeek 兜底。
- 新增 `crawler/task_intent.py` 纯函数解析与 `crawler/ui/task_confirm.py` 确认卡。

### 修复

- 修复主界面保存设置时丢失 `scheduled_tasks` 与 DeepSeek 配置的问题：
  `_collect_settings()` 之前只重建界面字段，定时任务列表与 LLM 开关 / Key / 模型
  会在下一次保存时被清空。现在这些字段从上一份设置原样保留。
- 该修复也覆盖定时任务面板：保存任务后再触发任何设置保存，任务不会再悄悄消失。

### 验证

- 284 个离线测试通过；新增 9 个一句话解析用例（每天 / 每周多天 / 工作日 / 晚间 /
  每早 / 告警条件 / 普通搜索不误判 / 任务名长度），以及 1 个设置保存回归用例。
- 本地确认卡实测：解析「每周一和周四晚上8点抓B站猫，抓完发飞书 + 地址」，
  生成 `weekly`、`20:00`、`MON`+`THU`、Webhook 与 `fail` 告警的任务字典。
- 真实 Windows 计划任务：通过应用层创建 → 查询存在 → 写入 settings.json →
  删除 → 查询不存在，任务已清理。
- 界面截图检查：一句话入口提示与确认卡布局正常。
- 打包版 `--cli --version` 输出 `1.15.0`，`--smoke` 退出码 0。

## [1.14.0] - 2026-11-08

> 网址一键抓：粘贴列表页地址 → 自动识别候选 → 选一组直接抓，或一键保存为站点。

### 新增

- 简单模式「智能搜索」右侧新增「粘贴网址」入口；详细模式站点行与 `Ctrl+K` 命令面板也可打开。
- 新增「网址一键抓」面板：填 URL、最多页数，可选「保存为站点」与「页面由 JS 渲染」；
  读取一次页面后列出候选容器、命中条数、字段与样例，选中后直接开始抓取。
- 不保存时创建临时站点：只在本会话的站点列表里出现，可立即抓取、重跑，不写 `sites.yaml`。
- 勾选「保存为站点」时写入 `config/sites.yaml`；key 由域名生成并自动避开冲突，
  下次启动可直接在下拉框选择。
- 识别结果自动用 `link`（没有则 `title`）作为 `unique_by`，配合默认自动去重在重复抓取时跳过旧条目。
- 识别不到列表时保留面板，可直接勾选「JS 渲染」重试。

### 变更

- 自动识别现在也支持列表项直接挂在 `<body>` 下的页面，不再要求必须有一层内容容器。
- `AutoDetectDialog` 支持自定义标题、说明与主按钮文案，供一键抓复用同一套候选列表。

### 验证

- 274 个离线测试通过；新增 key 生成 / 站点字典 / 配置校验 5 个用例，
  以及列表项直接位于 body 的识别用例。
- 本地演示页端到端：识别出 1 个候选（`div.quote`，命中 5 条），临时站点抓取落盘 5 条（JSONL 309 字节），
  勾选保存后正确写入 `sites.yaml`。
- 界面截图检查：简单模式「粘贴网址」入口、一键抓面板、候选选择窗口布局正常。
- 打包版 `--cli --version` 输出 `1.14.0`，`--smoke` 退出码 0。

## [1.13.0] - 2026-11-07

> 详情页并发：详细模式可选 1–4 路并发，列表页仍顺序翻页，robots 的 Crawl-delay 保持全局限速。

### 新增

- 详细模式参数行新增「并发」输入（1–4，默认 1）；只作用于详情页，翻页与列表解析仍按顺序执行。
- 详情页按并发数分批提交，抓完后按列表顺序合并写盘，CSV / JSONL 的行序与串行模式一致。
- CLI `run` 新增 `--concurrency 1-4`；运行摘要会显示「详情并发」。
- 定时任务面板新增「详情并发」，任务保存后会拼出对应的 `--concurrency` 参数。
- Fetcher 支持同一实例被多个详情线程并发调用：
  - 每个线程使用独立 `requests.Session`，共享站点请求头、Cookie 与代理配置；
  - 每个线程各自按 `delay` 间隔请求，并发只重叠网络等待；
  - robots 的 `Crawl-delay` 按 host 全局预约时间槽，多线程不会突破；
  - HTTP 304 缓存、代理轮换、UA 轮换与 robots 缓存均加锁；
  - `render: true` 的站点强制串行，避免 Playwright 单页面对象被并发使用。

### 变更

- `settings.json` 新增 `concurrency`；旧设置文件没有该字段时按 1 处理。
- `scheduled_tasks` 每条任务新增 `concurrency`，读取时夹取到 1–4。
- 同一详情地址在一批内只提交一次请求，重复列表行复用同一个结果。
- 并发模式下条数上限按批检查，最多可能多抓不到一批（≤并发数）的详情页，写入条数仍严格受限。

### 验证

- 268 个离线测试通过；新增详情并发、顺序保持、重复地址去重、条数上限、详情失败降级、
  Fetcher 多线程请求与缓存、robots Crawl-delay 全局排队、设置/CLI/计划任务并发参数等用例。
- 真实站点 `quotes`（1 列表页 + 8 详情页，间隔 1s）：串行 23.3s，并发 4 为 15.1s，
  写入 10 条、详情 8 条与串行一致。
- 打包版 `--cli run quotes --concurrency 4` 正常并发，输出 5 条顺序与页面顺序一致；
  `--concurrency 5` 返回退出码 2 并提示范围。
- 界面截图检查：详细模式五个参数控件（页数 / 条数 / 间隔 / 并发 / 格式）完整显示；
  定时任务面板新增并发下拉框，告警条件与底部按钮在 840×800 下完整可见。
- 打包版 `--cli --version` 输出 `1.13.0`，`--smoke` 退出码 0。

## [1.12.0] - 2026-11-07

> 定时运行 + 失败告警：界面里保存任务并注册到 Windows 计划任务，运行结束可推送到飞书 / 企业微信 / 自定义 Webhook。

### 新增

- GUI 新增「定时任务」面板（详细模式任务卡按钮、`Ctrl+K` 命令面板均可打开）：
  左侧任务列表，右侧编辑站点、关键词、页数、输出前缀、格式、自动去重、
  每天 / 每周、时间、星期、Webhook 与告警条件。
- 「保存并创建计划任务」通过 PowerShell 的 ScheduledTasks 模块注册到 Windows；
  「仅保存」只记录任务描述。删除任务时会同时注销对应的系统计划任务。
- 计划任务以当前程序执行（打包版为 `WebCrawler.exe --cli`，源码为 `python -m crawler`），
  并写入工作目录，相对输出路径与界面一致；关闭程序后仍按计划运行（默认要求当前用户已登录）。
- 新增 Webhook 告警：按地址自动识别飞书机器人、企业微信机器人，其余按自定义 JSON 发送。
  只发送站点、状态、列表页、写入、重复、失败、耗时和输出文件，不发送抓取到的条目内容。
- 告警条件 `fail` / `error` / `empty` / `always` / `never`；「全是重复」不计为失败，
  开启自动去重后不会每天误报。
- CLI `run` 新增 `--webhook`、`--alert-on`，与界面共用同一套告警判定和消息格式。
- CLI `run` 新增 `--auto-dedupe`，与界面设置里的自动去重对应。

### 变更

- `settings.json` 新增 `scheduled_tasks`，最多保存 20 条任务描述；旧设置文件照常读取。
- `crawler/pipeline.py` 新增 `with_auto_dedupe()`，命令行与界面共用同一套格式补全规则。
- 运行摘要新增「跳过详情」一行，显示重复预检查省下的详情请求数。

### 验证

- 254 个离线测试通过；新增告警模式 / 三种消息格式 / 本地 Webhook 实际 POST 用例，
  以及计划任务的参数拼装、校验、每天 / 每周脚本与创建 / 删除用例。
- 真实 Windows 计划任务实测：创建 → 查询存在 → 手动触发 → 输出文件写入成功（3184 字节）
  → 删除 → 查询不存在；打包版 `WebCrawler.exe --cli` 创建的任务同样跑通，测试任务已全部清理。
- 本地 mock Webhook 收到 CLI 告警 payload，字段含站点、状态、页数、写入、重复、失败、耗时与输出。
- 定时任务面板截图检查：列表、表单与底部按钮布局正常。
- `--cli --version` 输出 `1.12.0`，`--smoke` 退出码 0。

## [1.11.0] - 2026-11-06

> 自动去重开关：默认开启，有 unique_by 的站点自动多存一份 SQLite，跨次跳过已抓条目。

### 新增

- 设置面板新增「自动去重」开关，默认开启；关闭后只做本次运行内去重。
- 开启时，简单模式与详细模式都会给 CSV / JSONL 额外加一份 SQLite 去重索引：
  跨次运行按 `unique_by` 跳过已有条目，详情页也会在列表阶段提前跳过。
- 只有配置了 `unique_by` 的站点才额外写 SQLite；没有唯一键的站点保持原输出。
- 如果已经选择 `sqlite` / `mysql` / `all`，不会重复添加格式。
- 本轮预算与阶段轨会显示「CSV+JSONL+SQLite 去重」，开始前就能看到实际输出。

### 变更

- `settings.json` 新增 `auto_dedupe`；旧设置文件没有该字段时按开启处理。
- 简单模式默认输出从 CSV+JSONL 变为 CSV+JSONL+SQLite（仅限有 `unique_by` 的站点），
  会多出一个 `.sqlite3` 文件，用于跨次去重。

### 验证

- 236 个离线测试通过；新增 3 个 `with_auto_dedupe` 格式组合用例与 1 个设置往返用例。
- UI 接线检查：开启时格式为 `["both", "sqlite"]`、预算行显示 SQLite 去重；
  关闭时回到 `["both"]`，设置面板开关状态正确。
- `--cli --version` 输出 `1.11.0`，`--smoke` 退出码 0。

## [1.10.0] - 2026-11-06

> 新增三个公开接口预设，并把「检查选择器」补上关键词参数。

### 新增

- 内置 `bilibili_ranking`：B站热门排行榜，不需要关键词，取 `data.list`，
  输出 BV 号、标题、UP 主、播放量、分区与标准视频网址。
- 内置 `github_search`：GitHub 仓库搜索，`{keyword}` + `{page}`，默认 2 页；
  输出仓库名、描述、Star 数、语言、更新时间与仓库网址。
- 内置 `stackoverflow_search`：Stack Overflow 问题搜索，`{keyword}` + `{page}`，
  默认 2 页；输出问题 ID、标题、分数、回答数、是否解决、作者、时间与链接。
- 三个预设都配了 `aliases`，简单模式可以直接说「B站热门」「GitHub python」
  「Stack Overflow asyncio」。
- `check` 新增 `--keyword`：检查关键词站点时把 `{keyword}` 替换成输入值，
  `{page}` 固定为 1；以前检查这类站点会把占位符原样发出去。
- GUI 的「检查选择器」也使用当前关键词；关键词站点未填时先提示，不发起请求。

### 说明

- 只选公开、无需登录的接口；知乎、微博、小红书这类需要登录或强反爬的站点
  不硬塞，留给用户自己配 Cookie。
- B站接口沿用现有预设的 robots 例外，只低频单页使用；GitHub 匿名搜索限
  10 次/分钟，Stack Overflow 匿名额度约 300 次/天，预设默认页数都控制在 2 页内。

### 验证

- 232 个离线测试通过；新增 4 个预设加载校验与 2 个 `check` 关键词替换用例。
- 真实接口实测：
  - `bilibili_ranking` 命中 100 条，`--limit 3` 0.2 秒完成；
  - `github_search --keyword python` 命中 20 条/页，2 页共 21 条、3.0 秒；
  - `stackoverflow_search --keyword python` 命中 20 条/页，2 页共 21 条、2.7 秒；
  - 三者字段填充率均为 100%，`check` 与 `run` 均正常。
- 打包版 `--cli --version` 输出 `1.10.0`，`--smoke` 退出码 0。

## [1.9.1] - 2026-11-06

> 性能优化：重复条目在抓详情页之前就被跳过，省掉不必要的请求与等待。

### 新增

- `Spider` 支持 `should_skip` 预检查：列表行里的 `unique_by` 字段齐全且命中
  本次 / SQLite / MySQL 已有记录时，直接跳过详情页抓取，只计为重复。
- 统计新增 `skipped_details`；命令行摘要显示「跳过详情」，日志说明
  「唯一键命中，未重复请求」，方便确认优化是否生效。
- `SqliteStore.exists()` / `MysqlStore.exists()` / `Pipeline.contains()`：
  只读查询唯一键，不写库、不改变本次已见集合。

### 变更

- 唯一键如果包含详情页字段（详情可能补值 / 改值），仍然走原来的「先抓详情再判重」，
  避免错误跳过。
- CSV / JSONL 输出同样受益：本次运行内重复的列表行不会再进入详情抓取。

### 验证

- 226 个离线测试通过；新增「第二次运行详情页为 0」「唯一键来自详情页时不预判」两个用例。
- 本地两页 + 详情页夹具实测：第一次 4 行中 1 条重复，详情页 3 次；
  第二次 4 行全部预跳过，详情页 0 次、跳过 4 条。
- 未引入并发抓取：仍保持单线程与请求间隔，优化只减少无用请求，不提高对站点的压力。

## [1.9.0] - 2026-11-06

> 可选接入 DeepSeek：只在本地规则没把握时兜底理解一句话，默认关闭。

### 新增

- 设置面板新增「DeepSeek 智能解析」区域：启用开关、API Key、接口地址、模型名；
  默认关闭，Key 留空不调用。
- 简单模式的一句话搜索改为「规则优先」：本地规则能确定站点与关键词时不联网；
  只有认不出站点、或关键词缺失时才调用 DeepSeek，把一句话拆成 `site_key` + `keyword`。
- `crawler/llm.py`：OpenAI 兼容的 `/chat/completions` 调用，10 秒超时，只接受
  JSON 结果；站点必须真实存在，关键词超过 80 字截断；返回格式不对、网络失败、
  401/402/429/5xx 都抛可读错误，界面自动退回本地规则。
- 首次真正调用前弹出一次确认，说明会发送「这句话 + 站点名称/别名」，不会发送
  网页内容、评论或抓取结果；确认后记住选择。
- 发送前对手机号、邮箱、身份证号做正则脱敏，输入截断到 500 字；日志只记录
  「站点 / 是否有词」，不记录原文与 Key。
- API Key 使用 Windows DPAPI 加密后写入 `settings.json`（绑定当前 Windows 用户）；
  DPAPI 不可用时仅退化为 base64，并在代码注释中明确说明这不是加密。
- 每次启动最多调用 200 次，防止异常情况下反复消耗 token。

### 变更

- 设置文件新增 `llm_enabled` / `llm_consent` / `llm_api_key` / `llm_base_url` /
  `llm_model`；旧设置文件不需要迁移，缺字段按默认关闭处理。
- `settings.json` 里的 Key 不再是明文；用别的 Windows 账户或换机器打开时无法解密，
  会显示为空并自动退回本地规则。

### 验证

- 224 个离线测试通过；新增 10 个 LLM 用例（本地 mock 服务：最小请求体、鉴权、
  脱敏、未知站点拒绝、空结果拒绝、401 可读错误、Markdown 围栏 JSON）、
  4 个密钥存储用例、2 个设置加密 / 默认关闭用例。
- 真实 DPAPI 往返通过：`protect` 后写入文件不含明文，`load_settings` 能还原。
- GUI 接线用 mock 验证：规则认不出时调用一次 LLM、结果落到站点与关键词、
  入口恢复可编辑；设置面板截图检查字段完整。
- **尚未用真实 DeepSeek Key 实测**：接口按 OpenAI 兼容格式实现，填入 Key 后
  可直接在「设置 → DeepSeek」里验证；真实账单与限流以服务商为准。

## [1.8.2] - 2026-11-06

> 图形与命令行合并为一个 exe：双击仍是界面，加 `--cli` 就是命令行。

### 变更

- 打包只生成 `WebCrawler.exe`：双击打开图形界面，`WebCrawler.exe --cli ...` 走命令行，
  参数与 `python -m crawler` 完全一致；不再单独生成 `crawler-cli.exe`，成品目录少 16.9 MB。
- 合并版使用 console 子系统 + PyInstaller `--hide-console hide-early`：
  双击时自动隐藏自己新开的控制台，从命令行调用时保留父控制台，输出与退出码正常；
  从资源管理器直接带 `--cli` 启动时，入口会重新显示控制台。
- 命令行没写 `-c/--config` 时，默认读取 exe 旁边的 `config/sites.yaml`，从任意目录运行都能找到站点。
- 打包版 `list` 的用法提示改为 `WebCrawler.exe --cli check/run`，源码运行时仍提示 `python -m crawler`。
- 版本资源统一到 `version_gui.txt`；删除 `launcher_cli.py` 与 `version_cli.txt`，安装包同步去掉
  旧命令行 exe 条目。

### 修复

- 合并后命令行入口不会触发图形界面的单实例互斥量，脚本里调用不会把已开窗口拉到前台或直接退出。

### 验证

- 208 个离线测试通过（新增 4 个启动入口分流用例）。
- 打包版 `WebCrawler.exe --cli --version` 输出 `1.8.2`；`--cli list` 正常列出 4 个站点；
  `--cli run bilibili_search` 缺少关键词时退出码为 2；`--cli run quotes --limit 3` 正常落盘。
- 模拟双击启动：主窗口正常出现，未产生可见控制台窗口；截图检查简单模式布局正常。
- 成品目录 127.8 MB（`crawler-cli.exe` 的 16.9 MB 已并入主 exe，主 exe 仍为 20.9 MB）。

## [1.8.1] - 2026-11-05

> 让重复抓取更省流量、更快，并给简单模式加一句话入口。

### 新增

- HTTP 条件缓存：默认按输出前缀生成 `<output>.cache.sqlite`，记录每个 URL 的
  `ETag` / `Last-Modified` 与正文；再次抓取时自动带上 `If-None-Match` /
  `If-Modified-Since`，服务器内容没变就回 304，正文直接复用本地缓存。
  命中次数会写进运行日志（命令行摘要显示「缓存命中」）。
- 命令行 `run` 新增 `--no-cache`，需要强制重新下载时关闭缓存。
- 站点配置新增 `aliases`（字符串列表）：写常用叫法，如
  `aliases: [b站, bilibili, 哔哩哔哩, 小破站]`；内置四个站点已补齐别名。
- 简单模式新增「智能搜索」输入行：一句话（如「B站 猫」「帮我在 b 站搜一下猫的视频」）
  回车后自动识别站点、剥掉口语、填入关键词并直接开始；没认出站点时沿用当前站点，
  只把关键词填进去。
- 新增 `crawler/smart_search.py`，纯本地规则解析，不联网、不依赖模型。

### 修复

- 智能搜索切换站点时清空上一轮残留关键词，避免「只说了站点名」却沿用旧关键词开跑。

### 验证

- 204 个离线测试通过；新增 4 个缓存用例（SQLite 往返、缺失 URL、无验证器不写、
  本地服务 304 复用 / 关闭缓存不发条件头）与 7 个智能搜索用例。
- 本机实测 `run quotes --limit 3` 连续两次，缓存文件按预期生成；
  上游站点未提供 `ETag` 时自动退化为普通抓取，不影响结果。
- GUI 截图确认简单模式显示智能搜索行、详细模式自动收起。

## [1.8.0] - 2026-11-04

> 通用关键词搜索 + 界面双模式：选站点、输关键词、点开始；需要细节时再切到详细模式。

### 新增

- 界面新增「简单 / 详细」双模式，默认简单模式：只保留站点选择、关键词输入和开始按钮，
  参数框、阶段轨、站点 chip 与快捷入口全部收起；任务卡右上角可随时切换，选择会记住。
  简单模式固定按站点配置的页数与间隔抓取，条数不限，输出 CSV+JSONL。
- `start_urls` 支持 `{keyword}` 与 `{page}` 占位符：关键词按查询参数规则编码
  （`quote_plus`），页码从 1 开始按 `max_pages` 递增；HTML 与 JSON 两种数据源都支持。
- 字段规则新增 `template`：可以从已取到的字段拼出标准网址，例如
  `url: { template: "https://www.bilibili.com/video/{bvid}" }`。
  允许只写 `template` 不写 `selector` / `path`。
- JSON 数据源支持用 `{page}` 翻页（以前固定只抓 1 页）；JSON 字符串会做 HTML
  实体反转义，搜索结果里的 `&amp;`、`&#x27;` 不再原样落盘。
- 内置预设 `bilibili_search`：关键词 → BV 号 → 标准视频网址，默认抓 1 页，
  `--max-pages` 可放开到接口上限。
- 命令行 `run` 新增 `--keyword`；`list` 会给需要关键词的站点标注「· 关键词」，
  缺关键词时退出码为 2。
- 界面选中需要关键词的站点时显示「关键词」输入行，开始前校验非空；
  批量队列遇到这类站点会自动跳过并提示。

### 修复

- 界面运行前的网址预览与 `Spider` 使用同一套关键词编码，避免预览里出现中文
  而实际请求是百分号编码。
- `--limit` 现在会在抓下一条详情页之前停止，不再多请求一次详情（新增 `Spider.max_items`）。
- 关闭再打开后，详细模式的页数默认跟随站点配置（`settings.max_pages = 0`），
  不再被旧默认值 1 覆盖，避免简单模式显示 3 页、详细模式却只抓 1 页。
- 简单模式的空闲文案、预览空提示、失败提示都去掉已隐藏的「试跑示例 / 检查选择器」入口。
- 命令行 `list` 按中文显示宽度补齐，站点名不再错位。

### 验证

- 离线测试 191 个通过；新增关键词 + 翻页 + 派生网址、缺关键词报错、界面模式往返、
  `max_items` 提前停止四个用例。
- `run bilibili_search --keyword 猫 --max-pages 2` 实测：2 页、39 条（40 条中 1 条重复），
  CSV 含 `bvid,title,author,play,url`。

## [1.7.1] - 2026-11-04

> 交付评审后的第一版小更新：MySQL 输出、备用网络选项，以及内置「原理 · 代码导读」。

### 新增

- 设置面板「网络覆盖」支持代理池：一行一个，按请求轮换；首行兼容原来的
  单个 `proxy` 字段，旧 `settings.json` 不需要迁移。
- UA 池改为按请求随机切换，并在没有显式 `Accept-Language` 时一并轮换常用语言头；
  显式指定单个 `user_agent` 时保持固定。
- 选择器检查与正式抓取使用同一套代理池 / UA 池覆盖；日志会显示池大小。
- `render: true` 时浏览器上下文只创建一次，代理池固定使用第一个，避免每页重启浏览器。
- 命令行 `run` / `check` 新增可重复的 `--ua-pool` 与 `--proxy-pool`，不开界面也能用池；
  与单个 `--user-agent` 同时给出时以单个 UA 为准。
- 左侧索引栏新增「原理 · 代码导读」：7 章内置讲解，从「一条 HTML 怎么变成数据」
  一路讲到请求、配置、解析、翻页、落盘和常见改动；每章配多段带中文逐行注释的
  真实源码节选，每段代码带「复制」按钮，`Ctrl+↑` / `Ctrl+↓` 切换章节，源码环境可打开对应文件；
  内容随 exe 打包，不联网，也不改抓取逻辑。
- 新增输出格式 `mysql`：`crawler-cli run quotes -f mysql`，抓到的条目直接写进
  MySQL 8+；界面「格式」下拉同步增加 `MySQL`。
- 表结构固定为 `id / site / unique_key / data(JSON) / fetched_at`，
  `(site, unique_key)` 唯一索引做跨次去重；站点字段整体存进 JSON，新增站点
  不用改表。
- 连接信息可在设置面板「MySQL 输出」里填：主机、端口、用户名、密码、数据库、
  表名，并提供「测试连接」；不填时默认 `127.0.0.1:3306`、`root`、`webcrawler`、
  `crawler_items`。
- 命令行新增 `--mysql-host/port/user/password/database/table`，也支持
  `CRAWLER_MYSQL_HOST` 等环境变量；数据库和表不存在时自动创建，
  `--mysql-no-create-db` 可关闭自动建库。
- 依赖新增 `PyMySQL>=1.1,<2`。

### 变更

- 重试从 urllib3 adapter 移到 `Fetcher` 的请求循环：每次重试都会重新走限速、
  重新选代理，并按 `Retry-After`（上限 60 秒）等待；代理失败时下一次重试会换下一个。

### 修复

- JSON 接口返回业务错误码（`code` 不是 `0/200`）且取不到条目时，按抓取失败处理：
  日志与界面诊断条给出 `code` / `message`，`run` 退出码为 1，`check` 显示「失败」。
  以前 B 站风控的 `-352` 会被误报成「选择器未命中」，退出码仍是 0。
- 站点配置里关闭 robots.txt 时，启动日志会明确提示一次；与命令行 `--no-robots`
  的提示合并到 `Fetcher` 一处，避免重复输出。
- 关闭输出时若数据库连接已断，读取累计条数失败不再覆盖原始错误，界面 /
  命令行仍能正常收尾。
- `CRAWLER_MYSQL_PORT` 填了非数字时回退默认端口，不再让命令启动即崩溃。
- 首次运行没有 `settings.json` 时，MySQL 输出自动使用内置默认连接参数。

### 说明

- 默认仍是关闭状态，代理池与 UA 轮换不改变 robots.txt 和限速规则；
  不提供高频重试压接口、TLS 指纹伪造等规避手段。

### 验证

- 187 个离线测试通过（新增 4 个 Fetcher、2 个 Settings、3 个 JSON 业务码、
  1 个 robots 提示、3 个重试、2 个 CLI 池参数、12 个 MySQL / 设置 / CLI、
  2 个导读结构 / 源码同步用例）；`launcher_gui.py --smoke` 退出码 0。
- 本机 MySQL 8.0.46 实测：`quotes` 站点写入 3 条，`SELECT` 能按
  `data->>'$.author'` 取到字段；重复运行跳过 3 条重复，库内累计按预期增长。
- 错误密码返回可读提示「用户名或密码不正确（错误码 1045）」，不抛原始堆栈。
- 打包版 `WebCrawler.exe --smoke` 退出码 0，`crawler-cli.exe --version` 输出
  `1.7.1`，与 `crawler/__init__.py` 一致。

## [1.7.0] - 2026-11-02

> 交付评审版：功能冻结，程序、源码与文档打包交给老师审阅；后续改动另起一节。

### 本轮概览

这一轮从「给主视觉黑条换一张虚化立绘」开始，最终把界面视觉、设置可用性、
刷新性能、配置能力和目录组织一起收口：

- 主视觉从局部雾块改为整条铺满的半透明底图，人物隐约可见，发梢带一道很淡的酸柠边光；
- 「本次运行」统一成石墨底，状态块与四步流程去掉突兀的深色底板；
- 任务卡补上「本轮预算」与阶段轨三态上下文，窗口标题栏改为深色，新增字体粗细设置；
- 设置保存闭环修好（字重不再被覆盖），设置窗口在小屏上也能点到「保存」；
- 动效帧间隔收到 8ms（120fps），日志 / 预览按帧合并，控件不可见或数值未变时跳过重绘；
- 新增 `source: json` 接口源（点路径取数组与字段），为后续接口型站点铺路；
- 源码根目录收敛：设计素材统一进 `design/`，临时文件清掉，所有引用同步更新；
- 界面再做一轮减法与状态化：导航只留一套，站点摘要变成任务卡 chip，
  右栏空闲时讲上一轮，窄屏自动收起指标栏，矮屏优先保住结果预览。

### 功能清单（2026-11-01）

> `1.7.0` 交付评审时的能力快照，方便对照；后续新增能力见上方 `1.7.1`。

#### 采集与解析

- **配置化站点**：一个 YAML 描述起始页、列表容器、字段、翻页、详情页、去重键与限速；加载时校验选择器和字段引用，写错启动即报错。
- **自带练习站**：`quotes`（静态列表 + 翻页 + 详情页）与 `books`（属性取值 + 正则清洗）。
- **静态页抓取**：`requests` + BeautifulSoup（优先 lxml），自动处理相对链接、压缩空白、探测 GBK 等编码。
- **JS 页面（可选）**：配置 `render: true` 时用 Playwright 渲染；未安装依赖会给出明确提示，而不是运行中途崩溃。
- **HTML 字段规则**：文本 / 内部 HTML / 任意属性；支持多值收集、分隔符拼接、正则清洗、顺序替换、默认值与去空白。
- **JSON 接口源**：`source: json` 用点路径取数组与字段（如 `data.list`、`owner.name`），支持默认值、正则与顺序替换；可在站点表单里直接编辑，尚未附现成站点。
- **翻页与详情**：`next` 选择器 + 页数上限 + 防回环；详情页按列表字段进入并补充字段，详情失败仍保留列表数据。
- **礼貌抓取**：请求间隔 + 随机抖动、遵守 robots.txt 与 Crawl-delay、429/5xx 退避重试、UA 池、可选 Cookie / 代理。
- **去重与落盘**：`unique_by` 本次去重，SQLite 跨次去重；CSV（带 BOM，Excel 直接打开）、JSONL（保留列表结构）、SQLite；边抓边写，中断不丢已抓数据。
- **安全试跑**：`--limit` 到量即停，`--dry-run` 只打印不落盘。

#### 命令行

- `list` 列出所有站点；`check` 抓起始页并输出命中条数、字段填充率、样例、下一页与排查提示；`run` 正式抓取落盘。
- `run` 可覆盖输出路径、输出格式、页数、条数、间隔、抖动、User-Agent，也可临时忽略 robots。
- 页面级失败只记录并展开诊断：详情页失败保留列表字段继续；列表页失败停止该起始页的翻页，不影响其它起始页和界面。

#### 图形界面

- **四个视图**：采集 / 站点 / 日志 / 结果，导航统一走左侧编号索引栏，顶部只显示当前分区；`Ctrl+1–4` 切换，`Ctrl+K` 命令面板可开始、停止、暂停、检查选择器、切换视图、打开设置；`?` 打开快捷键帮助。
- **主视觉**：虚化立绘黑条、状态摘要、四步流程（站点 → 列表 → 详情 → 落盘）。
- **任务卡**：站点选择、参数就地校验、本轮预算（页数 / 条数 / 间隔 / 格式）、阶段轨三态上下文、站点摘要 chip、开始 / 暂停 / 停止、试跑示例（本地离线 / JSON 接口）。
- **站点库**：资源卡片网格，显示字段数、页数、间隔、详情开关与最近一次运行；整卡点击即可切换站点。
- **批量队列与历史**：多站点依次抓取；最近运行记录可一键重跑或打开输出目录。
- **运行仪表盘**：主视觉显示列表页 / 已写入 / 耗时，右栏显示详情页 / 重复 / 失败 / 吞吐、每页耗时、错误率、输出体积与 SQLite 累计条数。
- **日志**：INFO / WARNING / ERROR 筛选、关键字搜索、暂停跟随、复制、导出当前筛选结果。
- **结果预览**：实时显示前 500 条并在新行高亮；点表头排序、关键字筛选、双击详情、右键复制、导出 CSV；列宽与分隔条位置会记住。
- **站点编辑**：表单编辑 / 新建向导；数据源可在 HTML 页面与 JSON 接口间切换，JSON 用点路径；字段「清洗」支持正则、默认值与顺序替换；从网址自动识别列表结构；用 Edge 点选容器、字段、翻页与详情链接；检查选择器在后台线程执行，不卡界面。
- **失败诊断**：页面级失败展开诊断条，显示阶段、URL 与原因，可打开失败页、重跑本轮或收起。
- **外观与设置**：石墨酸柠 / 冷钢灰两套主题，90%–125% 字号，常规 / 加粗字重，动效策略，代理 / UA 池 / Cookie / 更新地址；主窗口与设置窗口使用深色标题栏。
- **桌面细节**：单实例（再次双击唤回前台）、启动画面、右下角 Toast、窗口位置 / 日志高度 / 预览列宽 / 运行历史持久化；最小化时暂停动画，支持系统「减少动画」；窄屏自动收起指标栏，矮窗自动压缩日志并收起阶段轨。

#### 工程与交付

- 一键 `build_exe.ps1` 打出图形版 + 命令行版单文件 exe，可选代码签名与 Inno Setup 安装包；Playwright 依赖外置到 `picker_deps`，按需加载、不影响启动速度。
- 158 个离线单元测试覆盖配置、解析、抓取、翻页、落盘、设置与界面辅助模块；打包版支持 `--smoke` 启动自检。
- 文档齐全：`README.md`（用法与配置详解）、`CHANGELOG.md`（每次改动）、`assets/theme/NOTICE.md`（素材来源与授权）。

### 本轮时间线

| 轮次 | 目标 | 结果 |
| --- | --- | --- |
| 1 | 立绘做黑条虚化背景，先看效果 | 生成 `hero-blur.png` 效果图，确定 A 档清晰度 |
| 2 | 发梢边光 + 覆盖范围 | 整条铺满、半透明，左侧更淡，发梢留酸柠光 |
| 3 | 「本次运行」配色、控制台图铺满 | 面板改石墨底，控制台图按范围铺满半透明 |
| 4 | 补「抓取站点」卡片空白 | 按钮行「本轮预算」+ 阶段轨三态上下文 |
| 5 | 深色标题栏、字重设置、开始记日志 | 三项落地，`CHANGELOG.md` 启用 |
| 6 | 设置保存不了 / 保存键找不到 | 保存闭环修复，设置窗口底部按钮固定可见 |
| 7 | 主视觉背后深色底板不协调 | 状态块与四步流程直接画在画布上，底板移除 |
| 8 | 提高帧数 | 8ms 帧间隔 + 1ms 计时精度，实测约 120fps |
| 9 | 验证全部功能，准备抓 B 站 | 界面 / 设置 / 压力 / 打包自检通过，定下三步方案 |
| 10 | 跑通排行榜单页 | Chromium 下载受阻，改用官方 JSON 接口；随后按安排暂缓 |
| 11 | 整理变化、补功能清单与目录 | 完成本日志与 `design/` 目录收敛 |
| 12 | 继续完善代码 | JSON 源补配置期校验、默认值与端到端测试 |
| 13 | UI 升级 | 导航去重、空闲态、站点 chip、小屏折叠、Hero 渐隐罩 |
| 14 | 交互增强 | 快捷键帮助、Ctrl+F/O/,、输入框 Esc 保护 |
| 15 | 离线演示 | 「试跑示例」改走本机只读服务，不联网演示全链路 |
| 16 | JSON 演示 | 本机接口示例 + 命令面板入口 + 表单/点选保护 |
| 17 | 数据能力 | JSON 可视化编辑、字段清洗（正则 / 默认值 / 顺序替换） |
| 18 | B 站评论能不能爬 | 匿名接口实测：热评 3 条 + 置顶 1 条；缺 buvid 时 -352，补 Cookie 后跑通 |
| 19 | 暂停更新、整理交付 | 对齐 1.7.0、补日志与问题清单、重建成品并打一个交付压缩包 |

### 新增

- 主视觉黑条加入虚化立绘底图：整条铺满、半透明，左侧更淡保证标题可读，
  飘起的发梢带一道很淡的酸柠边光。底图由 `tools/make_hero_backdrop.py`
  从 `design/source/hero-source.png` 生成，产物为 `assets/theme/hero-blur.png`。
- 任务卡按钮行右侧新增「本轮预算」：页数 / 条数 / 间隔 / 输出格式随参数
  实时更新，开始抓取前先确认这一轮要跑成什么样。
- 阶段轨每段补一行上下文：空闲时讲本轮配置（字段数、页数上限、详情开关、
  输出格式），运行中讲当前进度（第几页、计时中），结束后讲结果
  （已完成 / 已停止 / 失败数）。
- 设置新增「字体粗细」（常规 / 加粗），在启动时应用到正文与表单控件。
- 主窗口与设置窗口的系统标题栏改为石墨深色（Windows DWM），不再留一条
  白边压在深色界面上。
- 配置新增 `source: html | json`：`json` 源用点路径取数组（如 `data.list`）
  与字段（如 `owner.name`、`stat.view`），支持 `default` 兜底、`regex` 清洗，
  对象 / 数组值转成 JSON 字符串；`next` 与 `detail` 在 JSON 源下明确报错。
- 新增 `design/`：`source/` 放立绘原图，`concepts/` 放版式草图和参考图。
  设计素材与随包发布的 `assets/` 分开，且整体不进仓库、不打包。
- 右侧「本次运行」新增空闲态：首次运行前显示三步引导；有历史时显示上一轮
  的站点、条数、用时、状态与输出，并提供「载入上次 / 打开输出」。
- 任务卡标题行新增三枚站点 chip：字段数、去重键数、详情开关，切站点时
  不用再往右栏找摘要。
- 页脚新增「隐藏指标 / 显示指标」：窗口窄于 1240px 时自动收起右栏，把宽度
  让给日志和结果；手动切换后不再自动干预。
- 矮窗口（<900px）自动收起任务卡阶段轨、把日志压到两行，优先保证结果预览
  仍有一块可见区域；窗口恢复高度后自动还原。
- 新增 `?` 快捷键帮助浮层：列出 F5 / Esc / Ctrl+K / Ctrl+1–4 / Ctrl+F /
  Ctrl+O / Ctrl+, 等常用按键，不用再去翻文档。
- 新增 Ctrl+F 聚焦日志搜索、Ctrl+O 打开输出目录、Ctrl+, 打开设置；
  命令面板同步补上「载入上次运行 / 试跑示例 / 显示隐藏指标 / 快捷键帮助」。
- 新增离线示例站点：`assets/demo/quotes.html` 内置 5 条数据；第一次点
  「试跑示例」时在 `127.0.0.1` 起一个临时只读服务，挂成 `demo_local`
  站点，走与正式站点完全相同的抓取、解析、预览和落盘链路，关闭程序即停止。
- 新增 `crawler/offline_demo.py`：示例服务只监听本机、只响应示例页与
  `robots.txt` 404，不开放目录列表；端口由系统分配，避免冲突。
- 本机服务增加 `/api/list` JSON 接口与 `demo_json` 示例站点，命令面板
  「试跑 JSON 示例」可离线演示 `source: json` 的点路径抓取与落盘。
- 选中 JSON 站点时，站点表格点选会提示改用点路径，避免表单按 HTML 规则
  重写字段、把 JSON 配置改坏。
- 站点表单新增「数据源」切换：HTML 页面 / JSON 接口。切到 JSON 后容器变为
  「数组点路径」，字段表变为点路径，翻页 / 详情 / 浏览器渲染 / 点选自动收起，
  页数上限锁定为 1。
- 每个字段新增「清洗」入口：正则提取、默认值、按顺序替换（如 `￥ → 空`），
  规则写在字段旁，保存后随抓取自动执行。
- 新增字段规则 `replace`：支持 `[["旧","新"], ...]` 或映射写法，按书写顺序
  在正则之前执行；HTML 与 JSON 源都生效。
- 任务卡站点行右侧新增「JSON 示例」入口，和命令面板里的「试跑 JSON 示例」
  指向同一套本机接口示例，演示时不用记快捷键。
- 新增 `bilibili_comments` 示例站点：`source: json` 取 `data.replies`，字段
  映射到 `member.uname` / `content.message` / `like` / `ctime`，并用 `replace`
  把多行评论压成一行；配置里注明 buvid Cookie 与 robots 例外。
- 新增交付材料：`docs/配置化网页爬虫-技术说明.docx`（一页技术说明）与
  `docs/待解决问题清单.docx`（现状、风险与待确认项），随交付包提供。
- 版本号对齐到 `1.7.0`：`crawler/__init__.py`、`version_gui.txt`、
  `version_cli.txt`、`installer.iss` 同步。

### 变更

- 「本次运行」面板从浅色纸面改为与其它卡片相同的石墨底：读数转纸白、
  标签转弱灰，图表线条同步改灰，「打开输出目录」改用普通链接按钮。
- 主视觉底图不再只在中段露出一块，改为覆盖整条黑带并随窗口宽度铺满。
- 主视觉的状态块与四步流程不再放在一块深色底板上：流程直接画在画布上，
  状态块只保留自身的小面板，半透明底图可以整条连过去，不再出现一块突兀的
  深色矩形。
- 采集刷新改为按帧合并：队列里的日志与预览行成批写入，读数只应用最后一份
  快照，一帧收到再多消息也只刷一次界面。
- 阶段轨、迷你曲线、运行构成在数值未变化或控件不可见时跳过重绘；隐藏的
  进度条不再空转。
- 动效帧间隔从 20ms 收到 8ms（120fps），启动时申请 1ms 计时器精度，
  悬停与过渡按 120fps 排帧。
- 选择器检查入口由 `analyze_html` 改为 `analyze_page`：同一份报告同时支持
  HTML 页面与 JSON 接口，`check` 命令和界面「检查选择器」共用。
- 目录整理：`assets-src/` 与 `docs/concepts/` 合并为 `design/source/` 与
  `design/concepts/`；`tools/` 三个素材脚本、素材说明、README 与日志里的
  路径同步更新，`.gitignore` 改为整体忽略 `design/`。
- 清理临时文件：删除 `.tmp/bili.html` 与空的 `.screenshots/.tmp`，避免把
  B 站调试页面和截图工作目录留在工程里。
- README 的目录树补上 `design/` 与 `data/`，并注明 `WebCrawler/` 是构建产物。
- 导航只保留一套：移除顶部四个可点击页签，顶部改为「当前分区」标识，
  切换视图统一走左侧编号索引栏，减少两套入口的歧义。
- 右侧指标重排：页数 / 用时留在主视觉做快速总览；右栏只显示详情页、重复、
  失败、吞吐、错误率、输出体积与库内累计，避免两处重复读数。
- 正文字号从 10pt 提到 11pt（仅窄体代码标签保留 10pt），行高与按钮尺寸
  同步放大，1024 级别宽度下不用再凑近看。
- 默认窗口尺寸放宽到 1040×820 起，窄屏右栏自动收起；主视觉底图左侧加一层
  石墨渐隐罩，标题与读数压在最亮处也能读清。
- 结果预览的空态提示从表格中心移到底部，表格高度不足 46px 时自动隐藏，
  不再压住表头。
- 站点视图的字段表按数据源切换表头：HTML 显示「容器 / 选择器 / 属性 / 多值」，
  JSON 显示「数组 / 点路径 / 兜底」，避免把点路径误读成 CSS 选择器。

### 修复

- 设置面板保存后「字体粗细」被 `_collect_settings()` 覆盖回默认值，导致选
  「加粗」保存后重启仍是常规：现在会随主题 / 字号一起写入 `settings.json`。
- 设置保存失败不再静默：写不进 `settings.json` 时在日志与 Toast 里明确提示，
  而不是继续显示「设置已保存」。
- 设置窗口高度改为跟随屏幕高度，小屏上也能露出底部「保存 / 取消」，不会点不到。
- 设置窗口在矮屏上仍可能把「保存 / 取消」挤出屏幕外（表单太长）：改为
  **底部按钮固定、表单区独立滚动**，窗口居中且不再超过屏幕高度。
- JSON 源的列表为空时，检查报告给出点路径、Referer / Cookie、接口错误码三类
  排查提示，不再套用「页面是否 JS 渲染」的 HTML 建议。
- JSON 字段的正则在加载配置时就编译校验，写错会立即报错，不再等到抓取
  中途对每条数据执行 `re.search` 时才抛异常。
- JSON 字段的 `default` 为 `0` / `false` 时不再被 `or ""` 吞成空字符串，
  缺失字段能按配置保留原值。
- JSON 源误设 `max_pages > 1` 时改为明确提示「接口源暂不支持翻页」，
  不再给出「补充 next 规则」这种与 JSON 源相矛盾的修复建议。
- 选择器检查报告的容器标签按源类型显示：HTML 叫「容器选择器」，JSON 叫
  「容器点路径」，CLI 与检查窗口同步。
- JSON 解析失败（返回网页而不是接口数据）会记错误并传给界面的诊断条，
  不会静默抓到 0 条就结束。
- 预览空态文字压在表头上：改为贴底显示，高度不足时隐藏，表头始终可读。
- 矮窗口下结果预览被日志高度挤没：收起阶段轨并把日志压到两行，恢复窗口
  后自动还原。
- 次级按钮禁用态与可用态太像：禁用时退回卡片底色并改用虚线边框，停止 /
  暂停 / 导出 / 清空一眼能看出当前不可点。
- 光标停在日志搜索框时按 Esc 会连带停止抓取：现在输入框内的 Esc 只清空
  输入，停止键只在非输入状态下生效。
- 上次停在 `demo_json` 或从历史里重跑 JSON 示例时，会先启动本机服务再选中
  站点，不再出现「配置里已经没有站点」。

### 验证

- 158 个单元测试通过（本轮新增 9 个 JSON 源用例 + 5 个离线示例用例 +
  8 个数据能力用例：HTML / JSON 替换顺序、空旧值拦截、JSON 字段与表单往返、
  JSON 表单拒绝翻页）。
- 站点编辑器实拍：HTML 模式显示选择器 / 属性 / 多值；切到 JSON 后属性与多值
  收起、容器改为数组点路径、翻页与详情卡片隐藏；清洗弹窗的正则 / 默认值 /
  顺序替换完整可见。
- 离线示例 GUI 流程自检：点「试跑示例」后自动选中 `demo_local`，写入
  3 条、预览显示 3 行、页脚显示 `demo_local.csv`，全程未联网。
- JSON 示例 GUI 流程自检：命令面板「试跑 JSON 示例」选中 `demo_json`，
  `source=json`、写入 3 条、预览 3 行、页脚显示 `demo_json.csv`。
- 本地 HTTP 端到端：JSON 接口源抓 2 条并落盘，字段取到 `owner.name` /
  `stat.view`，不翻页、不误开详情页；把 HTML 当 JSON 解析时统计 1 次错误并
  上报 `list` 阶段诊断。
- 源码启动自检：`python launcher_gui.py --smoke` 退出码 0，界面装配与检查
  报告的新字段均正常。
- 新版界面实拍：1280×940 空闲态、运行态、1060×820 窄屏态各一张；确认
  导航只剩一套、站点 chip 可见、右栏空闲摘要完整、窄屏自动收起指标栏、
  矮屏仍能看到结果预览。
- 设置窗口在 540×820 下实拍：字号提升后表单仍可滚动，底部「保存 / 取消」
  完整可见。
- 快捷键浮层自检：`?` 可打开并列出 8 组按键；输入框聚焦时按 `?` 不会弹层，
  Esc 也不会误停抓取。
- 真实按键自检：`event_generate("<question>")` / `<KeyPress-question>` /
  `<Shift-Key-question>` 都能打开帮助浮层，`Ctrl+F` 会把焦点送到日志搜索框。
- 窄屏实拍复核：1060×820 下新增「JSON 示例」链接后，站点行不溢出，
  右栏自动收起、预览仍可见。
- 1280 窗口实拍确认：按钮行预算、阶段轨第三行、深色标题栏；设置面板新增
  「字体粗细」一行后，底部保存按钮仍完整可见。
- 设置保存闭环自检：在临时目录里把字重选为加粗、主题选冷钢灰、字号 125%
  保存后，`settings.json` 写入正确，重新加载读回同样的值。
- 540×600 矮窗口自检：保存键固定在底部、表单区可滚动，保存后写入成功。
- 刷新压力自检：一帧灌入 2000 条数据（4200 条消息），合并处理约 70ms，
  预览按 500 行封顶、日志只保留末尾，界面无卡死。
- 动效实测：500ms 补间实际 61 帧，约 120fps（已申请 1ms 计时精度）。
- 界面自检 12 项全过：四个视图切换、命令面板开关、本轮预算、阶段轨三行、
  预览批量插入、日志批量写入、设置保存闭环。
- 目录整理后全量测试仍通过，素材脚本默认路径与 README / NOTICE 引用一致。
- B 站评论接口实跑：`check` 命中 3 条、字段填充率 100%；`run` 写入
  `data/bilibili_comments.csv` / `.jsonl`，`python launcher_gui.py --smoke`
  退出码 0。
- 匿名边界复核：不带 buvid3/buvid4 返回 `-352`；带 Cookie 后稳定返回 3 条
  热评；`sort=0` 返回 0 条，确认是服务端限制而非解析问题。

### 暂缓 / 待续

- **B 站全量评论**：匿名只能拿 3 条热评 + 1 条置顶，`sort=0` 直接 0 条；
  要全量必须登录态，或改抓弹幕（需要新增 XML 源），本轮不做。
- **B 站排行榜**：仍暂缓；不再安装 Chromium，接口方案保留。
- **交付体积**：`picker_deps` 约 106MB，交付包按需裁剪；缺少它时点选 / 渲染
  会提示缺少依赖，其余功能正常。
- 恢复开发时的顺序：先定数据源（弹幕 / 登录评论），再补 XML 源或 Cookie
  持久化，最后才考虑翻页与增量。

### 本轮文件地图

| 文件 | 变化 |
| --- | --- |
| `crawler/ui/app.py` | 底图贴图、状态块与四步流程画布化、深色标题栏、本轮预算、阶段轨上下文、按帧合并队列、批量日志、保存闭环、1ms 计时精度；新增站点 chip、右栏空闲态、窄屏折叠与矮窗压缩；快捷键帮助与输入框 Esc 保护；离线示例接入与退出清理 |
| `crawler/ui/editor.py` | 数据源切换、JSON 点路径表单、字段清洗弹窗、replace 往返 |
| `crawler/config.py` | `replace` 规则解析与校验（HTML / JSON） |
| `crawler/parser.py` | 取值后按顺序替换，再执行正则 |
| `crawler/offline_demo.py` | 本机只读示例服务 + `demo_local` / `demo_json` 站点配置 |
| `assets/demo/quotes.html` | 离线示例页面（5 条数据） |
| `tests/test_offline_demo.py` | 示例服务、robots 404、HTML / JSON 两条抓取链路 |
| `crawler/ui/widgets.py` | 阶段轨高度 64 + 三行上下文 + 签名去重；移除旧的 `HeroFlow`；顶部改为当前分区标识；禁用按钮虚线边框；索引栏字号 11pt |
| `crawler/ui/fx.py` | 迷你曲线 / 构成图 / 进度条在不可见或数值未变时跳过重绘 |
| `crawler/ui/motion.py` | `FRAME_MS` 20 → 8，配 1ms 计时精度 |
| `crawler/ui/theme.py` | 字重常量、DWM 深色标题栏、材料分层说明；正文与辅助信息 11pt |
| `crawler/ui/settings.py`、`settings_dialog.py` | `font_weight` 持久化、可滚动表单、固定底部按钮 |
| `crawler/ui/preview.py` | `add_many` 批量插入，只刷新最后一行与一次滚动；空态提示贴底并自适应高度 |
| `crawler/config.py` | `source` 字段、JSON 点路径规则、禁止 JSON 翻页 / 详情 |
| `crawler/parser.py` | `extract_items_json` / `json_path` / `_json_item` |
| `crawler/spider.py` | JSON 分支、解析失败诊断、JSON 源不翻页 |
| `crawler/selector_check.py` | `analyze_page` 统一 HTML / JSON、报告源类型与 JSON 排查提示 |
| `crawler/ui/check_dialog.py` | 容器标签按源类型显示「选择器 / 点路径」 |
| `tools/make_hero_backdrop.py` | 新增，生成 1280×156 虚化底图；左侧加石墨渐隐罩 |
| `assets/theme/hero-blur.png` | 新增底图产物（含渐隐罩） |
| `docs/gui.png` | 更新为 1280×940 新版界面截图 |
| `design/` | 原 `assets-src/` 与 `docs/concepts/` 合并 |
| `tests/test_config.py`、`test_parser.py`、`test_selector_check.py`、`test_spider.py`、`test_editor.py` | JSON 源用例、字段清洗、JSON 表单往返、改名后的入口、本地端到端 |
| `tests/fixtures/ranking.json` | JSON 接口样例数据（离线端到端用） |
| `README.md`、`.gitignore`、`assets/theme/NOTICE.md` | 目录树、忽略规则、素材路径同步 |
| `config/sites.yaml` | 新增 `bilibili_comments` JSON 示例（buvid Cookie、robots 例外、换行清洗） |
| `docs/配置化网页爬虫-技术说明.docx` | 新增，一页技术说明（架构 / 数据通路 / 取舍 / 配置示例） |
| `docs/待解决问题清单.docx` | 新增，交付评审用的问题与待确认项 |
| `crawler/__init__.py`、`version_*.txt`、`installer.iss` | 版本对齐 1.7.0 |

## 写法约定

新增一条时照下面四步，避免日志变成流水账：

1. **归类**：新能力进「新增」，行为或视觉变化进「变更」，修问题进「修复」，
   自检结果进「验证」。
2. **一行说清**：`做了什么 → 为什么 / 影响范围`，专有名词用反引号标出文件或配置项。
3. **可回溯**：涉及素材、配置、打包的改动，写清生成脚本与产物路径。
4. **版本对齐**：只有重大更新才动版本号；发版时把「未发布」改成
   `[1.6.1] - YYYY-MM-DD`，并同步 `crawler/__init__.py`、`version_gui.txt`、
   `version_cli.txt`。日常小修小补继续留在「未发布」即可。
