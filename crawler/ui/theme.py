"""界面主题：颜色、字体、ttk 样式和素材定位集中在这里。

视觉分两层材料：

* **石墨终端**——顶栏、工作台、日志、结果表格、本次运行面板，负责「正在发生的事」；
* **纸面档案**——当前站点、站点库、历史，负责「已经记录的事」。

酸柠檬只承担信号职责：主操作、当前页签/索引、运行中、焦点与选中。
章节竖条、字段编号、普通链接、日志信息一律回到纸白或弱灰。
中文用 Noto Sans SC，拉丁标签用 Bahnschrift Condensed，大号数字用
Xolonium 科幻几何体，日志用 Cascadia Code。
几何上保持直角、切角与大面积留白，不用圆角卡片和大面积阴影。

改主题只需要动这个文件；控件代码只引用名字，不写死色值。
"""

from __future__ import annotations

import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Optional

# 主题变体在进程启动时定稿（launcher 从 settings.json 读出来写进环境变量）。
# 两套主题都使用中性石墨底；酸柠檬只承担信号色，不铺大面积。
THEME_VARIANT = os.environ.get("CRAWLER_THEME", "orbital").strip().lower()
UI_SCALE = 1.0

# ---------------------------------------------------------------------------
# 配色（石墨 · 酸柠檬 / 故障色）
# ---------------------------------------------------------------------------

BG = "#0A0B09"          # 石墨黑：接近中性，去掉旧版的蓝调
CARD = "#171913"        # 面板底色
CARD_2 = "#22241E"      # 抬升面板 / 悬停底色
INPUT_BG = "#0C0D0A"    # 输入框、文本域

BORDER = "#43463C"       # 输入框/可交互边界
BORDER_STRONG = "#63675A"  # 悬停、强调边界
BORDER_SOFT = "#33362C"  # 静态面板边界：只做分隔，不喊话
DIVIDER = "#2A2D25"      # 卡片内部的细分隔线，保持克制
TEXT = "#F2F3EB"        # 纸白主文字
MUTED = "#ADB0A3"       # 次要文字
FAINT = "#7F8376"       # 最弱的辅助文字（小字号仍保持 4.5:1 以上对比度）

ACCENT = "#D9F24B"      # 酸柠檬：只给主操作、当前、运行中、焦点、选中
ACCENT_HOVER = "#E9FF73"
ACCENT_SOFT = "#252B11"  # 柠檬暗底
ACCENT_SOFT_2 = "#3A4418"

ACTION = "#D9F24B"      # 主操作：一整块酸柠檬指令键
ACTION_HOVER = "#E9FF73"
ACTION_DISABLED = "#292B21"
ACTION_DISABLED_TEXT = "#6C6F5B"
ACTION_TEXT = "#0A0B07"

HEADER = "#080907"      # 顶栏
HEADER_SUB = "#A2A598"
HEADER_HATCH = "#12130F"  # 顶栏 45° 斜纹
GOLD = "#D9F24B"        # 顶栏点缀

OK = "#A8D96F"
OK_BG = "#1E2812"
WARN = "#D5D8C4"
WARN_BG = "#22241B"
ERROR = "#FF6B6B"
ERROR_BG = "#2A1214"
IDLE = "#868A7B"
IDLE_BG = "#171812"

# 极细故障条纹：只出现在主视觉和顶栏，面积很小
CYAN = "#63E8FF"
MAGENTA = "#FF4FA3"

# 浅色纸面板：参考图里灰白卡片压在深底上的做法
LIGHT_BG = "#D9DAD0"
LIGHT_INK = "#0A0B08"
LIGHT_MUTED = "#54564C"
LIGHT_LINE = "#B6B8AC"
PAPER_HEAD = "#C7C9BD"      # 纸面表头 / 分页签
PAPER_HOVER = "#C6C8BC"
PAPER_PRESS = "#B9BCB0"
PAPER_SELECT = "#141512"    # 纸上选中：墨色反白
PAPER_SELECT_FG = "#F0F1E8"
PAPER_BAR = "#6B741F"       # 纸上数据条：把酸柠压成橄榄墨

# 日志区：更深的控制台；信息行回到纸白，只有警告/错误保留颜色
LOG_BG = "#060705"
LOG_FG = "#D3D6C8"
LOG_INFO = "#DFE2D4"
LOG_TIME = "#4B4E42"
LOG_SELECT = "#333B16"

# 结果预览的斑马纹与选中色
PREVIEW_ODD = "#0E0F0C"
PREVIEW_HEAD = "#191A16"
PREVIEW_SELECT = "#343D17"
PREVIEW_SELECT_FG = "#E9FF73"
PREVIEW_FLASH = "#2D3516"   # 新写入的一行短暂点亮

