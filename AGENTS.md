# AGENTS.md · AI 接手说明

> 给 AI / 自动化代理的项目入口。人类读者请先看 [README](README.md) 与
> [docs/维护者手册.md](docs/维护者手册.md)。
>
> 本文件只写**事实、命令、边界和索引**；为什么这么设计、放弃了什么，见
> [DEVLOG.md](DEVLOG.md)。面向使用者的变化见 [CHANGELOG.md](CHANGELOG.md)。

## 1. 接手顺序（必读）

1. 读 `DEVLOG.md` 的 §1 当前基线、§2 版本号规则、最近 1–2 条会话记录。
2. 读本文件 §4 代码地图、§5 数据契约、§6 硬约束。
3. 需要改功能时，再读 `docs/维护者手册.md` 的「架构」「扩展」「发版」三章。
4. 动手前跑一次 `tools\check.ps1`，确认基线是绿的；改完再跑一次。

## 2. 项目一句话

Windows 桌面网页采集工具：用 YAML 描述站点（起始页、列表容器、字段、翻页、详情、
去重键），代码负责请求、解析、翻页、详情补字段、去重与落盘；站点差异尽量收敛到配置，
换一个网站通常不改代码。

**不做什么**：不破解验证码、不绕过登录 / 风控、不伪造浏览器指纹；默认遵守
robots.txt；只面向公开页面与用户自有登录态。

## 3. 当前基线（2026-11-24）

| 项目 | 值 |
|---|---|
| 版本 | `1.38.5`，三处版本文件必须一致：`crawler/__init__.py`、`version_gui.txt`、`installer.iss` |
| 测试 | 827 个离线测试（`unittest`，含本地 HTTP 端到端） |
| 静态检查 | ruff，`select = ["E4","E7","E9","F"]`，行宽 120 |
| 成品 | `WebCrawler/` 约 23 MB（含交接文档）；`WebCrawler.exe` 约 21.50 MB；无 `picker_deps` |
| 体检 | `docs/health-check.md` 当前 42/42 项通过 |
| 运行环境 | Python 3.9+（CI 用 3.12）；Windows 11 为主要验证环境 |

## 4. 代码地图

主链路（内核不依赖界面，可单独跑 CLI / 测试）：

```
cli.py / ui  →  runner.py（一次抓取的编排）→  spider.py
                                              ├ fetcher.py（+ cdp.py）→ parser.py
                                              └ pipeline.py / failures.py / snapshot.py
```

| 路径 | 职责 | 什么时候改 |
|---|---|---|
| `crawler/config.py` | YAML → 强类型 dataclass；预编译选择器、拒绝未知键、校验取值 | 新增/调整配置字段 |
| `crawler/fetcher.py` | 会话、UA、按 host 限速、重试、robots、编码、登录态；`render` 转 `cdp.py` | 请求层行为 |
| `crawler/cdp.py` | 系统 Edge / Chrome 的 DevTools 协议；JS 渲染、页面动作、点选 | 浏览器驱动 |
| `crawler/parser.py` | CSS / XPath / 点路径取值、多值、清洗、翻页链接 | 解析规则 |
| `crawler/autodetect.py` | 从页面结构自动识别容器 / 字段 / 下一页 | 一键抓、编辑器向导 |
| `crawler/runner.py` | 一次抓取的用例：组装请求、落盘、失败清单、快照；CLI 与界面共用 | 运行参数、关闭顺序、回调 |
| `crawler/crawl_diagnostics.py` | 采集诊断、首屏历史命中与字段填充率 | 采集质量与诊断条 |
| `crawler/site_pack.py` | 离线站点包：zip 里是站点配置、HTML/JSON 样本和说明；导入后抓取读本地文件 | 分享一个可离线复现的站点 |
| `crawler/spider.py` | 翻页推进、详情补字段、sitemap 遍历、失败记录、统计 | 调度流程 |
| `crawler/pipeline.py` | 字段顺序、去重、CSV / JSONL / SQLite / Excel / MySQL 边抓边写 | 输出格式 |
| `crawler/storage.py` / `storage_mysql.py` | SQLite / MySQL 跨次去重与 upsert | 落盘实现 |
| `crawler/selector_check.py` | `check` 与界面共用的选择器检查 | 检查逻辑 |
| `crawler/sitemap.py` | sitemap 解析、递归、过滤、`collect_rule` | sitemap 模式 |
| `crawler/retry.py` | 失败清单补跑（详情页 / 列表页 / sitemap） | 重跑逻辑 |
| `crawler/scheduler.py` | Windows 计划任务创建 / 删除 / 查询、任务校验 | 定时任务 |
| `crawler/cli.py` | `run/list/check/retry/login/refresh/cookies/accounts/tasks/api/config/har/probe/templates/check-config`；`templates import-pack` / `export-pack` 是离线站点包 | 命令行 |
| `crawler/ui/app.py` + `ui/panels/` | 窗口装配与各面板（mixin）；只调内核 API | 界面行为 |
| `crawler/ui/editor.py` / `picker.py` | 站点表单、浏览器点选 | 配置编辑体验 |
| `launcher_gui.py` | 统一入口：默认 GUI，`--cli` 走命令行，`--smoke` 自检 | 启动逻辑 |
| `tools/check.ps1` | compileall + ruff + import-linter + 全量测试 | 日常检查 |
| `tools/health_check.py` | 打包版、干净目录、预设、登录、实验功能的系统体检 | 发版前 |
| `build_exe.ps1` / `installer.iss` | PyInstaller 打包 / 可选安装包 | 发版 |

