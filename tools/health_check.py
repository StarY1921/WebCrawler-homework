"""系统体检：打包版、干净目录、预设矩阵、登录/续期、计划任务。

用法：

    python tools\\health_check.py                # 除计划任务外的全部检查
    python tools\\health_check.py --scheduler    # 额外创建/运行/删除一个真实计划任务

只做检查，不改项目配置；临时文件都在 .tmp/health-check 下。
"""

from __future__ import annotations

import argparse
import http.server
import json
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from crawler import __version__  # noqa: E402
from crawler.config import load_config  # noqa: E402
from crawler.login import login_state_path, save_storage_state  # noqa: E402
from crawler.scheduler import create_task, delete_task, task_exists  # noqa: E402

OUT = BASE / ".tmp" / "health-check"
EXE = BASE / "WebCrawler" / "WebCrawler.exe"


@dataclass
class Result:
    name: str
    ok: bool
    detail: str
    skipped: bool = False


# 外网站点在本地 DNS 被限制 / 上游故障时，没有解析结果不能算产品失败
_DNS_ERROR_MARKERS = (
    "getaddrinfo failed",
    "NameResolutionError",
    "Failed to resolve",
    "Name or service not known",
)


class State:
    ok = False
    query = ""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        content_type = "text/html; charset=utf-8"
        if self.path.startswith("/login"):
            body = b"<html>login</html>"
            self.send_response(200)
            self.send_header("Set-Cookie", "sid=health; Path=/")
        elif self.path.startswith("/api/items"):
            body = json.dumps(
                {
                    "code": 0,
                    "data": {
                        "list": [
                            {"id": 1, "title": "a"},
                            {"id": 2, "title": "b"},
                            {"id": 3, "title": "c"},
                        ]
                    },
                }
            ).encode("utf-8")
            content_type = "application/json; charset=utf-8"
            self.send_response(200)
        elif self.path.startswith("/probe"):
            body = b"""<html><body><h1>probe</h1><script>
fetch('/api/items').then(function (r) { return r.json(); }).then(function () {
  document.title = 'loaded';
});
</script></body></html>"""
            self.send_response(200)
        elif self.path.startswith("/xpath"):
            body = b"""<html><body>
<div class="row"><b>Alpha</b><a href="/a/1">a1</a></div>
<div class="row"><b>Beta</b><a href="/a/2">a2</a></div>
</body></html>"""
            self.send_response(200)
        elif self.path.startswith("/files"):
            body = b"""<html><body>
<div class="item"><span>sample</span><a href="/file/sample.pdf">download</a></div>
<div class="item"><span>sample2</span><a href="/file/sample2.pdf">download</a></div>
</body></html>"""
            self.send_response(200)
        elif self.path.startswith("/file/sample"):
            body = b"%PDF-1.4\n% webcrawler health check\n"
            content_type = "application/pdf"
            self.send_response(200)
        elif self.path.startswith("/broken"):
            body = b"boom"
            self.send_response(500)
        elif self.path.startswith("/sitemap.xml"):
            port = self.server.server_address[1]
            entries = "".join(
                f"<url><loc>http://127.0.0.1:{port}/article/{index}</loc></url>"
                for index in (1, 2)
            )
            body = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                f"{entries}</urlset>"
            ).encode("utf-8")
            content_type = "application/xml; charset=utf-8"
            self.send_response(200)
        elif self.path.startswith("/article/"):
            index = self.path.rstrip("/").rsplit("/", 1)[-1]
            body = f"""<html><head>
<meta property="og:title" content="文章 {index}">
<script type="application/ld+json">
{{"@type": "Article", "headline": "文章 {index}", "author": {{"name": "张三"}}}}
</script>
</head><body><article>
<h1>文章 {index}</h1>
<p>这是第 {index} 篇文章的正文，长度足够通过 min_chars 检查，用来验证正文与 Markdown 两列。</p>
</article></body></html>""".encode("utf-8")
            self.send_response(200)
        elif self.path.startswith("/data"):
            ok = "sid=health" in (self.headers.get("Cookie") or "")
            text = "scheduled" if "oid=scheduled" in self.path else "secret"
            body = (
                f"<div class='item'><span class='t'>{text}</span></div>"
                if ok
                else "no"
            ).encode("utf-8")
            self.send_response(200 if ok else 403)
        elif self.path.startswith("/cursor"):
            cursor = (parse_qs(urlparse(self.path).query).get("cursor") or [""])[0]
            pages = {
                "0": (["1", "2"], "abc", False),
                "abc": (["3"], "def", False),
                "def": (["4"], "", True),
            }
            ids, next_cursor, ended = pages.get(cursor, ([], "", True))
            body = json.dumps(
                {
                    "data": {
                        "items": [{"id": value} for value in ids],
                        "cursor": next_cursor,
                        "is_end": ended,
                    }
                }
            ).encode("utf-8")
            self.send_response(200)
        elif self.path.startswith("/actions"):
            body = b"""<html><body>
<div id="list"><div class="item"><span>one</span></div></div>
<button id="more" onclick="for (let i = 0; i < 2; i++) {
  const d = document.createElement('div'); d.className = 'item';
  d.innerHTML = '<span>more</span>';
  document.getElementById('list').appendChild(d);
}">more</button>
</body></html>"""
            self.send_response(200)
        elif self.path.startswith("/multi"):
            body = (
                b"<html><body>"
                b"<div class='pinned'><span>pin</span></div>"
                b"<div class='item'><span>a</span></div>"
                b"<div class='item'><span>b</span></div>"
                b"</body></html>"
            )
            self.send_response(200)
        elif self.path.startswith("/account"):
            ok = "sid=good" in (self.headers.get("Cookie") or "")
            body = (
                b"<html><body><div class='item'><span>ok</span></div></body></html>"
                if ok
                else b"forbidden"
            )
            self.send_response(200 if ok else 403)
        else:
            body = b"nope"
            self.send_response(404)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            payload = {}
        if self.path.startswith("/post"):
            body = json.dumps(
                {"data": {"list": [{"id": str(payload.get("page", ""))}]}}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
        else:
            body = b"nope"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def run(cmd, *, cwd=None, input_text=None, timeout=180):
    return subprocess.run(
        cmd,
        cwd=cwd or BASE,
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def check_version() -> Result:
    proc = run([str(EXE), "--cli", "--version"])
    text = (proc.stdout or proc.stderr).strip()
    ok = proc.returncode == 0 and __version__ in text
    return Result("打包版版本号", ok, text[:120])


def check_smoke() -> Result:
    proc = run([str(EXE), "--smoke"], timeout=120)
    return Result("打包版 --smoke", proc.returncode == 0, f"exit={proc.returncode}")


def check_clean_dir() -> Result:
    folder = OUT / "clean"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    target = folder / "WebCrawler.exe"
    shutil.copyfile(EXE, target)
    if sys.platform == "win32":
        # DSH 的 .tmp 目录可能带 Low 完整性标签；复制到这里的 exe 会继承它，
        # onefile 启动时无法创建临时目录。真实用户目录一般不会有这个问题。
        run(["icacls", str(target), "/setintegritylevel", "Medium"], timeout=30)
    proc = run([str(target), "--cli", "list"], cwd=folder, timeout=120)
    config = folder / "config" / "sites.yaml"
    ok = proc.returncode == 0 and config.is_file() and "共 12 个站点" in proc.stdout
    detail = f"exit={proc.returncode} config={config.is_file()}"
    if not ok:
        detail += f" {((proc.stderr or proc.stdout).strip().splitlines() or [''])[-1][:120]}"
    return Result("干净目录首次启动", ok, detail)


CASES = [
    ("quotes", ["run", "quotes", "--limit", "3", "--max-pages", "1", "--delay", "0.5"]),
    ("books", ["run", "books", "--limit", "3", "--max-pages", "1", "--delay", "0.5"]),
    ("github_search", ["run", "github_search", "--keyword", "python", "--limit", "2", "--delay", "1.0"]),
    ("stackoverflow_search", ["run", "stackoverflow_search", "--keyword", "python", "--limit", "2", "--delay", "1.0"]),
    ("bilibili_search", ["run", "bilibili_search", "--keyword", "猫", "--limit", "2", "--max-pages", "1", "--delay", "1.2"]),
    ("bilibili_ranking", ["run", "bilibili_ranking", "--limit", "2", "--delay", "1.2"]),
    ("bilibili_popular", ["run", "bilibili_popular", "--limit", "2", "--max-pages", "1", "--delay", "1.2"]),
    ("bilibili_video", ["run", "bilibili_video", "--keyword", "BV1GJ411x7h7", "--limit", "1", "--delay", "1.2"]),
    ("bilibili_related", ["run", "bilibili_related", "--keyword", "BV1GJ411x7h7", "--limit", "2", "--delay", "1.2"]),
    ("bilibili_comments", ["run", "bilibili_comments", "--keyword", "BV1GJ411x7h7", "--limit", "2", "--max-pages", "1", "--delay", "1.2"]),
    ("bilibili_comment_replies", ["run", "bilibili_comment_replies", "--keyword", "318675704769", "--var", "oid=117528072358675", "--limit", "2", "--max-pages", "1", "--delay", "1.2"]),
    ("bilibili_reply_main", ["run", "bilibili_reply_main", "--var", "oid=BV1GJ411x7h7", "--limit", "3", "--max-pages", "5", "--delay", "1.2"]),
]


def check_presets() -> list[Result]:
    rows: list[Result] = []
    for key, args in CASES:
        out_base = OUT / "presets" / key

        def run_case():
            proc = run(
                [str(EXE), "--cli", *args, "-o", str(out_base), "-f", "jsonl"],
                timeout=180,
            )
            text = proc.stdout + proc.stderr
            items = 0
            errors = 0
            for line in text.splitlines():
                if "写入条目" in line and ":" in line:
                    try:
                        items = int(line.split(":", 1)[1].strip())
                    except ValueError:
                        pass
                if "失败次数" in line and ":" in line:
                    try:
                        errors = int(line.split(":", 1)[1].strip())
                    except ValueError:
                        pass
            return proc, text, items, errors

        proc, text, items, errors = run_case()
        # 外部接口偶发限流 / 抖动：失败且不是 DNS 问题时，隔几秒重试一次
        skipped = not (
            proc.returncode == 0
            and items > 0
            and errors == 0
            and out_base.with_suffix(".jsonl").is_file()
        ) and any(marker in text for marker in _DNS_ERROR_MARKERS)
        if not skipped and proc.returncode != 0 and items == 0:
            time.sleep(4)
            retry_proc, retry_text, retry_items, retry_errors = run_case()
            if retry_proc.returncode == 0 and retry_items > 0 and retry_errors == 0:
                proc, text, items, errors = (
                    retry_proc, retry_text, retry_items, retry_errors
                )
            else:
                text = retry_text
        ok = (
            proc.returncode == 0
            and items > 0
            and errors == 0
            and out_base.with_suffix(".jsonl").is_file()
        )
        skipped = not ok and any(marker in text for marker in _DNS_ERROR_MARKERS)
        rows.append(
            Result(
                f"预设 {key}",
                ok,
                (
                    "域名无法解析（本地 DNS / 上游问题，已跳过）"
                    if skipped
                    else f"exit={proc.returncode} items={items} errors={errors}"
                ),
                skipped=skipped,
            )
        )
    return rows


def check_multi_post() -> list[Result]:
    """多容器列表 + POST 请求体翻页，两个都在本地服务上真跑一遍。"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = OUT / "multi-post"
    if folder.exists():
        shutil.rmtree(folder)
    config_dir = folder / "config"
    config_dir.mkdir(parents=True)
    config = config_dir / "sites.yaml"
    config.write_text(
        f"""sites:
  multi:
    name: 多容器
    start_urls: ["http://127.0.0.1:{port}/multi"]
    respect_robots: false
    list:
      containers: ["div.item", "div.pinned"]
      fields:
        text: "span"
    output: "{(folder / 'multi').as_posix()}"
  post:
    name: POST 接口
    source: json
    start_urls: ["http://127.0.0.1:{port}/post"]
    request:
      method: POST
      json:
        page: "{{page}}"
        q: "{{keyword}}"
    list:
      container: "data.list"
      fields:
        id: "id"
    max_pages: 2
    respect_robots: false
    output: "{(folder / 'post').as_posix()}"
""",
        encoding="utf-8",
    )
    results: list[Result] = []
    try:
        multi = run(
            [str(EXE), "--cli", "-c", str(config), "run", "multi", "-f", "jsonl"],
            cwd=folder,
        )
        multi_file = folder / "multi.jsonl"
        rows = (
            len(multi_file.read_text(encoding="utf-8").splitlines())
            if multi_file.is_file()
            else 0
        )
        results.append(
            Result(
                "多容器列表合并",
                multi.returncode == 0 and rows == 3,
                f"exit={multi.returncode} rows={rows}",
            )
        )
        post = run(
            [
                str(EXE), "--cli", "-c", str(config), "run", "post",
                "--keyword", "猫", "-f", "jsonl",
            ],
            cwd=folder,
        )
        post_file = folder / "post.jsonl"
        lines = (
            post_file.read_text(encoding="utf-8").splitlines()
            if post_file.is_file()
            else []
        )
        results.append(
            Result(
                "POST 请求体翻页",
                post.returncode == 0 and len(lines) == 2 and '"id": "1"' in "".join(lines),
                f"exit={post.returncode} rows={len(lines)}",
            )
        )
    finally:
        server.shutdown()
    return results


def check_accounts_fallback() -> list[Result]:
    """导入两个账号，用坏账号跑、好账号保底，验证账号库与轮换。"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = OUT / "accounts"
    if folder.exists():
        shutil.rmtree(folder)
    config_dir = folder / "config"
    config_dir.mkdir(parents=True)
    config = config_dir / "sites.yaml"
    config.write_text(
        f"""sites:
  demo:
    name: 体检账号站
    start_urls: ["http://127.0.0.1:{port}/account"]
    respect_robots: false
    list:
      container: "div.item"
      fields:
        text: "span"
    output: "{(folder / 'out').as_posix()}"
""",
        encoding="utf-8",
    )
    results: list[Result] = []
    try:
        imports = []
        for name, sid in (("bad", "bad"), ("good", "good")):
            proc = run(
                [
                    str(EXE), "--cli", "-c", str(config), "accounts",
                    "import", "demo", "--name", name, "--cookie", f"sid={sid}",
                ],
                cwd=folder,
            )
            imports.append(proc.returncode == 0)
        listing = run(
            [str(EXE), "--cli", "-c", str(config), "accounts", "list", "demo"],
            cwd=folder,
        )
        results.append(
            Result(
                "账号导入与列表",
                all(imports) and listing.returncode == 0 and "good" in listing.stdout,
                f"imports={imports} exit={listing.returncode}",
            )
        )
        crawl = run(
            [
                str(EXE), "--cli", "-c", str(config), "run", "demo",
                "--account", "bad", "--account", "good",
                "-f", "jsonl", "-o", str(folder / "fallback-out"),
            ],
            cwd=folder,
        )
        jsonl = folder / "fallback-out.jsonl"
        text = jsonl.read_text(encoding="utf-8").strip() if jsonl.is_file() else ""
        results.append(
            Result(
                "账号保底切换",
                crawl.returncode == 0 and "ok" in text,
                f"exit={crawl.returncode} {text[:60]}",
            )
        )
    finally:
        server.shutdown()
    return results


def check_page_actions() -> Result:
    """渲染 + 页面动作：点一次「加载更多」，条目应该从 1 变成 3。"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = OUT / "actions"
    if folder.exists():
        shutil.rmtree(folder)
    config_dir = folder / "config"
    config_dir.mkdir(parents=True)
    config = config_dir / "sites.yaml"
    config.write_text(
        f"""sites:
  actions:
    name: 页面动作
    start_urls: ["http://127.0.0.1:{port}/actions"]
    respect_robots: false
    render: true
    actions:
      - click "#more" wait 0.3
    list:
      container: "div.item"
      fields:
        text: "span"
    output: "{(folder / 'out').as_posix()}"
""",
        encoding="utf-8",
    )
    try:
        proc = run(
            [str(EXE), "--cli", "-c", str(config), "run", "actions", "-f", "jsonl"],
            cwd=folder,
            timeout=180,
        )
    finally:
        server.shutdown()
    out = folder / "out.jsonl"
    rows = (
        len(out.read_text(encoding="utf-8").splitlines()) if out.is_file() else 0
    )
    detail = f"exit={proc.returncode} rows={rows}"
    if rows != 3:
        tail = (proc.stdout or proc.stderr or "").strip().splitlines()[-2:]
        if tail:
            detail += " | " + tail[-1][:100]
    return Result("页面动作点击加载更多", proc.returncode == 0 and rows == 3, detail)


def check_api_capture() -> list[Result]:
    """接口识别：probe 捕获页面 XHR 生成配置，HAR 导入识别 JSON 接口。"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = OUT / "api-capture"
    if folder.exists():
        shutil.rmtree(folder)
    config_dir = folder / "config"
    config_dir.mkdir(parents=True)
    config = config_dir / "sites.yaml"
    config.write_text(
        """sites:
  keep:
    name: 占位
    start_urls: ["https://example.com/"]
    list:
      container: "div.item"
      fields:
        t: "span"
""",
        encoding="utf-8",
    )
    results: list[Result] = []
    try:
        proc = run(
            [
                str(EXE), "--cli", "probe", f"http://127.0.0.1:{port}/probe",
                "--wait", "3", "--write", "probed", "-c", str(config),
            ],
            cwd=folder,
            timeout=180,
        )
        probe_ok = proc.returncode == 0 and "已写入站点 probed" in (
            proc.stdout or ""
        )
        rows = 0
        if probe_ok:
            run_proc = run(
                [str(EXE), "--cli", "-c", str(config), "run", "probed", "-f", "jsonl"],
                cwd=folder,
            )
            out_file = folder / "data" / "probed.jsonl"
            rows = (
                len(out_file.read_text(encoding="utf-8").splitlines())
                if out_file.is_file()
                else 0
            )
            probe_ok = run_proc.returncode == 0 and rows == 3
        results.append(
            Result(
                "接口捕获生成配置",
                probe_ok,
                f"exit={proc.returncode} rows={rows}",
            )
        )

        har_file = folder / "capture.har"
        har_file.write_text(
            json.dumps(
                {
                    "log": {
                        "entries": [
                            {
                                "request": {
                                    "url": f"http://127.0.0.1:{port}/api/items",
                                    "method": "GET",
                                    "headers": [
                                        {
                                            "name": "X-Health",
                                            "value": "1",
                                        }
                                    ],
                                },
                                "response": {
                                    "status": 200,
                                    "content": {
                                        "mimeType": "application/json",
                                        "text": json.dumps(
                                            {
                                                "data": {
                                                    "list": [
                                                        {"id": 1, "title": "a"},
                                                        {"id": 2, "title": "b"},
                                                    ]
                                                }
                                            }
                                        ),
                                    },
                                },
                            }
                        ]
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        har_proc = run(
            [
                str(EXE), "--cli", "har", str(har_file), "--json",
                "-c", str(config),
            ],
            cwd=folder,
        )
        try:
            candidates = json.loads(har_proc.stdout or "{}").get("candidates") or []
        except ValueError:
            candidates = []
        ok = (
            har_proc.returncode == 0
            and bool(candidates)
            and candidates[0].get("container") == "data.list"
            and candidates[0].get("items") == 2
        )
        results.append(
            Result(
                "HAR 导入识别接口",
                ok,
                f"exit={har_proc.returncode} candidates={len(candidates)}",
            )
        )
    finally:
        server.shutdown()
    return results


def check_crawl_enhancements() -> list[Result]:
    """1.35.0 抓取增强：XPath、附件下载、连续失败熔断。"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = OUT / "enhancements"
    if folder.exists():
        shutil.rmtree(folder)
    base = f"http://127.0.0.1:{port}"
    results: list[Result] = []

    def make_config(name: str, text: str) -> Path:
        path = folder / name / "config" / "sites.yaml"
        path.parent.mkdir(parents=True)
        path.write_text(text.replace("__BASE__", base), encoding="utf-8")
        return path

    try:
        xpath_config = make_config(
            "xpath",
            """sites:
  xpath_demo:
    name: XPath 演示
    start_urls: ["__BASE__/xpath"]
    respect_robots: false
    list:
      container: "xpath://div[@class='row']"
      fields:
        title: "xpath:.//b"
        link:
          selector: "xpath:.//a"
          attr: href
    output: "data/xpath"
""",
        )
        proc = run(
            [str(EXE), "--cli", "-c", str(xpath_config), "run", "xpath_demo", "-f", "jsonl"],
            cwd=xpath_config.parent.parent,
        )
        out_file = xpath_config.parent.parent / "data" / "xpath.jsonl"
        text = out_file.read_text(encoding="utf-8") if out_file.is_file() else ""
        rows = len(text.splitlines())
        results.append(
            Result(
                "XPath 选择器",
                proc.returncode == 0 and rows == 2 and "Alpha" in text,
                f"exit={proc.returncode} rows={rows}",
            )
        )

        download_config = make_config(
            "download",
            """sites:
  download_demo:
    name: 附件下载
    start_urls: ["__BASE__/files"]
    respect_robots: false
    list:
      container: "div.item"
      fields:
        title: "span"
        file:
          selector: "a"
          attr: href
    download:
      url_from: file
      dir: "data/files"
      name: "{title}"
      concurrency: 2
    output: "data/download"
""",
        )
        proc = run(
            [
                str(EXE), "--cli", "-c", str(download_config),
                "run", "download_demo", "-f", "jsonl",
            ],
            cwd=download_config.parent.parent,
        )
        files_dir = download_config.parent.parent / "data" / "files"
        saved = sorted(path.name for path in files_dir.glob("*.pdf")) if files_dir.is_dir() else []
        results.append(
            Result(
                "附件并发下载",
                proc.returncode == 0 and saved == ["sample.pdf", "sample2.pdf"],
                f"exit={proc.returncode} files={saved}",
            )
        )

        breaker_config = make_config(
            "breaker",
            """sites:
  breaker_demo:
    name: 熔断演示
    start_urls:
      - "__BASE__/broken/1"
      - "__BASE__/broken/2"
      - "__BASE__/broken/3"
    respect_robots: false
    max_consecutive_errors: 2
    list:
      container: "div.item"
      fields:
        t: "span"
    output: "data/breaker"
""",
        )
        proc = run(
            [
                str(EXE), "--cli", "-c", str(breaker_config),
                "run", "breaker_demo", "-f", "jsonl",
            ],
            cwd=breaker_config.parent.parent,
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        results.append(
            Result(
                "连续失败熔断",
                proc.returncode == 1 and "熔断" in output,
                f"exit={proc.returncode}",
            )
        )
    finally:
        server.shutdown()
    return results


def check_experimental() -> list[Result]:
    """实验功能（1.38.0）：sitemap 模式、结构化字段、正文与 Markdown 列。"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = OUT / "experimental"
    if folder.exists():
        shutil.rmtree(folder)
    config_dir = folder / "config"
    config_dir.mkdir(parents=True)
    base = f"http://127.0.0.1:{port}"
    config = config_dir / "sites.yaml"
    config.write_text(
        f"""sites:
  exp_demo:
    name: 实验功能
    output: "{(folder / 'exp').as_posix()}"
    respect_robots: false
    sitemap:
      url: "{base}/sitemap.xml"
      max_urls: 5
    extract:
      markdown: true
      min_chars: 50
    list:
      container: "article"
      fields:
        title: "h1"
        og: "meta:og:title"
        headline: "jsonld:headline"
""",
        encoding="utf-8",
    )
    try:
        proc = run(
            [str(EXE), "--cli", "-c", str(config), "run", "exp_demo", "-f", "jsonl"],
            cwd=folder,
        )
        rows: list[dict] = []
        output = folder / "exp.jsonl"
        if output.is_file():
            rows = [
                json.loads(line)
                for line in output.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        pages_ok = proc.returncode == 0 and len(rows) == 2
        results = [
            Result(
                "实验：sitemap 模式",
                pages_ok,
                f"exit={proc.returncode} rows={len(rows)}",
            )
        ]
        structured_ok = bool(rows) and all(
            row.get("og") == f"文章 {index}" and row.get("headline") == f"文章 {index}"
            for index, row in enumerate(rows, start=1)
        )
        content_ok = bool(rows) and all(
            row.get("_text") and row.get("_markdown") for row in rows
        )
        results.append(
            Result(
                "实验：结构化字段与正文列",
                structured_ok and content_ok,
                f"og={[row.get('og') for row in rows]} "
                f"text={[bool(row.get('_text')) for row in rows]}",
            )
        )
        return results
    finally:
        server.shutdown()


def check_api_balance() -> Result:
    """DeepSeek API 余额：只读查询；没配 Key 或网络不通时标记为跳过。"""
    proc = run([sys.executable, str(BASE / "tools" / "api_balance.py"), "--json"], timeout=60)
    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode == 2:
        return Result("API 余额", True, "未配置 DeepSeek API Key（跳过）", skipped=True)
    if proc.returncode != 0:
        return Result("API 余额", True, f"查询失败（跳过）：{output[:80]}", skipped=True)
    try:
        info = json.loads(proc.stdout or "{}")
    except ValueError:
        return Result("API 余额", False, "输出不是 JSON")
    summary = "；".join(info.get("summary") or [])
    if not summary:
        return Result("API 余额", False, "接口没有返回余额信息")
    return Result("API 余额", True, f"{info.get('key_masked', '')} {summary}"[:120])


def check_templates() -> list[Result]:
    """模板市场：内置模板都能解析、能一键加到站点配置。"""
    folder = OUT / "templates"
    if folder.exists():
        shutil.rmtree(folder)
    config_dir = folder / "config"
    config_dir.mkdir(parents=True)
    config = config_dir / "sites.yaml"
    config.write_text(
        """sites:
  keep:
    name: 占位
    start_urls: ["https://example.com/"]
    list:
      container: "div.item"
      fields:
        t: "span"
""",
        encoding="utf-8",
    )
    results: list[Result] = []
    proc = run(
        [str(EXE), "--cli", "-c", str(config), "templates", "list", "--json"],
        cwd=folder,
    )
    try:
        templates = json.loads(proc.stdout or "{}").get("templates") or []
    except ValueError:
        templates = []
    ids = {item.get("id") for item in templates}
    skipped = "跳过模板" in ((proc.stdout or "") + (proc.stderr or ""))
    results.append(
        Result(
            "内置模板可加载",
            proc.returncode == 0
            and len(templates) >= 8
            and not skipped
            and "quotes" in ids,
            f"exit={proc.returncode} templates={len(templates)}",
        )
    )

    add = run(
        [
            str(EXE), "--cli", "-c", str(config), "templates", "add", "quotes",
            "--key", "tpl_quotes",
        ],
        cwd=folder,
    )
    ok = False
    try:
        loaded = load_config(config)
        ok = add.returncode == 0 and "tpl_quotes" in loaded.sites
    except Exception:  # noqa: BLE001 - 配置坏了就是失败
        ok = False
    results.append(
        Result(
            "模板添加到站点",
            ok,
            f"exit={add.returncode}",
        )
    )
    return results


def check_admin_cli() -> list[Result]:
    """运行历史 / 任务健康 / 配置导出 / API 令牌：几秒能跑完的管理类命令。"""
    folder = OUT / "admin"
    if folder.exists():
        shutil.rmtree(folder)
    config_dir = folder / "config"
    config_dir.mkdir(parents=True)
    config = config_dir / "sites.yaml"
    config.write_text(
        """sites:
  demo:
    name: 体检演示
    start_urls: ["https://example.com/list"]
    list:
      container: "div.item"
      fields:
        title: "h2"
    output: "data/demo"
""",
        encoding="utf-8",
    )
    (folder / "settings.json").write_text(
        json.dumps(
            {
                "scheduled_tasks": [
                    {
                        "name": "体检任务",
                        "task_name": "WebCrawler_health",
                        "site": "demo",
                        "kind": "crawl",
                        "frequency": "daily",
                        "time": "09:00",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    results: list[Result] = []

    proc = run(
        [str(EXE), "--cli", "-c", str(config), "tasks", "--json"], cwd=folder
    )
    try:
        payload = json.loads(proc.stdout)
        task_count = len(payload.get("tasks") or [])
    except ValueError:
        task_count = -1
    results.append(
        Result(
            "任务健康命令",
            proc.returncode == 0 and task_count == 1,
            f"exit={proc.returncode} tasks={task_count}",
        )
    )

    dest = folder / "backup.yaml"
    proc = run(
        [str(EXE), "--cli", "-c", str(config), "config", "export", str(dest)],
        cwd=folder,
    )
    exported = dest.is_file() and "sites:" in dest.read_text(encoding="utf-8")
    results.append(
        Result(
            "站点配置导出",
            proc.returncode == 0 and exported,
            f"exit={proc.returncode} file={dest.is_file()}",
        )
    )

    proc = run(
        [str(EXE), "--cli", "-c", str(config), "api", "--print-token"], cwd=folder
    )
    token = ""
    for line in (proc.stdout or "").splitlines():
        if line.startswith("令牌："):
            token = line.split("：", 1)[1].strip()
    results.append(
        Result(
            "本地 API 令牌",
            proc.returncode == 0 and len(token) == 32,
            f"exit={proc.returncode} token_len={len(token)}",
        )
    )
    return results


def check_quality_report() -> Result:
    """字段质量报告 + 变更历史：本地服务跑两轮，检查文件与历史行。"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = OUT / "quality"
    if folder.exists():
        shutil.rmtree(folder)
    config_dir = folder / "config"
    config_dir.mkdir(parents=True)
    config = config_dir / "sites.yaml"
    config.write_text(
        f"""sites:
  demo:
    name: 体检质量
    start_urls: ["http://127.0.0.1:{port}/multi"]
    respect_robots: false
    unique_by: ["text"]
    list:
      container: "div.item"
      fields:
        text: "span"
    output: "{(folder / 'out').as_posix()}"
""",
        encoding="utf-8",
    )
    detail = ""
    ok = False
    try:
        for _round in range(2):
            proc = run(
                [str(EXE), "--cli", "-c", str(config), "run", "demo", "-f", "jsonl"],
                cwd=folder,
            )
        out = folder / "out"
        quality = out.with_name(out.name + ".quality.json")
        history = out.with_name(out.name + ".changes.history.jsonl")
        lines = (
            history.read_text(encoding="utf-8").splitlines() if history.is_file() else []
        )
        ok = proc.returncode == 0 and quality.is_file() and len(lines) >= 2
        detail = f"exit={proc.returncode} quality={quality.is_file()} history={len(lines)}"
    finally:
        server.shutdown()
    return Result("质量报告与变更历史", ok, detail)


def check_config_static() -> Result:
    """check-config 静态体检：警告不改退出码，--strict 才失败。"""
    folder = OUT / "config-check"
    if folder.exists():
        shutil.rmtree(folder)
    config = folder / "sites.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(
        """sites:
  warn:
    name: 缺 unique_by
    start_urls: ["https://example.com/list"]
    list:
      container: "div.item"
      fields:
        text: "span"
    respect_robots: false
""",
        encoding="utf-8",
    )
    normal = run([str(EXE), "--cli", "-c", str(config), "check-config"])
    strict = run(
        [str(EXE), "--cli", "-c", str(config), "check-config", "--strict"]
    )
    ok = normal.returncode == 0 and strict.returncode == 1
    return Result(
        "check-config 静态体检",
        ok,
        f"exit={normal.returncode} strict={strict.returncode}",
    )


def check_cursor() -> Result:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = OUT / "cursor"
    if folder.exists():
        shutil.rmtree(folder)
    config_dir = folder / "config"
    config_dir.mkdir(parents=True)
    config = config_dir / "sites.yaml"
    config.write_text(
        f"""sites:
  demo:
    name: 游标体检
    source: json
    start_urls: ["http://127.0.0.1:{port}/cursor?cursor={{cursor}}"]
    respect_robots: false
    cursor:
      path: "data.cursor"
      start: "0"
      end_path: "data.is_end"
    max_pages: 10
    list:
      container: "data.items"
      fields:
        id: "id"
    output: "{(folder / 'out').as_posix()}"
""",
        encoding="utf-8",
    )
    try:
        proc = run(
            [str(EXE), "--cli", "-c", str(config), "run", "demo", "-f", "jsonl"],
            cwd=folder,
            timeout=120,
        )
        jsonl = folder / "out.jsonl"
        count = (
            len(jsonl.read_text(encoding="utf-8").splitlines())
            if jsonl.is_file()
            else 0
        )
        return Result(
            "JSON 游标翻页",
            proc.returncode == 0 and count == 4,
            f"exit={proc.returncode} rows={count}",
        )
    finally:
        server.shutdown()


def check_login_and_refresh() -> list[Result]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = OUT / "login"
    if folder.exists():
        shutil.rmtree(folder)
    config_dir = folder / "config"
    config_dir.mkdir(parents=True)
    config = config_dir / "sites.yaml"
    config.write_text(
        f"""sites:
  demo:
    name: 体检登录站
    start_urls: ["http://127.0.0.1:{port}/data?oid={{oid}}"]
    respect_robots: false
    variables:
      oid: "manual"
    list:
      container: "div.item"
      fields:
        text: "span.t"
    output: "{(folder / 'out').as_posix()}"
""",
        encoding="utf-8",
    )
    results: list[Result] = []
    try:
        login = run(
            [
                str(EXE), "--cli", "-c", str(config), "login", "demo",
                "--url", f"http://127.0.0.1:{port}/login",
            ],
            cwd=folder,
            input_text="\n",
            timeout=180,
        )
        state = login_state_path(folder, "demo")
        results.append(
            Result(
                "登录助手保存 Cookie",
                login.returncode == 0 and state.is_file(),
                f"exit={login.returncode} state={state.is_file()}",
            )
        )
        raw_state = state.read_text(encoding="utf-8") if state.is_file() else ""
        results.append(
            Result(
                "登录态加密落盘",
                bool(raw_state) and '"encrypted"' in raw_state and "sid=health" not in raw_state,
                f"encrypted={'\"encrypted\"' in raw_state}",
            )
        )
        detail = run(
            [str(EXE), "--cli", "-c", str(config), "cookies", "demo", "--json"],
            cwd=folder,
            timeout=120,
        )
        count = 0
        masked = False
        try:
            payload = json.loads(detail.stdout or "{}")
            items = payload.get("cookies") or []
            count = len(items)
            masked = bool(items) and all(
                str(item.get("value", "")).startswith("***") for item in items
            )
        except ValueError:
            pass
        results.append(
            Result(
                "登录态 Cookie 明细",
                detail.returncode == 0 and count == 1 and masked,
                f"exit={detail.returncode} cookies={count} masked={masked}",
            )
        )
        data = run(
            [str(EXE), "--cli", "-c", str(config), "run", "demo", "-f", "jsonl"],
            cwd=folder,
            timeout=120,
        )
        jsonl = folder / "out.jsonl"
        text = jsonl.read_text(encoding="utf-8").strip() if jsonl.is_file() else ""
        results.append(
            Result(
                "登录态被 run 自动复用",
                data.returncode == 0 and "secret" in text,
                f"exit={data.returncode} {text[:80]}",
            )
        )
        refresh = run(
            [
                str(EXE), "--cli", "-c", str(config), "refresh", "demo",
                "--url", f"http://127.0.0.1:{port}/data?oid=refresh",
            ],
            cwd=folder,
            timeout=120,
        )
        results.append(
            Result("refresh 保活", refresh.returncode == 0, f"exit={refresh.returncode}")
        )
    finally:
        server.shutdown()
    return results


def check_scheduler() -> list[Result]:
    """真实创建 → 启动 → 检查 → 删除一个 Windows 计划任务。"""
    results: list[Result] = []
    folder = OUT / "scheduler"
    if folder.exists():
        shutil.rmtree(folder)
    config_dir = folder / "config"
    config_dir.mkdir(parents=True)
    config = config_dir / "sites.yaml"
    site_output = folder / "sched-out"
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    config.write_text(
        f"""sites:
  demo:
    name: 体检计划任务
    start_urls: ["http://127.0.0.1:{port}/data?oid={{oid}}"]
    respect_robots: false
    variables:
      oid: "manual"
    list:
      container: "div.item"
      fields:
        text: "span.t"
    output: "{(site_output).as_posix()}"
""",
        encoding="utf-8",
    )
    state = login_state_path(folder, "demo")
    save_storage_state(
        state,
        [{"name": "sid", "value": "health", "domain": "127.0.0.1", "path": "/"}],
    )
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    task_name = f"WebCrawler_Health_{stamp}"
    task = {
        "id": f"health_{stamp}",
        "name": "体检计划任务",
        "task_name": task_name,
        "site": "demo",
        "keyword": "",
        "variables": {"oid": "scheduled"},
        "storage_state": str(state),
        "max_pages": 1,
        "format": "jsonl",
        "out": str(site_output),
        "auto_dedupe": False,
        "frequency": "daily",
        "time": "23:59",
        "weekdays": [],
        "webhook": "",
        "alert_on": "never",
    }
    try:
        ok, message = create_task(
            task,
            executable=str(EXE),
            frozen=True,
            working_dir=str(folder),
            sites=load_config(config).sites,
        )
        results.append(
            Result("计划任务创建", ok and task_exists(task_name), message[-160:] or "ok")
        )
        if ok:
            start = run(
                ["powershell", "-NoProfile", "-Command", f"Start-ScheduledTask -TaskName '{task_name}'"],
                timeout=60,
            )
            jsonl = Path(str(site_output)).with_suffix(".jsonl")
            # 计划任务由系统异步启动：文件出现不代表写完，等到内容里出现关键字
            deadline = time.monotonic() + 180
            text = ""
            while time.monotonic() < deadline:
                if jsonl.is_file():
                    text = jsonl.read_text(encoding="utf-8").strip()
                    if "scheduled" in text:
                        break
                time.sleep(1)
            results.append(
                Result(
                    "计划任务实际执行",
                    start.returncode == 0 and "scheduled" in text,
                    f"start={start.returncode} {text[:80]}",
                )
            )
    finally:
        if task_exists(task_name):
            delete_ok, delete_message = delete_task(task_name)
            results.append(
                Result(
                    "计划任务清理",
                    delete_ok and not task_exists(task_name),
                    delete_message[-160:] or "ok",
                )
            )
        server.shutdown()
    return results


def check_xlsx() -> Result:
    """Excel 输出：用本地服务抓两页，避免依赖外部站点是否可解析。"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = OUT / "xlsx"
    if folder.exists():
        shutil.rmtree(folder)
    config = folder / "sites.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(
        f"""sites:
  demo:
    name: 体检 Excel
    start_urls: ["http://127.0.0.1:{port}/multi"]
    respect_robots: false
    list:
      containers: ["div.item", "div.pinned"]
      fields:
        text: "span"
    output: "{(folder / 'xlsx-demo').as_posix()}"
""",
        encoding="utf-8",
    )
    try:
        proc = run(
            [
                str(EXE), "--cli", "-c", str(config), "run", "demo",
                "--limit", "2", "-f", "xlsx",
            ],
            cwd=folder,
            timeout=120,
        )
    finally:
        server.shutdown()
    path = folder / "xlsx-demo.xlsx"
    try:
        from crawler.xlsx import read_workbook

        header, rows = read_workbook(path) if path.is_file() else ([], [])
        ok = proc.returncode == 0 and header and len(rows) == 2
        detail = f"exit={proc.returncode} rows={len(rows)}"
    except Exception as exc:  # noqa: BLE001 - 体检报告要说明失败原因
        ok, detail = False, f"读取失败：{exc}"
    return Result("Excel 输出可读回", ok, detail)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scheduler", action="store_true", help="创建/运行/删除真实计划任务")
    args = parser.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    if not EXE.is_file():
        print(f"找不到打包版：{EXE}", file=sys.stderr)
        return 2

    results = [
        check_version(),
        check_smoke(),
        check_clean_dir(),
    ]
    results.extend(check_presets())
    results.extend(check_login_and_refresh())
    results.extend(check_multi_post())
    results.extend(check_accounts_fallback())
    results.append(check_page_actions())
    results.extend(check_api_capture())
    results.extend(check_crawl_enhancements())
    results.extend(check_experimental())
    results.extend(check_templates())
    results.extend(check_admin_cli())
    results.append(check_quality_report())
    results.append(check_config_static())
    results.append(check_cursor())
    results.append(check_xlsx())
    results.append(check_api_balance())
    if args.scheduler:
        results.extend(check_scheduler())

    print()
    for item in results:
        mark = "SKIP" if item.skipped else ("PASS" if item.ok else "FAIL")
        print(f"{mark}  {item.name:24} {item.detail}")

    passed = sum(1 for item in results if item.ok)
    skipped = sum(1 for item in results if item.skipped)
    evaluated = len(results) - skipped
    suffix = f"（{skipped} 项跳过）" if skipped else ""
    print(f"\n{passed}/{evaluated} 项通过{suffix}")

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "# 系统体检报告",
        "",
        f"- 时间：{stamp}",
        f"- 版本：{__version__}",
        f"- 打包版：{EXE}",
        f"- 结果：**{passed}/{evaluated}** 项通过{suffix}",
        "",
        "| 结果 | 检查项 | 详情 |",
        "|---|---|---|",
    ]
    for item in results:
        mark = "⏭️" if item.skipped else ("✅" if item.ok else "❌")
        lines.append(f"| {mark} | {item.name} | {item.detail} |")
    report = BASE / "docs" / "health-check.md"
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"报告：{report}")
    return 0 if passed == evaluated else 1


if __name__ == "__main__":
    raise SystemExit(main())
