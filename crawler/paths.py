"""运行时路径解析：让同一份代码在"源码运行"和"PyInstaller 打包的 exe"下都能找到配置。

打包后有两个容易混淆的目录：

* exe 所在目录          —— 用户看得见、可以编辑配置和查看数据的地方；
* `sys._MEIPASS`        —— onefile 解压出来的临时目录，程序退出就没了。

所以策略是：优先用 exe 旁的 config；没有就把打包进去的默认配置复制出来。
这样用户第一次双击 exe 就能直接改配置，而不用去临时目录里找。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Optional

CONFIG_RELATIVE = Path("config") / "sites.yaml"


def app_base_dir() -> Path:
    """程序根目录：源码运行时是项目根目录，打包后是 exe 所在目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundled_root() -> Optional[Path]:
    """onefile 模式的临时解压目录；非打包运行时返回 None。"""
    root = getattr(sys, "_MEIPASS", None)
    return Path(root) if root else None


def resolve_config(base_dir: Path, bundled: Optional[Path] = None) -> Path:
    """返回可用的配置文件路径。

    顺序：exe 旁 config/sites.yaml → 打包内置配置（复制到 exe 旁）→ 报错。
    """
    local = Path(base_dir) / CONFIG_RELATIVE
    if local.is_file():
        return local

    if bundled is not None:
        source = Path(bundled) / CONFIG_RELATIVE
        if source.is_file():
            local.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, local)
            return local

    raise FileNotFoundError(
        f"未找到配置文件：{local}\n"
        f"请把 config/sites.yaml 放到该位置，或用 -c 指定其他配置文件。"
    )
