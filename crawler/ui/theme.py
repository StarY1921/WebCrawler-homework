"""界面主题：颜色、字体、ttk 样式和素材定位集中在这里。

视觉分两层材料：

* **石墨终端**——顶栏、工作台、日志、结果表格、本次运行面板，负责「正在发生的事」；
* **纸面档案**——当前站点、站点库、历史，负责「已经记录的事」。

气质参照 Penumbra：把界面当成安静的夜空——深石黑表面、发丝分割线、
柔和的正文光。展示与章节标题走衬线，表单和密排界面走无衬线。
信号黄只承担唯一信号：主操作、当前页签/索引、运行中、焦点与选中，
不再铺成身份色。章节竖条、编号和普通说明回到柔白或冷灰。
字体取《流浪地球》式的工业科幻界面感：拉丁字母和数字走加宽的方正体
（Michroma，Eurostile / Microgramma 一路），读数用 Chakra Petch；中文标题
改成粗黑体（Noto Sans SC Bold），正文仍是 Noto Sans SC / Segoe UI Variable，
日志仍用 Cascadia Code。两款拉丁字体是 SIL OFL 开源字体，随 assets/fonts/
一起分发，用 Windows 的 AddFontResourceEx 按进程私有方式载入，不装进系统；
缺字或载入失败时退回 Bahnschrift / Segoe UI，界面照常可用。几何上卡片约
6px 圆角，主按钮接近胶囊，不用大面积阴影或故障色条。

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
# 两套主题都使用中性石墨底；信号黄只承担信号色，不铺大面积。
THEME_VARIANT = os.environ.get("CRAWLER_THEME", "orbital").strip().lower()
UI_SCALE = 1.0

# ---------------------------------------------------------------------------
# 配色（石墨 · 信号黄）
# ---------------------------------------------------------------------------

BG = "#0D0E0F"          # 夜空石黑：略冷，去掉旧的橄榄调
CARD = "#191A1B"        # 略抬起的沉表面
CARD_2 = "#202122"      # 抬升面板 / 悬停底色
CARD_HOVER = "#292A2B"    # 次要按钮再抬升一档
PRESS_BG = "#333435"      # 表格行按下
INPUT_BG = "#111213"    # 输入框、文本域

BORDER = "#343536"       # 发丝边界：静，不喊
BORDER_STRONG = "#48494A"  # 悬停、强调边界
BORDER_HOVER = "#3C3D3E"  # 输入框悬停描边
BORDER_SOFT = "#292A2B"  # 静态面板边界
DIVIDER = "#292A2B"      # 卡片内部的发丝分隔
TEXT = "#F4F4F2"        # 柔白主文字
MUTED = "#A9ABAC"       # 次要文字：中性灰
FAINT = "#909293"       # 最弱的辅助文字（小字号仍保持可读）

ACCENT = "#FFFA00"      # 信号黄：只给主操作、当前、运行中、焦点、选中
ACCENT_HOVER = "#FFFC61"
ACCENT_SOFT = "#222216"  # 黄色暗底，压得更低
ACCENT_SOFT_2 = "#343216"
ACCENT_DIM = "#635F15"    # 弱化黄色：启动进度等小面积装饰

ACTION = "#FFFA00"      # 主操作：一枚黄色胶囊
ACTION_HOVER = "#FFFC61"
ACTION_DISABLED = "#2D2E2F"
ACTION_DISABLED_TEXT = "#858687"
ACTION_TEXT = "#151515"

HEADER = "#0B0C0D"      # 顶栏
HEADER_SUB = "#A9ABAC"
HEADER_HATCH = "#101014"  # 保留名字，顶栏不再画斜纹
GOLD = "#FFFA00"        # 仅在真正的信号位使用

OK = "#A8D96F"
OK_BG = "#161A12"
WARN = "#C8C8CE"
WARN_BG = "#1C1C1F"
ERROR = "#FF6B6B"
ERROR_BG = "#2A1214"
IDLE = "#7A7A82"
IDLE_BG = "#121214"

# 兼容旧引用；Penumbra 气质下不再使用故障霓虹
CYAN = "#63E8FF"
MAGENTA = "#FF4FA3"

# 浅色纸面板：参考图里灰白卡片压在深底上的做法
LIGHT_BG = "#E5E5E2"
LIGHT_INK = "#141414"
LIGHT_MUTED = "#505150"
LIGHT_LINE = "#BABBB8"
PAPER_HEAD = "#D5D5D2"      # 纸面表头 / 分页签
PAPER_HOVER = "#D2D2CF"
PAPER_PRESS = "#C6C6C2"
PAPER_SELECT = "#191A1B"    # 纸上选中：墨色反白
PAPER_SELECT_FG = "#F2F2EF"
PAPER_BAR = "#716B17"       # 纸上数据条：把亮黄压成橄榄墨

# 日志区：更深的控制台；信息行回到纸白，只有警告/错误保留颜色
LOG_BG = "#090A0B"
LOG_FG = "#D0D0D4"
LOG_INFO = "#DEDEE2"
LOG_TIME = "#838486"
LOG_SELECT = "#343216"

# 结果预览的斑马纹与选中色
PREVIEW_ODD = "#141516"
PREVIEW_HEAD = "#202122"
PREVIEW_SELECT = "#343216"
PREVIEW_SELECT_FG = "#FFFC61"
PREVIEW_FLASH = "#2D2C17"   # 新写入的一行短暂点亮

# 概览趋势图与流水线画布：实底、无模糊，只比卡片底高半档
TREND_FILL = "#292817"      # 趋势折线下的面积
FLOW_DOT = "#343536"        # 流水线画布的点阵

# 页面底板装饰（backdrop.py）：全部落在 BG 之上半档，避免压到正文对比度
BACKDROP_DOT = "#1C1D1E"    # 页边距与卡片缝隙里的点阵
BACKDROP_LINE = "#1D1E1F"   # 刻度、轨道环
BACKDROP_STAR = "#464748"   # 稀疏亮星
BACKDROP_GLOW = "#202013"   # 光晕最亮处（黄色暗底，仍比正文暗得多）

# 「冷钢灰」变体：降低黄色饱和度，纸面板更偏冷灰。
_STEEL = {
    "BG": "#08090A", "CARD": "#131516", "CARD_2": "#1A1D1E",
    "CARD_HOVER": "#222627", "PRESS_BG": "#2A2E2F",
    "INPUT_BG": "#0C0E0E", "BORDER": "#2C3233", "BORDER_STRONG": "#3E4647",
    "BORDER_HOVER": "#353B3C", "BORDER_SOFT": "#222627",
    "DIVIDER": "#1C2021",
    "TEXT": "#F1F3F2", "MUTED": "#9AA3A4", "FAINT": "#6E7677",
    "ACCENT": "#A8CEC2", "ACCENT_HOVER": "#CBE8DE",
    "ACCENT_SOFT": "#1B2925", "ACCENT_SOFT_2": "#2A3D37",
    "ACCENT_DIM": "#3E5A52",
    "ACTION": "#D6E4DF", "ACTION_HOVER": "#EAF4F0",
    "ACTION_DISABLED": "#272C29", "ACTION_DISABLED_TEXT": "#6B736E",
    "ACTION_TEXT": "#090B0A", "HEADER": "#070809", "HEADER_SUB": "#9AA3A4",
    "HEADER_HATCH": "#101213", "GOLD": "#A8CEC2",
    "OK": "#93C8AD", "OK_BG": "#1A2822",
    "WARN": "#D3D8CE", "WARN_BG": "#21261F",
    "ERROR": "#FF7077", "ERROR_BG": "#2A1215",
    "IDLE": "#838C82", "IDLE_BG": "#171B16",
    "CYAN": "#78DBEE", "MAGENTA": "#F058A6",
    "LIGHT_BG": "#D3D8D1", "LIGHT_INK": "#0A0C09",
    "LIGHT_MUTED": "#50594F", "LIGHT_LINE": "#AFB7AE",
    "PAPER_HEAD": "#BFC6BF", "PAPER_HOVER": "#BDC4BD", "PAPER_PRESS": "#B0B8B0",
    "PAPER_SELECT": "#121614", "PAPER_SELECT_FG": "#E8EEE9", "PAPER_BAR": "#3E6B5C",
    "HERO_BG": "#08090A",
    "LOG_BG": "#050606", "LOG_FG": "#CDD3D3", "LOG_INFO": "#A8CEC2",
    "LOG_TIME": "#484E4E", "LOG_SELECT": "#1C2A27",
    "PREVIEW_ODD": "#0F1212", "PREVIEW_HEAD": "#171B1B",
    "PREVIEW_SELECT": "#1C2A27", "PREVIEW_SELECT_FG": "#CBE8DE",
    "PREVIEW_FLASH": "#1A2422",
    "TREND_FILL": "#181C1C", "FLOW_DOT": "#293031",
    "BACKDROP_DOT": "#202626", "BACKDROP_LINE": "#1A2020",
    "BACKDROP_STAR": "#38403F", "BACKDROP_GLOW": "#1E2B28",
}
if THEME_VARIANT == "steel":
    globals().update(_STEEL)

# 全主题共用安静的编辑气质：发丝描边、略柔的圆角，颜色仍按 variants 走。
FLAT_UI = True
RADIUS = 12 if THEME_VARIANT == "steel" else 6
if THEME_VARIANT != "steel":
    HERO_BG = BG
HERO_IMAGE = True

# ---------------------------------------------------------------------------
# 字体：系统已装的按名字挑，缺什么就回退；assets/fonts 里捆绑两款 OFL 拉丁字体。
# 页面标题/章节：Noto Sans SC Bold（粗黑体）；拉丁标签、读数：Michroma（加宽方正）；
# 数据小读数：Chakra Petch SemiBold；正文：Noto Sans SC + Segoe UI Variable。
# 等宽：Cascadia Code → Consolas。
# ---------------------------------------------------------------------------

def _font_families_installed() -> set[str]:
    """用字体注册表探测已装字体，避免在导入时创建 Tk 根窗口。"""
    names: set[str] = set()
    try:
        import winreg
    except ImportError:
        return names
    roots = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
    )
    suffixes = (
        " (TrueType)", " (OpenType)", " (TrueType Collection)",
        " (All res)", " (TrueType Collection Font)",
    )
    for hive, path in roots:
        try:
            key = winreg.OpenKey(hive, path)
        except OSError:
            continue
        try:
            index = 0
            while True:
                try:
                    label, _value, _typ = winreg.EnumValue(key, index)
                except OSError:
                    break
                index += 1
                family = label
                for suffix in suffixes:
                    if family.endswith(suffix):
                        family = family[: -len(suffix)]
                        break
                family = family.strip()
                if family:
                    names.add(family)
        finally:
            key.Close()
    return names


_FONT_FAMILIES = {name.lower(): name for name in _font_families_installed()}

# 随包分发的拉丁字体（SIL OFL，见 assets/fonts/NOTICE.md）：族名 → 文件名。
BUNDLED_FONTS = {
    "Michroma": "Michroma-Regular.ttf",
    "Chakra Petch SemiBold": "ChakraPetch-SemiBold.ttf",
}


def _bundled_font_dirs() -> list[Path]:
    dirs: list[Path] = []
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent / "assets" / "fonts")
        bundled = getattr(sys, "_MEIPASS", None)
        if bundled:
            dirs.append(Path(bundled) / "assets" / "fonts")
    dirs.append(Path(__file__).resolve().parents[2] / "assets" / "fonts")
    return dirs


def load_bundled_fonts() -> list[str]:
    """把 assets/fonts 里的字体按「仅本进程可见」载入，返回载入成功的族名。

    只走 Windows 自带的 AddFontResourceExW（FR_PRIVATE），不写注册表、不要管理员
    权限，进程退出即消失。别的平台、关掉（CRAWLER_BUNDLED_FONTS=0）或文件缺失时
    返回空列表，界面退回回退字体。
    """
    if os.environ.get("CRAWLER_BUNDLED_FONTS", "1").strip() == "0":
        return []
    if sys.platform != "win32":
        return []
    try:
        import ctypes

        add_font = ctypes.windll.gdi32.AddFontResourceExW  # type: ignore[attr-defined]
        add_font.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
        add_font.restype = ctypes.c_int
    except (AttributeError, OSError, ImportError):
        return []
    loaded: list[str] = []
    for family, filename in BUNDLED_FONTS.items():
        for folder in _bundled_font_dirs():
            path = folder / filename
            if not path.is_file():
                continue
            try:
                if add_font(str(path), 0x10, None) > 0:  # FR_PRIVATE
                    loaded.append(family)
                    _FONT_FAMILIES[family.lower()] = family
            except OSError:
                pass
            break
    return loaded


BUNDLED_LOADED = load_bundled_fonts()


def _pick_family(*candidates: str) -> str:
    """按优先级挑选已装字体；一个都没有就退回最后一个候选。"""
    for name in candidates:
        found = _FONT_FAMILIES.get(name.lower())
        if found:
            return found
    return candidates[-1]


def tracked(text: str, gap: str = "\u200a") -> str:
    """给全大写拉丁标识加一点字距，中文和空格保持原样。"""
    if not text:
        return text
    parts: list[str] = []
    word: list[str] = []

    def flush() -> None:
        if word:
            parts.append(gap.join(word))
            word.clear()

    for char in text:
        if char == " ":
            flush()
            parts.append("  ")
        else:
            word.append(char)
    flush()
    return "".join(parts)


FAMILY = _pick_family("Noto Sans SC", "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI")
FAMILY_MEDIUM = _pick_family("Noto Sans SC Medium", FAMILY)
FAMILY_LIGHT = _pick_family(
    "Noto Sans SC DemiLight", "Noto Sans SC Light", FAMILY,
)
SERIF = _pick_family("Noto Serif SC", "Noto Sans SC", "Microsoft YaHei UI", "Georgia")
SERIF_MEDIUM = _pick_family("Noto Serif SC Medium", "Noto Serif SC SemiBold", SERIF)
SERIF_LIGHT = _pick_family("Noto Serif SC Light", "Noto Serif SC ExtraLight", SERIF)
SERIF_LATIN = _pick_family(
    "Sitka Display", "Sitka Heading", "Georgia", "Palatino Linotype", "Times New Roman",
)
DIN = _pick_family("Segoe UI Variable Text", "Segoe UI", "Bahnschrift", "Tahoma")
DIN_BOLD = _pick_family(
    "Segoe UI Variable Text Semibold", "Segoe UI Variable Text Semibol",
    "Segoe UI", "Bahnschrift",
)
DISPLAY = _pick_family(
    "Sitka Display", "Segoe UI Variable Display", "Georgia", "Segoe UI",
)
KICKER = _pick_family(
    "Segoe UI Variable Small", "Segoe UI Variable Text", "Segoe UI", "Bahnschrift",
)
MONO = _pick_family("Cascadia Code", "Cascadia Mono", "Consolas", "Courier New")
HEITI = FAMILY                                    # 中文标题：粗黑体（配 bold）
TECH_WIDE = _pick_family("Michroma", "Bahnschrift", "Segoe UI Variable Display", "Segoe UI")
TECH = _pick_family("Chakra Petch SemiBold", "Bahnschrift", DIN_BOLD)


def _wide(size: int) -> list:
    """Michroma 很宽，字号按它给；回退字体比它窄，放大一点保持版面比例。"""
    return [TECH_WIDE, size if TECH_WIDE == "Michroma" else int(round(size * 1.3))]


# 字体粗细在进程启动时定稿（设置面板保存后提示重启生效）。
# Tk 只支持 normal / bold 两档，所以这里只做「常规 / 加粗」。
FONT_WEIGHT = os.environ.get("CRAWLER_FONT_WEIGHT", "normal").strip().lower()
BODY_WEIGHT = "bold" if FONT_WEIGHT == "bold" else "normal"


def _face(family: str, size: int, weight: str | None = None) -> tuple:
    """已是 Medium/Light 等独立字族时不再叠 bold，避免双倍加粗。"""
    lowered = family.lower()
    if any(token in lowered for token in (" medium", " semibold", " bold", " black")):
        return (family, size) if weight else (family, size)
    if weight:
        return (family, size, weight)
    return (family, size)


# 字号层级：衬线承担展示与章节，无衬线承担表单、表格和密排界面。
# 用 list 而不是 tuple：apply_theme 里用 Tk 的已装字族再精修时，已导入的引用会一起更新。
FONT = list(_face(FAMILY, 11, BODY_WEIGHT))
FONT_SMALL = list(_face(FAMILY, 10, BODY_WEIGHT))
FONT_CAPTION = list(_face(FAMILY_LIGHT, 10, BODY_WEIGHT if FAMILY_LIGHT == FAMILY else None))
FONT_BOLD = list(_face(FAMILY_MEDIUM, 11, "bold"))
FONT_HEADING = list(_face(FAMILY_MEDIUM, 10, "bold"))
FONT_SECTION = list(_face(HEITI, 14, "bold"))
FONT_TITLE = list(_face(HEITI, 30, "bold"))
FONT_SUBTITLE = list(_face(FAMILY, 12, BODY_WEIGHT))
FONT_BRAND = list(_face(HEITI, 18, "bold"))
FONT_NUMBER = _wide(20)
FONT_HERO_NUMBER = _wide(14)
FONT_DATA = [TECH, 12]
FONT_CODE = [DIN, 10]
FONT_KICKER = _wide(8)
FONT_MONO = [MONO, 11]
FONT_GIANT = _wide(44)
FONT_DISPLAY_LATIN = [SERIF_LATIN, 28, "italic"]
FONT_PAGE_TITLE = list(_face(HEITI, 24, "bold"))   # 页面标题带：粗黑体
FONT_METRIC = _wide(28)                    # 概览页三张状态卡的大号读数


def refine_fonts(root: tk.Misc) -> None:
    """用 Tk 的字族列表精修一次：注册表往往只写到家族名，不写 Medium / Cascadia。"""
    global FAMILY, FAMILY_MEDIUM, FAMILY_LIGHT
    global SERIF, SERIF_MEDIUM, SERIF_LIGHT, SERIF_LATIN
    global DIN, DIN_BOLD, DISPLAY, KICKER, MONO, HEITI, TECH_WIDE, TECH
    try:
        installed = {name.lower(): name for name in root.tk.call("font", "families")}
    except tk.TclError:
        return
    if not installed:
        return

    def pick(*candidates: str) -> str:
        for name in candidates:
            found = installed.get(name.lower())
            if found:
                return found
        return candidates[-1]

    FAMILY = pick("Noto Sans SC", "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI")
    FAMILY_MEDIUM = pick("Noto Sans SC Medium", FAMILY)
    FAMILY_LIGHT = pick("Noto Sans SC DemiLight", "Noto Sans SC Light", FAMILY)
    SERIF = pick("Noto Serif SC", "Noto Sans SC", "Microsoft YaHei UI", "Georgia")
    SERIF_MEDIUM = pick("Noto Serif SC Medium", "Noto Serif SC SemiBold", SERIF)
    SERIF_LIGHT = pick("Noto Serif SC Light", "Noto Serif SC ExtraLight", SERIF)
    SERIF_LATIN = pick(
        "Sitka Display", "Sitka Heading", "Georgia", "Palatino Linotype", "Times New Roman",
    )
    DIN = pick("Segoe UI Variable Text", "Segoe UI", "Bahnschrift", "Tahoma")
    DIN_BOLD = pick(
        "Segoe UI Variable Text Semibold", "Segoe UI Variable Text Semibol",
        "Segoe UI", "Bahnschrift",
    )
    DISPLAY = pick("Sitka Display", "Segoe UI Variable Display", "Georgia", "Segoe UI")
    KICKER = pick(
        "Segoe UI Variable Small", "Segoe UI Variable Text", "Segoe UI", "Bahnschrift",
    )
    MONO = pick("Cascadia Code", "Cascadia Mono", "Consolas", "Courier New")
    HEITI = FAMILY
    TECH_WIDE = pick("Michroma", "Bahnschrift", "Segoe UI Variable Display", "Segoe UI")
    TECH = pick("Chakra Petch SemiBold", "Bahnschrift", DIN_BOLD)
    FONT[:] = list(_face(FAMILY, 11, BODY_WEIGHT))
    FONT_SMALL[:] = list(_face(FAMILY, 10, BODY_WEIGHT))
    FONT_CAPTION[:] = list(
        _face(FAMILY_LIGHT, 10, BODY_WEIGHT if FAMILY_LIGHT == FAMILY else None)
    )
    FONT_BOLD[:] = list(_face(FAMILY_MEDIUM, 11, "bold"))
    FONT_HEADING[:] = list(_face(FAMILY_MEDIUM, 10, "bold"))
    FONT_SECTION[:] = list(_face(HEITI, 14, "bold"))
    FONT_TITLE[:] = list(_face(HEITI, 30, "bold"))
    FONT_SUBTITLE[:] = list(_face(FAMILY, 12, BODY_WEIGHT))
    FONT_BRAND[:] = list(_face(HEITI, 18, "bold"))
    FONT_NUMBER[:] = _wide(20)
    FONT_HERO_NUMBER[:] = _wide(14)
    FONT_DATA[:] = [TECH, 12]
    FONT_CODE[:] = [DIN, 10]
    FONT_KICKER[:] = _wide(8)
    FONT_MONO[:] = [MONO, 11]
    FONT_GIANT[:] = _wide(44)
    FONT_DISPLAY_LATIN[:] = [SERIF_LATIN, 28, "italic"]
    FONT_PAGE_TITLE[:] = list(_face(HEITI, 24, "bold"))
    FONT_METRIC[:] = _wide(28)

# ---------------------------------------------------------------------------
# 间距：统一走 4 的倍数
# ---------------------------------------------------------------------------

PAGE_X = 28             # 页面左右留白
PAGE_Y = 20             # 页面上下留白
GAP = 16                # 区块/卡片之间
CARD_X = 20             # 卡片内左右留白
CARD_Y = 18             # 卡片内上下留白
DIALOG_X = 16           # 子窗口外边距（统一原先 16/18 与 14/16 的混用）
DIALOG_Y = 16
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
    refine_fonts(root)
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(".", font=FONT, background=BG, foreground=TEXT)

    # 输入类控件：深底、发丝描边、聚焦时用信号黄描边。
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
            bordercolor=[("focus", ACCENT), ("hover", BORDER_HOVER)],
            lightcolor=[("focus", ACCENT)],
            darkcolor=[("focus", ACCENT)],
        )

    style.configure(
        "Error.TSpinbox",
        fieldbackground=ERROR_BG,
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

    # 勾选框：暗底方块，选中时整块点亮信号黄，像仪表面板上的指示灯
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
        rowheight=32,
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
        font=FONT_HEADING,
        padding=(10, 8),
    )
    style.map("Preview.Treeview.Heading", background=[("active", CARD_2)])

    # 纸面表格：配置页与历史记录用同一套墨色读数
    style.configure(
        "Paper.Treeview",
        background=LIGHT_BG,
        fieldbackground=LIGHT_BG,
        foreground=LIGHT_INK,
        rowheight=32,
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
        font=FONT_HEADING,
        padding=(10, 8),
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


def style_window(window: tk.Misc) -> None:
    """给任意窗口统一石墨底色和深色标题栏。

    窗口映射到屏幕时再刷一次标题栏：部分系统在首次创建时还没有
    完整 HWND，设置窗口已经用这个办法避免白边闪回。
    """
    try:
        window.configure(bg=BG)
    except tk.TclError:
        pass
    apply_dark_titlebar(window)

    def _on_map(_event: object = None) -> None:
        apply_dark_titlebar(window)

    try:
        window.bind("<Map>", _on_map, add="+")
    except tk.TclError:
        pass