## 5. 数据契约（改动前先确认）

- **配置**：一个站点是 `SiteConfig`；核心字段见 `crawler/config.py` 的 dataclass。
  常用：`start_urls`、`list`、`next`、`detail`、`unique_by`、`max_pages`、`delay`、
  `render`、`storage_state`、`request`、`cursor`、`actions`、`sitemap`、`extract`。
- **页数上限**：普通站点看 `max_pages`；配了 `sitemap` 时看 `sitemap.max_urls`，
  统一用 `SiteConfig.page_limit` 取当前模式的上限（界面显示也用它）。
- **入口**：统一用 `SiteConfig.entry_url`；仅配 sitemap 时它就是 sitemap 地址。
- **输出**：`csv` / `jsonl` / `sqlite` / `xlsx` / `mysql`；`both` = csv+jsonl，
  `all` = csv+jsonl+sqlite+xlsx。CSV 带 BOM，列表值用 `" \| "` 拼接，JSONL 保留结构。
- **去重**：`unique_by` 生成条目签名；SQLite / MySQL 跨次去重，CSV / JSONL 默认追加，
  开启自动去重时额外维护 SQLite 索引。
- **路径**：配置里的 `output` 是相对路径时，GUI 相对 exe / 项目根目录解析；运行时数据在
  `data/`，不提交。
- **登录态**：`storage_state` 为 Playwright 格式（cookies / origins.localStorage）；
  账号与登录态用 Windows DPAPI 加密，密码不回显、不进日志。
- **离线样本**：站点可选 `fixtures`（相对项目目录的样本文件夹）。设置后 `Fetcher`
  按 URL 路径读本地 HTML / JSON，缺文件即失败，不访问网络。站点包导入时写入
  `data/fixtures/<key>/`，起始地址使用 `http://pack.invalid/...`。

## 6. 硬约束（不要破坏）

1. 界面层只调内核 API：不在 `crawler/ui/` 里直接发请求、解析 HTML 或写文件。
2. 配置格式与落盘格式是对外契约；改之前先看 `DEVLOG.md` §2 和当前基线，不要凭记忆改。
3. 新增第三方依赖：同步 `requirements.txt`、`build_exe.ps1` 里的 import 检查列表、
   CI 安装步骤；能用标准库就不加依赖。
4. 测试必须离线：用本地 HTTP / mock；不要引入需要外网的用例。
5. 不破解验证码、不绕过登录 / 风控；robots 默认开启。
6. 成品目录只放运行所需与交接说明：exe、`config/`、`assets/`、README、CHANGELOG、
   `AGENTS.md`、`docs/` 下的截图与说明；不要把 `design/`、`data/`、`settings.json`、
   `.venv` 打进包。