# 「冷钢灰」变体：降低柠檬饱和度，纸面板更偏冷灰。
_STEEL = {
    "BG": "#0A0C0B", "CARD": "#141715", "CARD_2": "#1D211E",
    "INPUT_BG": "#0E100E", "BORDER": "#3B403B", "BORDER_STRONG": "#5C625A",
    "DIVIDER": "#262B26",
    "TEXT": "#EFF2EC", "MUTED": "#AAB0A7", "FAINT": "#7D837A",
    "ACCENT": "#A8CEC2", "ACCENT_HOVER": "#CBE8DE",
    "ACCENT_SOFT": "#1B2925", "ACCENT_SOFT_2": "#2A3D37",
    "ACTION": "#D6E4DF", "ACTION_HOVER": "#EAF4F0",
    "ACTION_DISABLED": "#272C29", "ACTION_DISABLED_TEXT": "#6B736E",
    "ACTION_TEXT": "#090B0A", "HEADER": "#080A09", "HEADER_SUB": "#A3AAA4",
    "HEADER_HATCH": "#111512", "GOLD": "#A8CEC2",
    "OK": "#93C8AD", "OK_BG": "#1A2822",
    "WARN": "#D3D8CE", "WARN_BG": "#21261F",
    "ERROR": "#FF7077", "ERROR_BG": "#2A1215",
    "IDLE": "#838C82", "IDLE_BG": "#171B16",
    "CYAN": "#78DBEE", "MAGENTA": "#F058A6",
    "LIGHT_BG": "#D3D8D1", "LIGHT_INK": "#0A0C09",
    "LIGHT_MUTED": "#50594F", "LIGHT_LINE": "#AFB7AE",
    "LOG_BG": "#050706", "LOG_FG": "#CED7CF", "LOG_INFO": "#A8CEC2",
    "LOG_TIME": "#494F48", "LOG_SELECT": "#2A3D37",
    "PREVIEW_ODD": "#0D100E", "PREVIEW_HEAD": "#181D19",
    "PREVIEW_SELECT": "#2D3C37", "PREVIEW_SELECT_FG": "#CBE8DE",
    "PREVIEW_FLASH": "#263430",
}
if THEME_VARIANT == "steel":
    globals().update(_STEEL)

# 全主题共用现代卡片风格：去切角、圆角按钮、更松的留白；
# 颜色仍按 variants 走，不引入新的色系。
FLAT_UI = True
RADIUS = 10
HERO_BG = "#0B0D09"
HERO_IMAGE = True

# ---------------------------------------------------------------------------
# 字体：正文走中文黑体，拉丁与数字走 DIN 窄体，日志走等宽
# ---------------------------------------------------------------------------

FAMILY = "Microsoft YaHei UI"
DIN = "Segoe UI"                   # 标识、编号、小字标签
DIN_BOLD = "Segoe UI"              # 表格/读数
DISPLAY = "Segoe UI Variable Display"  # 大号数字
MONO = "Cascadia Code"

# 字体粗细在进程启动时定稿（设置面板保存后提示重启生效）。
# Tk 只支持 normal / bold 两档，所以这里只做「常规 / 加粗」。
FONT_WEIGHT = os.environ.get("CRAWLER_FONT_WEIGHT", "normal").strip().lower()
BODY_WEIGHT = "bold" if FONT_WEIGHT == "bold" else "normal"

FONT = (FAMILY, 11, BODY_WEIGHT)
FONT_SMALL = (FAMILY, 11, BODY_WEIGHT)
FONT_BOLD = (FAMILY, 11, "bold")
FONT_SECTION = (FAMILY, 11, "bold")
FONT_TITLE = (FAMILY, 28, "bold")
FONT_SUBTITLE = (FAMILY, 11, BODY_WEIGHT)
FONT_NUMBER = (DISPLAY, 30)
FONT_HERO_NUMBER = (DISPLAY, 18)
FONT_DATA = (DIN_BOLD, 12)
FONT_CODE = (DIN, 10)
FONT_MONO = (MONO, 11)
FONT_GIANT = (DIN, 62)

# ---------------------------------------------------------------------------
# 间距：统一走 4 的倍数
# ---------------------------------------------------------------------------

PAGE_X = 28             # 页面左右留白
PAGE_Y = 20             # 页面上下留白
GAP = 16                # 区块/卡片之间
CARD_X = 20             # 卡片内左右留白
CARD_Y = 18             # 卡片内上下留白
RADIUS_HINT = RADIUS    # 现代主题统一圆角


