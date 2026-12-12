"""重新截取界面图，更新 ``docs/gui.png``。

用法（项目根目录）::

    python tools/capture_ui.py
    python tools/capture_ui.py --size 1440x900 --out docs/gui.png
    python tools/capture_ui.py --view flow --drawer log --with-settings --out x.png

做法：启动真实的 ``CrawlerApp``，等启动动画结束，用 ``PrintWindow`` 抓窗口位图。
不抢焦点、不改用户的 ``settings.json``，所以可以在任何会话里随手跑一次。

README 里用 ``![](docs/gui.png)`` 引用这张图，打包脚本会把它复制到
``WebCrawler\\docs\\``；改完界面后跑一次这个脚本即可，不必手工截图。
"""

from __future__ import annotations

import argparse
import ctypes
import sys
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from crawler.config import load_config  # noqa: E402
from crawler.ui.app import CrawlerApp  # noqa: E402

GA_ROOT = 2
SW_SHOWNOACTIVATE = 4
PW_RENDERFULLCONTENT = 2


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _capture(hwnd: int) -> Image.Image | None:
    """PrintWindow 抓窗口：不激活窗口，叠在别的程序后面也能抓。"""
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None

    window_dc = user32.GetWindowDC(hwnd)
    mem_dc = gdi32.CreateCompatibleDC(window_dc)
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    gdi32.SelectObject(mem_dc, bitmap)
    try:
        user32.PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT)
        info = _BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height  # 负数表示自上而下
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0
        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(mem_dc, bitmap, 0, height, buffer, ctypes.byref(info), 0)
        return Image.frombuffer(
            "RGBA", (width, height), buffer, "raw", "BGRA", 0, 1
        ).convert("RGB")
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, window_dc)


def main() -> int:
    parser = argparse.ArgumentParser(description="截取当前界面并写入 docs/gui.png")
    parser.add_argument("--out", default=str(ROOT / "docs" / "gui.png"))
    parser.add_argument("--size", default="1440x900", help="窗口尺寸，如 1440x900")
    parser.add_argument("--wait", type=float, default=4.0, help="等启动动画结束的秒数")
    parser.add_argument("--max-width", type=int, default=1440, help="输出图最大宽度")
    parser.add_argument(
        "--view", default="collect",
        choices=("collect", "flow", "site", "log", "result"),
        help="截哪个视图（默认采集概览）",
    )
    parser.add_argument(
        "--drawer", default="log", choices=("log", "run", "activity", "closed"),
        help="流水线视图右侧抽屉的分页；closed 表示收起",
    )
    parser.add_argument(
        "--demo-run", type=float, default=0.0, metavar="SECONDS",
        help="用临时目录跑离线示例，开跑 SECONDS 秒后截图（拍运行中的状态；不碰 data/）",
    )
    parser.add_argument(
        "--effects", choices=("off", "simple", "rich"), default=None,
        help="临时指定动效强度（不写回 settings.json）",
    )
    parser.add_argument(
        "--background", choices=("plain", "grid", "orbit"), default=None,
        help="临时指定背景样式（不写回 settings.json）",
    )
    parser.add_argument(
        "--settings-dialog", action="store_true",
        help="截设置窗口（看动效强度与背景选项），而不是主窗口",
    )
    parser.add_argument(
        "--with-settings", action="store_true",
        help="只读载入本机 settings.json（站点与运行历史），不写回、不启动 API",
    )
    args = parser.parse_args()

    try:
        width, height = (int(part) for part in args.size.lower().split("x"))
    except ValueError:
        parser.error("--size 需要写成 1440x900 这种格式")

    config_path = ROOT / "config" / "sites.yaml"
    config = load_config(config_path)

    settings = None
    if args.with_settings:
        from dataclasses import replace

        from crawler.ui.settings import load_settings, settings_path

        loaded = load_settings(settings_path(ROOT))
        if loaded is not None:
            # 截图只借用站点与历史：不自启 API、不检查更新、不恢复窗口位置
            settings = replace(
                loaded, api_enabled=False, update_url="", geometry="", zoomed=False,
            )

    if args.effects or args.background:
        from dataclasses import replace as _replace

        from crawler.ui.settings import Settings as _Settings

        settings = _replace(
            settings or _Settings(),
            **({"effects": args.effects} if args.effects else {}),
            **({"background": args.background} if args.background else {}),
        )

    base_dir = ROOT
    if args.demo_run > 0:
        import tempfile

        # 示例输出和运行历史都写进临时目录，不污染项目里的 data/
        base_dir = Path(tempfile.mkdtemp(prefix="crawler-capture-"))

    root = tk.Tk()
    app = CrawlerApp(root, base_dir, config_path, config, bundled_dir=ROOT, settings=settings)
    # 截图不该覆盖用户真实的设置文件
    app._save_settings = lambda: None  # type: ignore[method-assign]

    started = time.monotonic()
    demo_at: list[float] = []

    def grab() -> None:
        if time.monotonic() - started < args.wait:
            root.after(250, grab)
            return
        if args.demo_run > 0:
            if not demo_at:
                if args.view != "collect":
                    app._switch_view(args.view)
                app._quick_demo()
                demo_at.append(time.monotonic())
            if time.monotonic() - demo_at[0] < args.demo_run:
                root.after(250, grab)
                return

        if args.settings_dialog:
            from crawler.ui.settings import Settings as _S
            from crawler.ui.settings_dialog import SettingsDialog

            dialog = SettingsDialog(
                root, app.settings or _S(), lambda _s: None,
                base_dir=base_dir, config_path=config_path,
            )
            dialog.update()
            time.sleep(0.8)
            dialog.update()
            dwnd = ctypes.windll.user32.GetAncestor(dialog.winfo_id(), GA_ROOT)
            image = _capture(dwnd)
            if image is None:
                print("截图失败：设置窗口尺寸为 0", file=sys.stderr)
                root.destroy()
                return
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            image.save(out)
            print(f"saved {out} ({image.width}x{image.height})")
            root.destroy()
            return

        if args.view != "collect":
            app._switch_view(args.view)
        if args.view == "flow":
            if args.drawer == "closed":
                app._set_right_visible(False)
            else:
                app._set_right_visible(True)
                app._set_drawer_tab(args.drawer)
        hwnd = ctypes.windll.user32.GetAncestor(root.winfo_id(), GA_ROOT)
        ctypes.windll.user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        root.geometry(f"{width}x{height}")
        root.update()
        time.sleep(0.8)
        root.update()

        image = _capture(hwnd)
        if image is None:
            print("截图失败：窗口尺寸为 0", file=sys.stderr)
            root.destroy()
            return
        if image.width > args.max_width:
            ratio = args.max_width / image.width
            image = image.resize(
                (args.max_width, int(image.height * ratio)), Image.LANCZOS
            )

        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        image.save(out)
        print(f"saved {out} ({image.width}x{image.height})")
        root.destroy()

    root.after(600, grab)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
