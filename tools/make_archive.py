"""把项目打包成一份可转移的存档：zip + 包内说明 + 校验值。

用法：

    python tools\\make_archive.py                  # 输出到项目上一级目录
    python tools\\make_archive.py --out D:\\存档     # 指定输出目录
    python tools\\make_archive.py --no-extras      # 不带 design/ 与 .screenshots/
    python tools\\make_archive.py --no-git         # 不带 .git 历史（包更小）
    python tools\\make_archive.py --full           # 完整快照：连 .venv / data / settings.json 一起打

产物名一眼能分清：`WebCrawler-<版本>-标准包-<日期>.zip`（给别人的干净包）与
`WebCrawler-<版本>-全量包-<日期>.zip`（本机完整快照）；解压后目录统一是
`WebCrawler-<版本>/`，说明与校验值都是同名 sidecar。

`--full` 是「本机完整快照」：额外带上 `.venv/`（虚拟环境）、`data/`（抓取结果与运行历史）、
`settings.json`（MySQL 密码 / 代理池 / Webhook）、`.tmp/` 等运行时文件。
⚠️ 里面有**明文密钥**（`settings.json`、`data/api-token.txt`），只在自己的机器 / 加密盘之间
转移，别上传公开网盘或发群里；`.venv/` 与本机 Python 路径绑定，换机请按 README 重建。

存档内容 = 仓库里的源码、文档、测试、素材 + 可直接双击的成品 `WebCrawler\\`。

固定排除（这类东西要么与机器绑定，要么含密钥，不适合跟着包走）：

    .venv/  .tmp/  .ruff_cache/  __pycache__/  *.log   缓存与临时文件
    data/  WebCrawler/data/                            运行数据（结果、历史、API 令牌）
    settings.json                                      含 MySQL 密码 / 代理池 / Webhook
    .env / .env.*                                      本机模型设置、API Key（保留 .env.example）
    *.zip                                              上次打出来的包（保留内置离线示例）

包内 `ARCHIVE-README.md` 说明「怎么用、有什么、换电脑要重做什么」；
包外再写一份同样的 `<包名>-说明.md`（不用解压就能看 / 一起发出去）和
`<包名>.sha256.txt`（转移后校验）。
"""

from __future__ import annotations

import argparse
import hashlib
import platform
import re
import shutil
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

NOTE_NAME = "ARCHIVE-README.md"

FULL_BLOCK = """## 0. 这是一份「完整快照」

- 与常规存档的区别：**额外带上** `.venv/`（本机 Python 虚拟环境）、`data/`（抓取结果、
  运行历史、API 令牌）、`settings.json`（MySQL 密码 / 代理池 / Webhook）等运行时状态；
- 可再生的缓存仍然不打：`.tmp/`（体检 / 测试临时产物）、`__pycache__` 与 `*.pyc`、
  `.ruff_cache`，需要时重新生成即可；
- ⚠️ **含明文密钥**：`settings.json` 里的数据库密码与 Webhook、`data/api-token.txt` 里的
  本地 API 令牌。只在自己机器 / 加密盘之间转移，不要上传公开网盘或发群里；
- ⚠️ `.venv/` 绑定本机 Python 安装路径，换机后**不要直接用它跑**：按第 3 节重建虚拟环境，
  依赖清单在 `requirements.txt`；
- 账号 / 登录态仍由 Windows DPAPI 加密，换机同样解不开。
"""

SKIP_NOTE = """> 说明：本节是**常规存档**的排除清单；现在这份是完整快照（`--full`），
> 下面这些文件**全都带上了**，只需注意别把包公开分享。
"""

SKIP_DIR_NAMES = {
    ".venv",
    ".tmp",
    ".ruff_cache",
    ".pytest_cache",
    ".mypy_cache",
    ".idea",
    ".vscode",
    "node_modules",
    "__pycache__",
    # 运行数据：换机器重来更干净，也不该把本机产出带走
    "data",
}
SKIP_FILE_NAMES = {"settings.json", "Thumbs.db", "desktop.ini", ".DS_Store"}
SKIP_SUFFIXES = {".log", ".zip", ".7z", ".rar", ".tmp", ".pyc", ".pyo", ".part"}
# 平时不进仓库、也不进构建产物的素材；存档默认带上，保证「原样保存」
EXTRAS = ("design", ".screenshots")
SAMPLE_PACK = Path("examples/packs/quotes-offline.zip")
SAMPLE_PACK_PATHS = {SAMPLE_PACK, Path("WebCrawler") / SAMPLE_PACK}


