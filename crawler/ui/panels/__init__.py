"""界面面板：从 `app.py` 拆出的 mixin，按功能分组后组合进 `CrawlerApp`。

拆分只搬家、不改行为：每个 mixin 里的方法原样保留，仍然通过 `self`
访问窗口状态，所以调用方（`CrawlerApp`）不需要改变。
"""

from .cards import CardsMixin
from .crawl import CrawlFlowMixin
from .dashboard import DashboardMixin
from .history import HistoryMixin
from .monitor import MonitorMixin
from .pipeline import PipelineMixin
from .settings_panel import SettingsPanelMixin
from .site_view import SiteViewMixin

__all__ = [
    "CardsMixin",
    "CrawlFlowMixin",
    "DashboardMixin",
    "HistoryMixin",
    "MonitorMixin",
    "PipelineMixin",
    "SettingsPanelMixin",
    "SiteViewMixin",
]