def apply_ui_scale(root: tk.Tk, scale: float) -> None:
    """按用户偏好放大/缩小界面。必须在创建控件前调用，只影响之后的字号解析。"""
    global UI_SCALE
    try:
        factor = max(0.8, min(1.6, float(scale)))
    except (TypeError, ValueError):
        return
    if abs(factor - 1.0) < 0.01:
        return
    UI_SCALE = factor
    try:
        base = float(root.tk.call("tk", "scaling"))
        root.tk.call("tk", "scaling", base * factor)
    except tk.TclError:
        pass


def apply_theme(root: tk.Tk) -> None:
    """统一样式。clam 才允许自定义颜色，vista 主题会忽略大部分配置。"""
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(".", font=FONT, background=BG, foreground=TEXT)

    # 输入类控件：深底、发丝描边、聚焦时亮青色。
    # padding 从 7 收到 5：输入框高度少 4px，任务卡在 820 高的窗口里更紧凑。
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(
            name,
            padding=5,
            fieldbackground=INPUT_BG,
            background=INPUT_BG,
            foreground=TEXT,
            insertcolor=TEXT,
            bordercolor=BORDER_STRONG,
            lightcolor=BORDER_STRONG,
            darkcolor=BORDER_STRONG,
            arrowcolor=MUTED,
        )
        style.map(
            name,
            fieldbackground=[("readonly", INPUT_BG), ("disabled", CARD_2)],
            foreground=[("disabled", FAINT)],
            bordercolor=[("focus", ACCENT), ("hover", "#4A4D40")],
            lightcolor=[("focus", ACCENT)],
            darkcolor=[("focus", ACCENT)],
        )

    style.configure(
        "Error.TSpinbox",
        fieldbackground="#261114" if not FLAT_UI else ERROR_BG,
        foreground=TEXT,
        insertcolor=TEXT,
        bordercolor=ERROR,
        lightcolor=ERROR,
        darkcolor=ERROR,
        arrowcolor=ERROR,
    )
    style.map(
        "Error.TSpinbox",
        bordercolor=[("focus", ERROR), ("hover", ERROR)],
        lightcolor=[("focus", ERROR)],
        darkcolor=[("focus", ERROR)],
    )

    style.configure(
        "Search.TEntry",
        padding=(9, 6),
        fieldbackground=INPUT_BG,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
    )
    style.map(
        "Search.TEntry",
        fieldbackground=[("focus", INPUT_BG)],
        bordercolor=[("focus", ACCENT)],
        lightcolor=[("focus", ACCENT)],
        darkcolor=[("focus", ACCENT)],
    )

    # 勾选框：暗底方块，选中时整块点亮成琥珀，像仪表面板上的指示灯
    style.configure(
        "TCheckbutton",
        background=CARD,
        foreground=TEXT,
        focuscolor=CARD,
        padding=2,
        indicatorbackground=INPUT_BG,
        indicatorforeground=ACTION_TEXT,
        upperbordercolor=BORDER_STRONG,
        lowerbordercolor=BORDER_STRONG,
        indicatormargin=(0, 0, 8, 0),
    )
    style.map(
        "TCheckbutton",
        background=[("active", CARD)],
        foreground=[("active", TEXT)],
        indicatorbackground=[("selected", ACCENT), ("active", CARD_2)],
        upperbordercolor=[("selected", ACCENT), ("active", BORDER_STRONG)],
        lowerbordercolor=[("selected", ACCENT), ("active", BORDER_STRONG)],
    )

    style.configure(
        "Small.TButton",
        padding=(9, 3),
        background=CARD,
        foreground=MUTED,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        focuscolor=CARD,
        font=FONT_SMALL,
    )
    style.map(
        "Small.TButton",
        background=[("active", CARD_2)],
        foreground=[("active", TEXT)],
        bordercolor=[("hover", BORDER_STRONG)],
    )

    style.configure(
        "Accent.Horizontal.TProgressbar",
        troughcolor=BG,
        bordercolor=BG,
        lightcolor=ACCENT,
        darkcolor=ACCENT,
        background=ACCENT,
    )

    # 滚动条：ttk 只有 clam 才能上色；经典 tk 滚动条在 Windows 上会被画成白色
    for orient_name in ("Vertical", "Horizontal"):
        style.configure(
            f"Dark.{orient_name}.TScrollbar",
            background=BORDER,
            troughcolor=BG,
            bordercolor=BG,
            lightcolor=BORDER,
            darkcolor=BORDER,
            arrowcolor=MUTED,
            arrowsize=12,
            gripcount=0,
            width=10,
        )
        style.map(
            f"Dark.{orient_name}.TScrollbar",
            background=[("active", BORDER_STRONG), ("pressed", BORDER_STRONG)],
            arrowcolor=[("active", TEXT)],
        )
        style.configure(
            f"Paper.{orient_name}.TScrollbar",
            background=LIGHT_MUTED,
            troughcolor=LIGHT_BG,
            bordercolor=LIGHT_BG,
            lightcolor=LIGHT_MUTED,
            darkcolor=LIGHT_MUTED,
            arrowcolor=LIGHT_INK,
            arrowsize=12,
            gripcount=0,
            width=10,
        )
        style.map(
            f"Paper.{orient_name}.TScrollbar",
            background=[("active", LIGHT_INK), ("pressed", LIGHT_INK)],
            arrowcolor=[("active", LIGHT_INK)],
        )

    style.configure(
        "Preview.Treeview",
        background=CARD,
        fieldbackground=CARD,
        foreground=TEXT,
        rowheight=30,
        borderwidth=0,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        font=FONT_SMALL,
    )
    style.map(
        "Preview.Treeview",
        background=[("selected", PREVIEW_SELECT)],
        foreground=[("selected", PREVIEW_SELECT_FG)],
    )
    style.configure(
        "Preview.Treeview.Heading",
        background=PREVIEW_HEAD,
        foreground=MUTED,
        relief="flat",
        borderwidth=0,
        font=FONT_SMALL,
        padding=(8, 7),
    )
    style.map("Preview.Treeview.Heading", background=[("active", CARD_2)])

    # 纸面表格：配置页与历史记录用同一套墨色读数
    style.configure(
        "Paper.Treeview",
        background=LIGHT_BG,
        fieldbackground=LIGHT_BG,
        foreground=LIGHT_INK,
        rowheight=30,
        borderwidth=0,
        bordercolor=LIGHT_LINE,
        lightcolor=LIGHT_LINE,
        darkcolor=LIGHT_LINE,
        font=FONT_SMALL,
    )
    style.map(
        "Paper.Treeview",
        background=[("selected", PAPER_SELECT)],
        foreground=[("selected", PAPER_SELECT_FG)],
    )
    style.configure(
        "Paper.Treeview.Heading",
        background=PAPER_HEAD,
        foreground=LIGHT_INK,
        relief="flat",
        borderwidth=0,
        font=FONT_SMALL,
        padding=(8, 7),
    )
    style.map("Paper.Treeview.Heading", background=[("active", PAPER_HOVER)])

    # 下拉列表是原生 Tk Listbox，只能通过 option 数据库上色
    root.option_add(
        "*TCombobox*Listbox.font",
        f"{{{FAMILY}}} {max(9, int(round(FONT[1] * UI_SCALE)))}",
    )
    root.option_add("*TCombobox*Listbox.background", CARD_2)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", PREVIEW_SELECT)
    root.option_add("*TCombobox*Listbox.selectForeground", ACCENT)
    root.option_add("*TCombobox*Listbox.borderWidth", 0)
    root.option_add("*Menu.background", CARD_2)
    root.option_add("*Menu.foreground", TEXT)
    root.option_add("*Menu.activeBackground", ACCENT_SOFT_2)
    root.option_add("*Menu.activeForeground", ACCENT)
    root.option_add("*Menu.font", f"{{{FAMILY}}} 10 {BODY_WEIGHT}")


