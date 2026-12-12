"""从原生 Tk 动画导出 PyInstaller 使用的首帧，可选导出预览 GIF。

Windows 开发环境在仓库根目录运行 python tools/capture_startup.py。
"""
from __future__ import annotations

import argparse
import ctypes
from pathlib import Path
import tkinter as tk

from capture_ui import GA_ROOT, ROOT, _capture
from crawler.ui.app import _enable_dpi_awareness
from crawler.ui.motion import ease_in_out
from crawler.ui.startup import HEIGHT, WIDTH, StartupScreen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gif", type=Path, help="另外导出启动场景的循环预览")
    args = parser.parse_args()
    _enable_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    try:
        screen = StartupScreen(root, ROOT, None)
        screen.deiconify()
        screen.update()
        hwnd = ctypes.windll.user32.GetAncestor(screen.winfo_id(), GA_ROOT)

        def frame(t):
            screen._on_progress(ease_in_out(t))
            screen.update()
            image = _capture(hwnd)
            if image is None or image.size != (WIDTH, HEIGHT):
                raise RuntimeError("启动窗口尺寸与首帧不一致，请检查屏幕缩放。")
            return image

        first = frame(0)
        first.save(ROOT / "assets" / "startup.png")
        if args.gif:
            frames = [frame(i / 28) for i in range(1, 29)]
            first.save(args.gif, save_all=True, append_images=frames, loop=0,
                       duration=[400] + [30] * 27 + [900])
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