7. 版本号由项目负责人敲定；不要自行升版本。发版时六处同步见 §7。
8. 渲染 / 点选依赖系统 Edge 或 Chrome（CDP），不重新引入 Playwright 或 `picker_deps`。

## 7. 改动流程

1. 搜索并读完相关模块与对应测试（`tests/test_*.py`）。
2. 先补 / 改测试，再改内核；界面最后接线。
3. 跑 `powershell -ExecutionPolicy Bypass -File tools\check.ps1`。
4. 涉及打包 / 版本 / 界面时：`build_exe.ps1` → `WebCrawler.exe --cli --version` →
   `WebCrawler.exe --smoke`（界面自检不带 `--cli`）；必要时跑 `tools\health_check.py`。
5. 更新 `CHANGELOG.md`（面向使用者）与 `DEVLOG.md`（面向开发者，追加会话记录）。
6. 发版同步六处：`crawler/__init__.py`、`version_gui.txt`、`installer.iss`、
   README 徽章与测试数、`CHANGELOG.md`、`DEVLOG.md` §1。

## 8. 验证矩阵

```powershell
# 日常：语法 + ruff + import-linter + 全量离线测试
powershell -ExecutionPolicy Bypass -File tools\check.ps1

# 打包并验证版本 / 冒烟
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
.\WebCrawler\WebCrawler.exe --cli --version
.\WebCrawler\WebCrawler.exe --smoke

# 发版前：系统体检（写 docs\health-check.md）
.\.venv\Scripts\python.exe tools\health_check.py

# 生成可转移存档（标准包 / 全量包）
.\.venv\Scripts\python.exe tools\make_archive.py
```

## 9. 已知坑

- **PowerShell 5.1**：不支持 `&&` / 三元 / 空合并；用 `;` 和 `if/else`。脚本保存为
  UTF-8 with BOM，否则英文系统上 PS 5.1 解析中文会出错。
- **PyInstaller onefile**：解压到 `%TEMP%`。若 `.venv` 的 python.exe 带 Low 完整性标签，
  会报 `Could not create temporary directory!`；`build_exe.ps1` 已用 `icacls` 修正。
  个别机器的安全软件会拦 Temp 解压，可换一个可写 TEMP 验证。
- **sitemap 模式**：`max_pages` 不生效，上限是 `max_urls`；CLI 会提示这一点。
- **render / 点选**：浏览器按需启动，单实例单页面，渲染是串行的；企业策略禁用远程调试时
  会失败，可用 `WEBCRAWLER_BROWSER` 指定浏览器路径。
- **CI / Release**：主题图标缺失时使用仓库图标。启动首帧为 `assets/startup.png`，
  修改启动场景后可在 Windows 开发环境运行 `tools/capture_startup.py` 重新生成。
- **体检**：外网站点域名无法解析时标记「跳过」，不算产品失败。

## 10. 文档索引

| 读者 | 文档 | 用途 |
|---|---|---|
| 使用者 | [README.md](README.md) | 安装、图形界面、配置详解、CLI、排错 |
| 维护者 | [docs/维护者手册.md](docs/维护者手册.md) | 架构、扩展、测试、发版、交接 |
| 评审 / 对外 | `docs/配置化网页爬虫-技术说明.docx`、`docs/待解决问题清单.docx` | 一页纸说明与待决项 |
| AI / 交接 | 本文件、[DEVLOG.md](DEVLOG.md) | 基线、版本规则、每轮取舍 |
| 变更记录 | [CHANGELOG.md](CHANGELOG.md) | 面向使用者的逐版结果 |

## 11. 交接检查清单

- [ ] `tools\check.ps1` 通过（827 测试，含 import-linter）
- [ ] 三处版本文件一致，README 徽章 / 测试数同步
- [ ] `WebCrawler.exe --cli --version` 与 `WebCrawler.exe --smoke` 正常
- [ ] 成品体积无异常增长，目录里无 `picker_deps`
- [ ] 分享成品前删除 `WebCrawler\data\` 与 `WebCrawler\settings.json`（含密钥 / 运行数据），
      或直接用 `tools\make_archive.py` 生成标准包
- [ ] `CHANGELOG.md` 与 `DEVLOG.md` 已追加本轮记录
- [ ] 发版时两份 docx 的版本、测试数、体积已更新