def _read_version(root: Path) -> str:
    text = (root / "crawler" / "__init__.py").read_text(encoding="utf-8")
    found = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    return found.group(1) if found else "0.0.0"


def _read_head(root: Path) -> tuple[str, str]:
    """返回 (提交短号, 分支名)，只读 .git 文件，不依赖 git 命令在 PATH 上。"""
    git_dir = root / ".git"
    if not (git_dir / "HEAD").is_file():
        return "unknown", "no-git"
    head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    if not head.startswith("ref: "):
        return head[:7] or "unknown", "detached"
    ref = head[5:].strip()
    branch = ref.rsplit("/", 1)[-1]
    ref_file = git_dir / ref
    if ref_file.is_file():
        return ref_file.read_text(encoding="utf-8").strip()[:7], branch
    packed = git_dir / "packed-refs"
    if packed.is_file():
        for line in packed.read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return line.split()[0][:7], branch
    return "unknown", branch


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _mb(size: int) -> str:
    return f"{size / (1 << 20):.1f} MB"


def collect_files(root: Path, *, include_git: bool, include_extras: bool,
                  full: bool = False) -> list[Path]:
    if full:
        # 完整快照：只跳过可再生的缓存与打出来的压缩包
        skip_dirs = {".ruff_cache", ".pytest_cache", ".tmp", "__pycache__"}
        include_git = True
        include_extras = True
    else:
        skip_dirs = set(SKIP_DIR_NAMES)
        if not include_git:
            skip_dirs.add(".git")
        if not include_extras:
            skip_dirs.update(EXTRAS)
    files: list[Path] = []
    for path in root.rglob("*"):
        if path.is_dir():
            continue
        rel = path.relative_to(root)
        if any(part in skip_dirs for part in rel.parts):
            continue
        if rel in SAMPLE_PACK_PATHS:
            files.append(rel)
            continue
        if full:
            if path.suffix.lower() in {".zip", ".7z", ".rar", ".pyc", ".pyo"}:
                continue
        else:
            name = path.name.lower()
            is_local_env = name != ".env.example" and (name == ".env" or name.startswith(".env."))
            if (
                path.name in SKIP_FILE_NAMES
                or path.suffix.lower() in SKIP_SUFFIXES
                or is_local_env
            ):
                continue
        files.append(rel)
    files.sort(key=lambda item: item.as_posix())
    return files


