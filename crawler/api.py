"""本地 HTTP API：让脚本 / 别的程序也能触发抓取、查任务健康。

设计取舍
--------
* 只用标准库 ``http.server``，不引入 FastAPI / Flask：打包体积和依赖都最小；
* 默认只监听 ``127.0.0.1``，必须带 ``Authorization: Bearer <令牌>``；
  令牌首次启动随机生成，存在 ``data/api-token.txt``（仅当前用户可读）；
* 抓取不改写进程内状态：每次请求起一个子进程跑 ``crawler run``，
  参数与命令行完全一致，失败也不影响 API 进程；
* 任务记录写进 ``data/api-jobs.json``，重启后还能看到最近的任务；
* 不做分布式调度、不开放外网、不提供删除 / 改配置这类写操作。

端点
----
=====================  ========  ======================================
``GET /health``        鉴权      版本、运行时长、正在跑的任务数
``GET /sites``         鉴权      站点列表（key / 名称 / 起始地址 / 页数）
``GET /tasks``         鉴权      定时任务健康；``?check=1`` 顺带核对系统任务
``GET /history``       鉴权      最近运行记录（``?limit=20``）
``POST /run``          鉴权      {site, keyword?, max_pages?, limit?, format?}
``GET /jobs``          鉴权      最近任务列表（``?limit=20``）
``GET /jobs/<id>``     鉴权      单个任务详情（状态、条数、日志末尾）
=====================  ========  ======================================
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import __version__
from .config import ConfigError, load_config
from .history import read_history

API_HOST = "127.0.0.1"
API_PORT = 8799
TOKEN_NAME = "api-token.txt"
JOBS_NAME = "api-jobs.json"
MAX_JOBS = 50
MAX_BODY = 64 * 1024
JOB_TIMEOUT = 3600.0
MAX_LOG_LINES = 40
_STAT_ITEM_RE = re.compile(r"写入条目\s*:\s*(\d+)")
_STAT_ERROR_RE = re.compile(r"失败次数\s*:\s*(\d+)")
_STAT_PAGE_RE = re.compile(r"列表页\s*:\s*(\d+)")


def token_path(base_dir: str | Path) -> Path:
    return Path(base_dir) / "data" / TOKEN_NAME


def jobs_path(base_dir: str | Path) -> Path:
    return Path(base_dir) / "data" / JOBS_NAME


def load_or_create_token(base_dir: str | Path) -> str:
    """读取本机 API 令牌；不存在时生成 32 位随机串并限制文件权限。"""
    path = token_path(base_dir)
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    if text:
        return text
    token = secrets.token_hex(16)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token + "\n", encoding="utf-8")
        _restrict(path)
    except OSError:
        pass
    return token


def _restrict(path: Path) -> None:
    """Windows 上把令牌文件收成仅当前用户可读写（尽力而为）。"""
    if sys.platform != "win32":
        return
    user = (Path.home().name or "").strip()
    if not user:
        return
    try:
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
            capture_output=True,
            timeout=10,
            creationflags=0x08000000,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def parse_stats(text: str) -> Dict[str, int]:
    """从命令行输出里抠统计数字；抠不到就返回 0。"""
    items = errors = pages = 0
    for line in str(text or "").splitlines():
        match = _STAT_ITEM_RE.search(line)
        if match:
            items = int(match.group(1))
            continue
        match = _STAT_ERROR_RE.search(line)
        if match:
            errors = int(match.group(1))
            continue
        match = _STAT_PAGE_RE.search(line)
        if match:
            pages = int(match.group(1))
    return {"items": items, "errors": errors, "pages": pages}


class ApiError(Exception):
    """返回给调用方的可读错误（带 HTTP 状态码）。"""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


class ApiServer:
    """一个本地 API 实例：可后台线程运行，也可直接 serve_forever。"""

    def __init__(
        self,
        base_dir: str | Path,
        config_path: str | Path,
        *,
        host: str = API_HOST,
        port: int = API_PORT,
        token: str = "",
        logger: Optional[logging.Logger] = None,
        executor: Optional[Callable[["ApiServer", Dict[str, Any]], None]] = None,
    ) -> None:
        self.base_dir = Path(base_dir)
        self.config_path = Path(config_path)
        self.host = str(host or API_HOST)
        self._requested_port = int(port or API_PORT)
        self.token = str(token or "").strip() or load_or_create_token(self.base_dir)
        self.logger = logger or logging.getLogger("crawler.api")
        self.executor = executor
        self.started_at = time.time()
        self._jobs: List[Dict[str, Any]] = self._load_jobs()
        self._jobs_lock = threading.Lock()
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    # ----- 生命周期 -----

    @property
    def port(self) -> int:
        if self._server is None:
            return 0
        return int(self._server.server_address[1])

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> "ApiServer":
        """后台线程启动；调用方负责 stop。"""
        self._server = ThreadingHTTPServer((self.host, self._requested_port), _handler(self))
        self._server.daemon_threads = True
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="crawler-api", daemon=True
        )
        self._thread.start()
        return self

    def serve_forever(self) -> None:
        """前台运行（CLI ``crawler api``）。"""
        self._server = ThreadingHTTPServer((self.host, self._requested_port), _handler(self))
        self._server.daemon_threads = True
        try:
            self._server.serve_forever()
        finally:
            self._server.server_close()

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
            except Exception:  # noqa: BLE001 - 关闭失败不影响退出
                pass
            try:
                self._server.server_close()
            except Exception:  # noqa: BLE001
                pass
            self._server = None

    # ----- 任务 -----

    def sites(self) -> List[Dict[str, Any]]:
        config = load_config(self.config_path)
        return [
            {
                "key": site.key,
                "name": site.name,
                "start_urls": list(site.start_urls),
                "max_pages": site.max_pages,
                "needs_keyword": site.needs_keyword,
            }
            for site in config.sites.values()
        ]

    def tasks(self, check_system: bool = False) -> List[Dict[str, Any]]:
        from .task_health import load_scheduled_tasks, task_health

        registered = None
        if check_system:
            from .scheduler import list_task_names

            registered = list_task_names()
        return task_health(
            self.base_dir,
            tasks=load_scheduled_tasks(self.base_dir),
            registered=registered,
        )

    def submit_run(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise ApiError("请求体应为 JSON 对象")
        site_key = str(payload.get("site", "") or "").strip()
        if not site_key:
            raise ApiError("缺少 site")
        config = load_config(self.config_path)
        try:
            site = config.get(site_key)
        except ConfigError as exc:
            raise ApiError(str(exc), 400) from exc
        keyword = str(payload.get("keyword", "") or "").strip()
        if site.needs_keyword and not keyword:
            raise ApiError(f"站点 {site_key} 需要 keyword")
        max_pages = _as_int(payload.get("max_pages"), "max_pages")
        limit = _as_int(payload.get("limit"), "limit")
        fmt = str(payload.get("format", "both") or "both").strip()
        if fmt not in ("both", "csv", "jsonl", "sqlite", "mysql", "xlsx", "all"):
            raise ApiError(f"不支持的 format：{fmt}")

        job_id = secrets.token_hex(6)
        command = self._command(site_key, keyword, max_pages, limit, fmt)
        job: Dict[str, Any] = {
            "id": job_id,
            "site": site_key,
            "keyword": keyword,
            "status": "running",
            "started_at": _now(),
            "finished_at": "",
            "exit_code": None,
            "items": 0,
            "errors": 0,
            "pages": 0,
            "command": " ".join(command),
            "log_tail": [],
            "error": "",
        }
        self._remember(job)
        threading.Thread(
            target=self._run_job, args=(job, command), name=f"job-{job_id}", daemon=True
        ).start()
        return job

    def _command(
        self,
        site: str,
        keyword: str,
        max_pages: Optional[int],
        limit: Optional[int],
        fmt: str,
    ) -> List[str]:
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--cli"]
        else:
            command = [sys.executable, "-m", "crawler"]
        command += ["-c", str(self.config_path), "run", site, "-f", fmt]
        if keyword:
            command += ["--keyword", keyword]
        if max_pages:
            command += ["--max-pages", str(max_pages)]
        if limit:
            command += ["--limit", str(limit)]
        command += ["--run-source", "api"]
        return command

    def _run_job(self, job: Dict[str, Any], command: List[str]) -> None:
        if self.executor is not None:
            try:
                self.executor(self, job)
            finally:
                self._persist()
            return

        text = ""
        code = 1
        error = ""
        try:
            proc = subprocess.run(
                command,
                cwd=str(self.base_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=JOB_TIMEOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
            text = (proc.stdout or "") + (proc.stderr or "")
            code = proc.returncode
        except subprocess.TimeoutExpired:
            error = f"任务超过 {JOB_TIMEOUT:.0f} 秒未结束，已终止"
        except OSError as exc:
            error = f"启动抓取进程失败：{exc}"

        stats = parse_stats(text)
        lines = [line for line in text.splitlines() if line.strip()][-MAX_LOG_LINES:]
        with self._jobs_lock:
            job.update(
                status="done" if error == "" and code == 0 else "failed",
                finished_at=_now(),
                exit_code=None if error else code,
                items=stats["items"],
                errors=stats["errors"],
                pages=stats["pages"],
                log_tail=lines,
                error=error,
            )
        self.logger.info(
            "API 任务 %s 完成：site=%s exit=%s items=%s",
            job.get("id"),
            job.get("site"),
            code,
            stats["items"],
        )
        self._persist()

    # ----- 任务持久化 -----

    def _load_jobs(self) -> List[Dict[str, Any]]:
        try:
            raw = json.loads(jobs_path(self.base_dir).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(raw, list):
            return []
        return [item for item in raw if isinstance(item, dict)][-MAX_JOBS:]

    def _remember(self, job: Dict[str, Any]) -> None:
        with self._jobs_lock:
            self._jobs.append(job)
            self._jobs = self._jobs[-MAX_JOBS:]
        self._persist()

    def _persist(self) -> None:
        try:
            path = jobs_path(self.base_dir)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            with self._jobs_lock:
                payload = json.dumps(self._jobs[-MAX_JOBS:], ensure_ascii=False, indent=1)
            tmp.write_text(payload + "\n", encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass

    def jobs(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._jobs_lock:
            jobs = list(self._jobs)
        jobs.reverse()
        return jobs[: max(1, min(limit, MAX_JOBS))]

    def job(self, job_id: str) -> Dict[str, Any]:
        with self._jobs_lock:
            for job in reversed(self._jobs):
                if str(job.get("id")) == str(job_id):
                    return dict(job)
        raise ApiError(f"找不到任务 {job_id}", status=404)

    def history(self, limit: int = 20) -> List[Dict[str, Any]]:
        return read_history(self.base_dir, limit=max(1, min(limit, 200)))

    def health(self) -> Dict[str, Any]:
        running = sum(1 for job in self.jobs(MAX_JOBS) if job.get("status") == "running")
        return {
            "ok": True,
            "version": __version__,
            "uptime_seconds": round(time.time() - self.started_at, 1),
            "running_jobs": running,
            "jobs": len(self.jobs(MAX_JOBS)),
        }


def _as_int(value: Any, name: str) -> Optional[int]:
    if value in (None, "", 0):
        return None
    if isinstance(value, bool):
        raise ApiError(f"{name} 需要正整数")
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ApiError(f"{name} 需要正整数") from None
    if number < 1:
        raise ApiError(f"{name} 需要正整数")
    return number


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


DASHBOARD_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>WebCrawler 监控</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; background: #0b0d09; color: #e9eadf;
         font: 14px/1.6 "Microsoft YaHei UI", "Segoe UI", sans-serif; }
  .wrap { max-width: 1080px; margin: 0 auto; padding: 28px 20px 48px; }
  h1 { font-size: 22px; margin: 0 0 4px; letter-spacing: .04em; }
  .sub { color: #8b8f7f; font-size: 12px; margin-bottom: 22px; }
  .cards { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px;
           margin-bottom: 22px; }
  .card { background: #171913; border: 1px solid #33362c; border-radius: 10px;
          padding: 14px 16px; }
  .card .k { color: #8b8f7f; font-size: 12px; }
  .card .v { font-size: 26px; font-weight: 700; margin-top: 2px; }
  h2 { font-size: 14px; letter-spacing: .08em; color: #8b8f7f;
       margin: 26px 0 10px; font-weight: 600; }
  table { width: 100%; border-collapse: collapse; background: #12140f;
          border: 1px solid #33362c; border-radius: 10px; overflow: hidden; }
  th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid #22241e;
           font-size: 13px; }
  th { color: #8b8f7f; font-weight: 500; background: #171913; }
  tr:last-child td { border-bottom: 0; }
  .ok { color: #9fe870; } .warn { color: #e8c46a; } .bad { color: #f08080; }
  .muted { color: #8b8f7f; }
  .empty { padding: 18px; color: #8b8f7f; }
</style></head><body><div class="wrap">
<h1>WebCrawler 监控</h1>
<div class="sub" id="meta">加载中…</div>
<div class="cards">
  <div class="card"><div class="k">版本</div><div class="v" id="version">—</div></div>
  <div class="card"><div class="k">运行中任务</div><div class="v" id="running">—</div></div>
  <div class="card"><div class="k">定时任务</div><div class="v" id="task-count">—</div></div>
  <div class="card"><div class="k">需要留意</div><div class="v bad" id="abnormal">—</div></div>
</div>
<h2>定时任务健康</h2>
<table><thead><tr><th>任务</th><th>类型</th><th>计划</th>
<th>上次运行</th><th>条数</th><th>状态</th></tr></thead>
<tbody id="tasks"><tr><td colspan="6" class="empty">加载中…</td></tr></tbody></table>
<h2>最近运行</h2>
<table><thead><tr><th>时间</th><th>来源</th><th>站点</th>
<th>条数</th><th>失败</th><th>耗时</th></tr></thead>
<tbody id="runs"><tr><td colspan="6" class="empty">加载中…</td></tr></tbody></table>
</div>
<script>
const TOKEN = "__TOKEN__";
const SOURCE = {cli: "命令行", gui: "界面", scheduled: "计划任务", api: "API"};
const COLOR = {ok: "ok", warn: "warn", stale: "warn", fail: "bad",
               missing: "bad", never: "muted"};
function esc(v) { return String(v == null ? "" : v).replace(/[&<>"]/g,
  c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c])); }
async function get(path) {
  const resp = await fetch(path, {headers: {Authorization: "Bearer " + TOKEN}});
  if (!resp.ok) throw new Error("HTTP " + resp.status);
  return resp.json();
}
async function refresh() {
  try {
    const [health, tasks, runs] = await Promise.all([
      get("/health"), get("/tasks"), get("/history?limit=30")]);
    document.getElementById("version").textContent = health.version || "—";
    document.getElementById("running").textContent = health.running_jobs ?? "—";
    const rows = tasks.tasks || [];
    document.getElementById("task-count").textContent = rows.length;
    const bad = rows.filter(t => ["fail","warn","stale","missing"].includes(t.status));
    document.getElementById("abnormal").textContent = bad.length;
    document.getElementById("meta").textContent =
      "已连接 " + location.origin + " · " + new Date().toLocaleString() +
      " · 每 30 秒自动刷新";
    const taskBody = document.getElementById("tasks");
    taskBody.innerHTML = rows.length ? rows.map(t => {
      const last = t.last || {};
      return "<tr><td>" + esc(t.name) + "</td><td>" + esc(t.kind_label) +
        "</td><td>" + esc(t.schedule) + "</td><td>" + esc(last.at || "—") +
        "</td><td>" + esc(last.items ?? "—") + "</td><td class=\\"" +
        (COLOR[t.status] || "muted") + "\\">" + esc(t.status_label) + "</td></tr>";
    }).join("") : '<tr><td colspan="6" class="empty">还没有定时任务</td></tr>';
    const runBody = document.getElementById("runs");
    const list = runs.runs || [];
    runBody.innerHTML = list.length ? list.map(r =>
      "<tr><td>" + esc(r.at) + "</td><td>" + esc(SOURCE[r.source] || r.source) +
      "</td><td>" + esc(r.site) + "</td><td>" + esc(r.items) +
      "</td><td>" + ((r.errors > 0 || !r.ok) ? '<span class="bad">' + esc(r.errors) + "</span>" : "0") +
      "</td><td>" + esc(r.elapsed) + "s</td></tr>"
    ).join("") : '<tr><td colspan="6" class="empty">还没有运行记录</td></tr>';
  } catch (err) {
    document.getElementById("meta").textContent = "刷新失败：" + err.message;
  }
}
refresh();
setInterval(refresh, 30000);
</script></body></html>
"""


