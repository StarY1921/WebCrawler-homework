"""统一启动入口：默认开图形界面，带 `--cli` 时走命令行。

源码运行时：`python launcher_gui.py` / `python launcher_gui.py --cli list`
打包后：     `WebCrawler.exe`（双击，无控制台窗口）
             `WebCrawler.exe --cli list`（命令行，参数与 `python -m crawler` 一致）

打包使用 console 子系统 + `--hide-console hide-early`：双击时由 bootloader
隐藏自己新开的控制台，从命令行启动时则保留父窗口，输出与退出码都正常。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _resolve_base_dir() -> Path:
    """成品目录 / 源码目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _show_console() -> None:
    """`--cli` 从资源管理器启动时，控制台已被 bootloader 隐藏，这里重新显示。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        user32 = ctypes.windll.user32
        kernel32.GetConsoleWindow.restype = wintypes.HWND
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        hwnd = kernel32.GetConsoleWindow()
        if hwnd and not user32.IsWindowVisible(hwnd):
            user32.ShowWindow(hwnd, 5)  # SW_SHOW
    except Exception:  # noqa: BLE001 - 显示失败也不影响命令行本身
        pass


def _close_splash() -> None:
    """命令行模式不需要启动图，尽早关掉。

    没打包启动图时（例如 CI 上没有主题素材、构建时跳过了 --splash），
    ``pyi_splash`` 会在 import 阶段往 stderr 打一段报错；先看环境变量再导入，
    避免命令行输出被噪音污染。
    """
    if not os.environ.get("_PYI_SPLASH_IPC"):
        return
    try:
        import pyi_splash  # type: ignore

        pyi_splash.close()
    except Exception:  # noqa: BLE001 - 源码运行时没有这个模块
        pass


def _has_config_arg(argv: list[str]) -> bool:
    return any(
        item in ("-c", "--config") or item.startswith("--config=")
        for item in argv
    )


def _cli_main(base_dir: Path, argv: list[str]) -> int:
    _show_console()
    _close_splash()
    # 没写 -c 时：优先当前目录的 config（计划任务的 WorkingDirectory），
    # 其次 exe 旁边的配置；首次运行且配置缺失时从内置资源复制
    if not _has_config_arg(argv):
        from crawler.paths import bundled_root, resolve_config

        cwd_config = Path.cwd() / "config" / "sites.yaml"
        if cwd_config.is_file():
            config_path = cwd_config
        else:
            try:
                config_path = resolve_config(base_dir, bundled_root())
            except FileNotFoundError:
                config_path = base_dir / "config" / "sites.yaml"
        argv = ["--config", str(config_path), *argv]
    from crawler.cli import main as cli_main

    return cli_main(argv)


def _apply_saved_preferences(base_dir: Path) -> None:
    """在导入界面模块前把主题 / 动效偏好写进环境变量。

    theme 与 motion 的取值在模块导入时就定稿，晚于这里再改不会影响已导入的常量。
    """
    try:
        raw = json.loads((base_dir / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(raw, dict):
        return

    motion = str(raw.get("motion", "") or "")
    if motion == "off":
        os.environ.setdefault("CRAWLER_REDUCED_MOTION", "1")
    elif motion == "on":
        os.environ.setdefault("CRAWLER_FORCE_MOTION", "1")

    theme = str(raw.get("theme", "") or "")
    if theme in ("orbital", "steel"):
        os.environ.setdefault("CRAWLER_THEME", theme)

    weight = str(raw.get("font_weight", "") or "").lower()
    if weight == "bold":
        os.environ.setdefault("CRAWLER_FONT_WEIGHT", "bold")


def _single_instance() -> bool:
    """Windows 命名互斥量：再次双击 exe 时把已开窗口叫到前台，而不是开第二个。"""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        # 句柄不显式关闭，随进程退出释放；ERROR_ALREADY_EXISTS = 183
        _handle = kernel32.CreateMutexW(None, False, "Local\\WebCrawler_Configurable")
        if kernel32.GetLastError() != 183:
            return True
        hwnd = ctypes.windll.user32.FindWindowW(None, "网页爬虫 · 配置化采集")
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        return False
    except Exception:  # noqa: BLE001 - 单实例检测失败时照常启动
        return True


def main() -> int:
    raw_args = sys.argv[1:]
    base_dir = _resolve_base_dir()
    sys.path.insert(0, str(base_dir))

    # 命令行模式：去掉 --cli，剩余参数原样交给 crawler.cli
    if "--cli" in raw_args:
        return _cli_main(base_dir, [arg for arg in raw_args if arg != "--cli"])

    # 图形模式：argparse 只解析内部参数，windowed 构建下不打印帮助
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--smoke", action="store_true", help="自检后自动退出")
    args, _unknown = parser.parse_known_args()

    if not args.smoke and not _single_instance():
        return 0

    _apply_saved_preferences(base_dir)

    from crawler.gui import main as gui_main

    return gui_main(base_dir=base_dir, smoke=args.smoke)


if __name__ == "__main__":
    sys.exit(main())