# ---------------------------------------------------------------------------
# 素材定位
# ---------------------------------------------------------------------------


def asset_path(
    base_dir: Path, bundled_dir: Optional[Path], name: str
) -> Optional[Path]:
    """先找 exe/项目旁的 assets，再找 PyInstaller 解压出来的内置素材。"""
    candidates = [Path(base_dir) / "assets" / name]
    if bundled_dir is not None:
        candidates.append(Path(bundled_dir) / "assets" / name)
    for path in candidates:
        if path.is_file():
            return path
    return None


def _colorref(value: str) -> int:
    """#RRGGBB → Windows COLORREF（0x00BBGGRR）。"""
    raw = value.lstrip("#")
    red, green, blue = (int(raw[index:index + 2], 16) for index in (0, 2, 4))
    return (blue << 16) | (green << 8) | red


def apply_dark_titlebar(window: tk.Misc) -> None:
    """把系统标题栏刷成石墨色，别让一条白边压在深色界面上。

    Win10 2004+ 用 DWMWA_USE_IMMERSIVE_DARK_MODE（20）；Win11 再直接给
    标题栏、边框和标题文字上色。任何一步失败都安静跳过，界面照常可用。
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes

        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()
        dark = ctypes.c_int(1)
        for attribute in (20, 19):
            if dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(dark), ctypes.sizeof(dark)
            ) == 0:
                break
        for attribute, color in (
            (35, BG),        # DWMWA_CAPTION_COLOR
            (34, BORDER),    # DWMWA_BORDER_COLOR
            (36, TEXT),      # DWMWA_TEXT_COLOR
        ):
            value = ctypes.c_int(_colorref(color))
            dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            )
    except Exception:  # noqa: BLE001 - 非 Win11 或旧版 dwmapi 没有这些属性
        pass