def dashboard_html(token: str) -> str:
    """只读监控页：浏览器里打开 /dashboard?token=...，数据仍走接口取。"""
    return DASHBOARD_HTML.replace("__TOKEN__", str(token))


def _handler(app: ApiServer) -> type:
    """每个请求检查令牌，然后把路径分发给 ApiServer 的方法。"""

    class Handler(BaseHTTPRequestHandler):
        server_version = f"WebCrawlerAPI/{__version__}"
        protocol_version = "HTTP/1.1"

        def log_message(self, *args) -> None:  # 默认会把访问日志写 stderr，静音
            pass

        def _authorized(self) -> bool:
            header = str(self.headers.get("Authorization", "") or "")
            if not header.lower().startswith("bearer "):
                return False
            return secrets.compare_digest(header[7:].strip(), app.token)

        def _reply(self, payload: Dict[str, Any], status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _error(self, message: str, status: int) -> None:
            self._reply({"ok": False, "error": message}, status=status)

        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = urllib.parse.parse_qs(parsed.query)
            # 监控页给浏览器直接打开：导航请求带不了 Authorization 头，
            # 所以只对这一条路径接受 ?token=，且照常比对令牌。
            if path in ("/", "/dashboard"):
                token = (query.get("token") or [""])[0]
                if not token or not secrets.compare_digest(token, app.token):
                    self._error("打开 /dashboard?token=<令牌> 查看监控页", 401)
                    return
                body = dashboard_html(app.token).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if not self._authorized():
                self._error("缺少或错误的 Bearer 令牌", 401)
                return
            try:
                if path == "/health":
                    self._reply(app.health())
                elif path == "/sites":
                    self._reply({"ok": True, "sites": app.sites()})
                elif path == "/tasks":
                    check = (query.get("check") or [""])[0] in ("1", "true", "yes")
                    self._reply({"ok": True, "tasks": app.tasks(check_system=check)})
                elif path == "/history":
                    limit = int((query.get("limit") or ["20"])[0] or 20)
                    self._reply({"ok": True, "runs": app.history(limit)})
                elif path == "/jobs":
                    limit = int((query.get("limit") or ["20"])[0] or 20)
                    self._reply({"ok": True, "jobs": app.jobs(limit)})
                elif path.startswith("/jobs/"):
                    self._reply({"ok": True, "job": app.job(path[len("/jobs/"):])})
                else:
                    self._error("未知路径", 404)
            except ApiError as exc:
                self._error(str(exc), exc.status)
            except ConfigError as exc:
                self._error(f"配置错误：{exc}", 500)
            except Exception as exc:  # noqa: BLE001 - API 不能因单个请求崩掉
                app.logger.warning("API 请求失败：%s", exc)
                self._error("服务器内部错误", 500)

        def do_POST(self) -> None:  # noqa: N802
            if not self._authorized():
                self._error("缺少或错误的 Bearer 令牌", 401)
                return
            path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self._error("请求体过大", 413)
                return
            raw = self.rfile.read(length) if length else b""
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except ValueError:
                self._error("请求体不是合法 JSON", 400)
                return
            try:
                if path == "/run":
                    job = app.submit_run(payload)
                    self._reply({"ok": True, "job": job}, status=202)
                else:
                    self._error("未知路径", 404)
            except ApiError as exc:
                self._error(str(exc), exc.status)
            except ConfigError as exc:
                self._error(f"配置错误：{exc}", 500)
            except Exception as exc:  # noqa: BLE001
                app.logger.warning("API 请求失败：%s", exc)
                self._error("服务器内部错误", 500)

    return Handler


def create_server(
    base_dir: str | Path,
    config_path: str | Path,
    *,
    host: str = API_HOST,
    port: int = API_PORT,
    token: str = "",
    logger: Optional[logging.Logger] = None,
) -> ApiServer:
    """构造并后台启动一个 API 服务；调用方负责 stop。"""
    server = ApiServer(
        base_dir, config_path, host=host, port=port, token=token, logger=logger
    )
    server.start()
    return server


# ---------------------------------------------------------------------------
# 图形界面内嵌用：全局只允许一个实例
# ---------------------------------------------------------------------------

_ACTIVE: Optional[ApiServer] = None
_ACTIVE_LOCK = threading.Lock()


def embedded_api() -> Optional[ApiServer]:
    """当前内嵌运行的 API 实例；没有则为 None。"""
    return _ACTIVE


def start_embedded_api(
    base_dir: str | Path,
    config_path: str | Path,
    *,
    port: int = API_PORT,
) -> Optional[ApiServer]:
    """启动内嵌 API；端口被占等错误只记日志并返回 None。"""
    global _ACTIVE
    with _ACTIVE_LOCK:
        if _ACTIVE is not None:
            return _ACTIVE
        try:
            _ACTIVE = create_server(base_dir, config_path, port=int(port or API_PORT))
        except OSError as exc:
            logging.getLogger("crawler").warning("本地 API 启动失败：%s", exc)
            _ACTIVE = None
        return _ACTIVE


def stop_embedded_api() -> None:
    """停止内嵌 API（关程序或用户在设置里关闭时调用）。"""
    global _ACTIVE
    with _ACTIVE_LOCK:
        if _ACTIVE is not None:
            try:
                _ACTIVE.stop()
            finally:
                _ACTIVE = None