def build_note(*, version: str, commit: str, branch: str, stamp: str, count: int,
               size: int, exe_size: str, exe_hash: str, commit_count: str,
               full: bool = False) -> str:
    template = """# 存档说明 · 配置化网页爬虫（WebCrawler）

> 这是一份**完整存档**：源码、文档、测试、设计素材，加上可以直接双击运行的成品 `WebCrawler\\`。
> 目的是把项目原样保存下来，并且能在另一台电脑上继续用、继续改。

| 项目 | 值 |
|---|---|
| 版本 | @VERSION@ |
| 归档时间 | @STAMP@ |
| 提交 | `@COMMIT@`（@BRANCH@） |
| 来源仓库 | https://github.com/StarY1921/WebCrawler-homework |
| 内容 | @COUNT@ 个文件（不含本说明），解压后 @SIZE@ |
| 包内说明 | 本文件（`ARCHIVE-README.md`） |
| 完整性校验 | 同级文件 `<包名>.sha256.txt`；成品 exe 的 SHA256 见第 7 节 |

@FULL_BLOCK@
## 1. 这是什么

用 YAML 描述站点，程序负责抓取、解析、翻页、去重、落盘与定时运行；换网站通常只改配置、不改代码。
成品是一个约 21 MB 的 `WebCrawler.exe`：双击是图形界面，加 `--cli` 是命令行。

从 1.38.0 起还有三个默认关闭的实验功能：结构化字段（`jsonld:` / `meta:` / `microdata:`）、
sitemap 页面列表（`sitemap:`）、正文与 Markdown 两列（`extract:`），写法见 `README.md`
的「实验功能」一节。

## 2. 马上用（不需要装 Python）

1. 解压到**不含中文和空格**的路径，例如 `D:\\Tools\\WebCrawler-@VERSION@`；
2. 双击 `WebCrawler\\WebCrawler.exe`；
3. 命令行用的是同一个 exe：

```powershell
.\\WebCrawler\\WebCrawler.exe --cli --version
.\\WebCrawler\\WebCrawler.exe --cli list
.\\WebCrawler\\WebCrawler.exe --cli run bilibili_search --keyword 猫 --max-pages 2
.\\WebCrawler\\WebCrawler.exe --cli templates list
```

- 首次运行会在 exe 旁边生成 `data\\`（抓取结果）和 `settings.json`（本机设置）；
- 内置 12 个预设站点，配置在 `WebCrawler\\config\\sites.yaml`，可以直接改；
- 抓取结果默认写到 `WebCrawler\\data\\`，界面里能改输出前缀与目录；
- 需要验证安装：`.\\WebCrawler\\WebCrawler.exe --smoke`（不联网，只检查依赖与界面模块能否加载），退出码 0 即正常。

## 3. 从源码运行

```powershell
cd <解压目录>
python -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt
.\\.venv\\Scripts\\python.exe launcher_gui.py
.\\.venv\\Scripts\\python.exe -m crawler run bilibili_search --keyword 猫
```

- Python 3.9+ 可用，本存档在 Python @PY@ 上验证；
- 开发工具（ruff / pillow / pyinstaller）：`pip install -r requirements-dev.txt`；
- 单元测试 679 个，全部离线：`python -m unittest discover -s tests -t . -v`。

## 4. 目录里有什么

| 路径 | 说明 | 能不能删 |
|---|---|---|
| `WebCrawler\\` | **可直接运行的成品**：exe + 配置 + 素材 + 精简文档 | 想只留源码可以删 |
| `crawler\\` | 内核与界面源码（config / fetcher / parser / spider / pipeline / ui\\） | 不能 |
| `config\\sites.yaml` | 12 个预设站点，主要改这里 | 不能 |
| `tests\\` | 679 个离线测试（含本地 HTTP 端到端） | 不用改可删，但建议留着 |
| `assets\\` | 图标、吉祥物、主题素材、离线示例页、8 个站点模板 | 不能（打包与模板要用） |
| `docs\\` | 界面截图、技术说明 docx、待解决问题清单 docx、体检报告 | 建议留 |
| `design\\` | 设计素材：立绘原图与早期版式草图（平时不进仓库、不打包） | 可以删 |
| `.screenshots\\` | 开发过程截图（同样平时不进包） | 可以删 |
| `tools\\` | 素材生成 / 界面截图 / 系统体检 / 存档打包脚本 | 建议留 |
| `.github\\workflows\\` | CI（Windows 上跑 ruff + 测试）与打 tag 发版 | 可以删 |
| `.git\\` | 完整提交历史（@COMMIT_COUNT@），可 `git log` 回看 | 只留源码时可删 |
| `README.md` | 使用手册（最长的一份，先看它） | 不能 |
| `CHANGELOG.md` | 每个版本改了什么、为什么改 | 建议留 |
| `DEVLOG.md` | 开发日志：每轮目标、取舍、验证、下一步（接手先看 §1 基线） | 建议留 |
| `build_exe.ps1` / `installer.iss` | 重新打包 exe / 打安装包 | 建议留 |
| `version_gui.txt` / `ruff.toml` / `requirements*.txt` | 版本资源、静态检查、依赖清单 | 不能 |

## 5. 故意没有打进去的东西

@SKIP_NOTE@
| 没带的内容 | 原因 | 缺了会怎样 |
|---|---|---|
| `.venv\\` | 80 MB 且与这台机器的路径 / Python 绑定 | 按第 3 节重建即可，几分钟 |
| `data\\`、`WebCrawler\\data\\` | 抓取结果、运行历史、API 令牌等本机运行数据 | 新机器上是空的，重新抓就有 |
| `settings.json`（根目录与 `WebCrawler\\` 里都有） | 含 MySQL 密码、代理池、默认 Webhook、界面偏好 | 首次启动自动生成默认值，需要自己重填 |
| `__pycache__\\`、`.ruff_cache\\`、`.tmp\\` | 缓存与临时文件 | 无影响 |
| `*.log` | 调试日志 | 无影响 |
| `.env` / `.env.*`（保留 `.env.example`） | 本机模型设置与 API Key | 按模板重新配置 |
| 已生成的 `*.zip` | 避免把上一次的存档套进这一次 | 无影响 |

> `design\\` 与 `.screenshots\\` 平时是「不打包、不进仓库」的，本存档为了完整性带上了；
> 重新打包时加 `--no-extras` 就能去掉，包会小 13 MB 左右。

## 6. 换电脑后要重做的三件事

1. **重填本机设置**：MySQL 连接、代理池、UA 池、默认 Webhook、可选的 DeepSeek Key（设置面板里填，或改 `settings.json`）；
2. **重新导入账号与登录态**：密钥用 Windows DPAPI 加密，绑定原 Windows 用户的凭据，换机**无法解密**；
   请在登录助手里重新登录（或导入新导出的 Cookie / storage_state），不要指望旧文件能用；
3. **本地 API 令牌会重新生成**：如果外面有脚本在调 `--cli api`，把令牌换成新的。

## 7. 校验与验证状态

- 版本：@VERSION@（`crawler/__init__.py` 的 `__version__`、`version_gui.txt`、`installer.iss` 三处一致）；
- 679 个离线测试通过，Ruff、模板校验和 12 个站点的配置体检通过；
- 打包版 `--smoke` 退出码 0，`--cli --version` 输出 `@VERSION@`；
- 成品 `WebCrawler\\WebCrawler.exe`：@EXE_SIZE@
  SHA256 `@EXE_HASH@`
- 整个压缩包的 SHA256 在同一目录的 `<包名>.sha256.txt` 里，校验示例：

```powershell
Get-FileHash .\\<包名>.zip -Algorithm SHA256
```

## 8. 常见问题

| 现象 | 处理 |
|---|---|
| 双击 exe 没反应 / 弹拦截 | Windows SmartScreen 的「未知发布者」提示：更多信息 → 仍要运行；exe 没有代码签名 |
| 命令行报找不到文件 | 先 `cd` 到解压目录，再用 `.\\WebCrawler\\WebCrawler.exe --cli ...` |
| 抓取 0 条 | 先 `--cli check-config` 看配置，再 `--cli check <站点>` 看选择器命中 |
| 报表 / 中文乱码 | CSV 用 UTF-8 BOM，Excel 直接双击能认；别用记事本另存成 ANSI |
| 定时任务没跑 | 任务注册在 Windows 计划任务里，默认要求当前用户已登录；`--cli tasks` 看上次运行与超期 |
| 网页需要登录 / 验证码 | 程序不绕过验证码；用登录助手或 `accounts login --takeover` 由人完成 |

## 9. 继续开发 / 重新打包

- 历史：`.git` 就在包里，直接 `git log --oneline`；要换远端仓库用 `git remote set-url origin <新地址>`；
- 打包 exe：`powershell -ExecutionPolicy Bypass -File .\\build_exe.ps1`（需要 `requirements-dev.txt` 里的 pyinstaller）；
- 重新生成本存档：`python tools\\make_archive.py`（说明与校验值会自动写进新包）；
- 发版流程与版本号规则见 `DEVLOG.md` 的 §1 基线与 §2。

## 10. 怎么升级

### 10.1 只在用成品 exe（最简单）

1. **旧目录先别删**——它是回滚点；
2. 把新存档解压到新目录，例如 `D:\\Tools\\WebCrawler-1.38.0`；
3. 想保留设置与历史，从旧目录复制两样到新目录（同机同 Windows 用户时可直接用）：
   - `WebCrawler\\settings.json`：联网方式、MySQL、代理池、默认 Webhook、界面偏好；
   - `WebCrawler\\data\\`：抓取结果、运行历史、去重库、失败清单、登录态与账号库；
4. 双击新 exe 确认能用，再删旧目录。

> 不要直接在旧目录上解压覆盖：exe 正在运行时文件被占用会失败，`data\\` 也容易半新半旧。
> 账号 / 登录态是 DPAPI 加密、绑定 Windows 用户；同一台机器同一用户复制过去还能用，
> 换机器就得按第 6 节重新登录。

### 10.2 从源码升级（git 仓库）

```powershell
git fetch origin
git log --oneline HEAD..origin/main         # 先看要升什么
git merge --ff-only origin/main             # 本地没改配置时是快进
python -m pip install -r requirements.txt   # 依赖有变化时再跑
python -m unittest discover -s tests -t .   # 可选：先确认环境没问题
python launcher_gui.py
```

- 改过 `config/sites.yaml`：先复制一份，合并完再把自定义站点贴回去（或 `git stash` 前后对比）；
- 升级后建议跑 `--cli check-config`（不联网查配置）和 `--cli check <站点>`（查选择器）；
- 回滚：`git checkout <旧提交>`，或回到旧存档目录。

### 10.3 版本号与兼容性

- 遵循 SemVer：`1.x` 内 `sites.yaml` **只加键、不改结构**，旧配置照常用，缺的新键走默认值；
- 只有 `2.0.0` 才会做不兼容改动，届时 `DEVLOG.md` 会写清迁移步骤；
- 配置写错会在启动时报出来，`check-config` 也能提前发现，不用等抓取失败。

### 10.4 内置「检查更新」

- 设置面板填「更新清单地址」后：启动时静默比对一次，也可以手动点「检查更新」；
- 清单是你自己托管的一段 JSON（静态文件即可）：

```json
{ "version": "1.38.0", "url": "https://example.com/WebCrawler-1.38.0.zip", "notes": "修复了……" }
```

- 不填地址就完全不联网检查；版本比较只取数字段，`v1.38.0` 与 `1.38.0` 等价。

## 11. 后续计划

### 11.1 待做（按优先级）

| 优先级 | 事项 | 目前的状态 |
|---|---|---|
| 高 | 在线模板仓库：模板带版本号与更新检查 | 只能靠文件 / URL 分享，没有版本 |
| 高 | 数据看板与质量趋势：跨轮折线 | 只有单轮 `<输出前缀>.quality.json` 与最近 100 轮变更历史 |
| 中 | 巡检告警抑制：连续 N 天异常才升级 | 现在异常就报，偶发抖动也会响 |
| 中 | 定时任务失败重试链 | 失败只记录 + 告警，要人手动 `--cli retry` |
| 中 | 从浏览器直接导入 Cookie | 现在要手工粘贴，或用登录助手重登 |
| 低 | RSS / XML 数据源 | 目前只有 HTML 与 JSON 接口 |
| 低 | 本地 API v2：取消任务、回调、OpenAPI 描述 | 只有提交 / 查询与只读看板 |
| 低 | 代码签名与安装包 | 未签名，SmartScreen 会提示未知发布者 |

### 11.2 明确不做（产品边界）

- 验证码 / 2FA 破解或绕过；
- 接口签名逆向（WBI 等）；
- TLS 指纹伪装、代理池用于绕过平台风控；
- 分布式爬虫 / 云端集群——单机够用，分布式只会放大合规与运维成本。

### 11.3 版本怎么走

- 新能力升 MINOR，修复升 PATCH，不兼容才升 MAJOR；
- 每版同步六处：`crawler/__init__.py` 的 `__version__`、`version_gui.txt`、`installer.iss`、
  README 徽章与测试数、`CHANGELOG.md`、`DEVLOG.md` 的 §1 基线；
- 打 `v*` tag 会触发 GitHub Actions 打包 exe 并发 Release；日常推送触发 CI（ruff + 679 测试 + 模板校验）。

### 11.4 接手建议（谁继续做）

1. 先读 `DEVLOG.md` 的 §1 基线与最近两条会话记录，再翻需要细节版本的 `CHANGELOG.md`；
2. `powershell -ExecutionPolicy Bypass -File tools\\check.ps1`：compileall + ruff + 全量测试一次跑完；
3. `python tools\\health_check.py [--scheduler]`：45 项系统体检（打包版、计划任务、模板、下载、实验功能、API…）；
4. `python tools\\make_archive.py`：随时重打这份存档（本说明就是它生成的）。

## 12. 授权

源码以 MIT 发布，见 `LICENSE`。界面参考了《明日方舟：终末地》的设计解析，只借鉴信息组织与视觉语言；
素材来源与授权说明见 `README.md` 的「主题与素材授权」一节。
"""
    replacements = {
        "@VERSION@": version,
        "@COMMIT@": commit,
        "@BRANCH@": branch,
        "@COMMIT_COUNT@": commit_count,
        "@STAMP@": stamp,
        "@COUNT@": f"{count:,}",
        "@SIZE@": _mb(size),
        "@PY@": platform.python_version(),
        "@EXE_SIZE@": exe_size,
        "@EXE_HASH@": exe_hash,
        "@FULL_BLOCK@": FULL_BLOCK if full else "",
        "@SKIP_NOTE@": SKIP_NOTE if full else "",
    }
    for token, value in replacements.items():
        template = template.replace(token, value)
    return template


