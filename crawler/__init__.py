"""配置化网页爬虫：用 YAML 描述站点，requests 抓取，BeautifulSoup 解析。

对外只暴露配置相关的入口，抓取/解析/落盘模块按需单独导入，
这样 `from crawler import load_config` 不会连带加载 requests、bs4。
"""

from .config import AppConfig, ConfigError, SiteConfig, load_config

__all__ = ["AppConfig", "ConfigError", "SiteConfig", "load_config"]
__version__ = "1.38.4"
