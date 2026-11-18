"""图形界面入口（兼容层）。

界面实现已经拆到 `crawler/ui/` 包：

* ``ui/theme.py``    配色、字体、ttk 样式、素材定位
* ``ui/widgets.py``  卡片 / 按钮 / 小节标题 / 顶部标题区
* ``ui/settings.py`` 窗口位置与运行参数持久化
* ``ui/preview.py``  结果预览表格
* ``ui/app.py``      窗口装配、抓取流程、线程通信

保留这个文件，是为了让 ``from crawler.gui import main``
（包括已打包的启动入口和外部脚本）继续可用。
"""

from __future__ import annotations

from .ui import CrawlerApp, main, open_path

__all__ = ["CrawlerApp", "main", "open_path"]