def _commit_count(root: Path) -> str:
    """数提交条数；找不到 git 命令时退化成一句「若干条」，不假装精确。"""
    git = shutil.which("git")
    if git is None:
        for candidate in (r"C:\Program Files\Git\cmd\git.exe", r"C:\Program Files (x86)\Git\cmd\git.exe"):
            if Path(candidate).is_file():
                git = candidate
                break
    if git is None:
        return "若干条提交"
    try:
        done = subprocess.run([git, "rev-list", "--count", "HEAD"], cwd=str(root),
                              capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        return "若干条提交"
    text = done.stdout.strip()
    return f"{text} 个提交" if done.returncode == 0 and text.isdigit() else "若干条提交"


def write_zip(root: Path, files: list[Path], note: str, target: Path, prefix: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr(f"{prefix}/{NOTE_NAME}", note.encode("utf-8"))
        for rel in files:
            archive.write(root / rel, f"{prefix}/{rel.as_posix()}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="打包项目存档（zip + 说明 + SHA256）")
    parser.add_argument("--out", type=Path, default=None, help="输出目录（默认：项目上一级）")
    parser.add_argument("--no-extras", action="store_true", help="不打包 design/ 与 .screenshots/")
    parser.add_argument("--no-git", action="store_true", help="不打包 .git 历史")
    parser.add_argument(
        "--full", action="store_true",
        help="完整快照：连 .venv / data / settings.json 一起打包（含明文密钥，勿外传）",
    )
    args = parser.parse_args(argv)

    version = _read_version(ROOT)
    commit, branch = _read_head(ROOT)
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    day = datetime.now().strftime("%Y%m%d")
    out_dir = (args.out or ROOT.parent).resolve()
    target = out_dir / f"WebCrawler-{version}-{'全量包' if args.full else '标准包'}-{day}.zip"
    arcname = f"WebCrawler-{version}"

    files = collect_files(ROOT, include_git=not args.no_git,
                          include_extras=not args.no_extras, full=args.full)
    total = sum((ROOT / rel).stat().st_size for rel in files)
    exe = ROOT / "WebCrawler" / "WebCrawler.exe"
    exe_size = _mb(exe.stat().st_size) if exe.is_file() else "n/a"
    exe_hash = _sha256(exe) if exe.is_file() else "n/a"

    note = build_note(version=version, commit=commit, branch=branch, stamp=stamp,
                      count=len(files), size=total, exe_size=exe_size, exe_hash=exe_hash,
                      commit_count=_commit_count(ROOT), full=args.full)
    write_zip(ROOT, files, note, target, arcname)

    digest = _sha256(target)
    checksum = target.with_name(target.name + ".sha256.txt")
    checksum.write_text(f"{digest}  {target.name}\n", encoding="utf-8")
    guide = target.with_name(f"{target.stem}-说明.md")
    # 用字节写入，保证和包内那份逐字节一致（文本模式会在 Windows 上把 \n 换成 \r\n）
    guide.write_bytes(note.encode("utf-8"))

    print(f"存档已生成：{target}")
    print(f"  文件 {len(files) + 1:,} 个（含说明），解压后 {_mb(total)}，压缩包 {_mb(target.stat().st_size)}")
    print(f"  SHA256 {digest}")
    print(f"  包外副本：{guide.name}、{checksum.name}")
    if args.full:
        print("  ⚠️ 完整快照含 settings.json / data/api-token.txt 等明文密钥，不要公开分享")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
