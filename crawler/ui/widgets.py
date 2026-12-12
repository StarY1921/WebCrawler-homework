"""可复用的界面小控件：卡片、纸面板、按钮、小节标题、顶部栏、阶段轨。

这些函数都只依赖 theme 里的颜色和字体，不持有业务状态，
所以拆出来以后界面装配代码能短一大截。
"""

from __future__ import annotations

import math
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from tkinter import font as tkfont
from typing import Callable, Optional

from .theme import (
    ACCENT,
    ACCENT_HOVER,
    ACTION,
    ACTION_DISABLED,
    ACTION_DISABLED_TEXT,
    ACTION_HOVER,
    ACTION_TEXT,
    BG,
    BORDER,
    BORDER_SOFT,
    BORDER_STRONG,
    CARD,
    CARD_2,
    CARD_HOVER,
    DIVIDER,
    ERROR,
    FAINT,
    FLAT_UI,
    FONT_DATA,
    FONT,
    FONT_BOLD,
    FONT_BRAND,
    FONT_CAPTION,
    FONT_CODE,
    FONT_KICKER,
    FONT_SECTION,
    FONT_SMALL,
    tracked,
    PRESS_BG,
    HEADER,
    HEADER_SUB,
    LIGHT_BG,
    LIGHT_INK,
    LIGHT_LINE,
    MUTED,
    OK,
    RADIUS,
    TEXT,
    THEME_VARIANT,
    WARN,
)
from . import effects
from .fx import bind_hover
from .motion import DUR, Tween, color as lerp_color


def surface_of(parent: tk.Misc) -> str:
    """取父容器的底色，让扁平按钮「透明」地贴在卡片或页面上。"""
    try:
        return str(parent.cget("background"))
    except tk.TclError:
        return BG


def rounded_rect(
    canvas: tk.Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    **kwargs,
) -> int:
    """画一个圆角矩形；radius=0 时退回普通矩形，保持工业主题的直角。"""
    r = max(0.0, min(float(radius), (x2 - x1) / 2, (y2 - y1) / 2))
    if "fill" not in kwargs and "outline" in kwargs:
        # create_polygon 不写 fill 时默认是黑色，描边按钮必须显式留空
        kwargs["fill"] = ""
    if r <= 0:
        return canvas.create_rectangle(x1, y1, x2, y2, **kwargs)

    points: list[float] = []
    corners = (
        (x1 + r, y1 + r, 180.0),
        (x2 - r, y1 + r, 270.0),
        (x2 - r, y2 - r, 0.0),
        (x1 + r, y2 - r, 90.0),
    )
    for cx, cy, start in corners:
        for step in range(0, 91, 10):
            angle = math.radians(start + step)
            points.extend((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return canvas.create_polygon(points, smooth=False, **kwargs)


def card(parent: tk.Misc, *, interactive: bool = False) -> tk.Frame:
    """工业面板：1px 发丝描边 + 切角 + 左下/右下角括号。

    面板本身不再铺信号色；左上角只留一条 26px 的灰色定位线。
    信号黄留给真正有状态的地方（主按钮、当前页签、运行中、选中）。
    只有 ``interactive=True`` 的卡片才响应悬停/按下，避免静态面板
    给出“点一下会打开什么”的错误暗示。

    浅色 paper 主题下改成干净的白色卡片：去切角、去角括号，
    只用 1px 描边和悬停提亮，接近网页里的 panel。
    """
    if FLAT_UI:
        page_bg = surface_of(parent)
        size = max(6, RADIUS)
        frame = tk.Frame(
            parent, bg=CARD, highlightbackground=BORDER,
            highlightthickness=1, bd=0,
        )
        corners: list[tuple[tk.Canvas, tuple[int, int, int, int]]] = []

        def add_corner(relx: float, rely: float, anchor: str, box: tuple[int, int, int, int]) -> None:
            canvas = tk.Canvas(
                frame, width=size, height=size, bg=page_bg,
                highlightthickness=0, bd=0,
            )
            canvas.place(relx=relx, rely=rely, anchor=anchor, bordermode="outside")
            corners.append((canvas, box))

        # 四个角各裁掉一个正方形，再补回四分之一圆，得到真正的圆角卡片
        add_corner(0.0, 0.0, "nw", (0, 0, size * 2, size * 2))
        add_corner(1.0, 0.0, "ne", (-size, 0, size, size * 2))
        add_corner(1.0, 1.0, "se", (-size, -size, size, size))
        add_corner(0.0, 1.0, "sw", (0, -size, size * 2, size))

        state = {"border": BORDER}

        def paint(border: str) -> None:
            if not frame.winfo_exists():
                return
            state["border"] = border
            frame.configure(highlightbackground=border)
            for canvas, box in corners:
                canvas.delete("all")
                start = {
                    (0, 0, size * 2, size * 2): 180,
                    (-size, 0, size, size * 2): 90,
                    (-size, -size, size, size): 0,
                    (0, -size, size * 2, size): 270,
                }[box]
                canvas.create_arc(
                    *box, start=start, extent=-90, style="pieslice",
                    fill=CARD, outline="",
                )
                canvas.create_arc(
                    *box, start=start, extent=-90, style="arc",
                    outline=border, width=1,
                )

        paint(BORDER)
        # 角块要在内容创建完成后再置顶，否则会被卡片里的 Frame 盖住
        def lift_corners(_event):
            for canvas, _box in corners:
                canvas.tk.call("raise", canvas._w)

        frame.bind("<Map>", lift_corners, add="+")
        frame.play_in = lambda: None  # type: ignore[attr-defined]

        def reveal() -> None:
            paint(BORDER_STRONG)
            frame.after(280, lambda: paint(BORDER))

        frame.reveal = reveal  # type: ignore[attr-defined]
        frame.set_border = paint  # type: ignore[attr-defined]
        if interactive:
            bind_hover(
                frame,
                lambda: paint(BORDER_STRONG),
                lambda: paint(BORDER),
            )
        return frame

    frame = tk.Frame(
        parent, bg=CARD, highlightbackground=BORDER_SOFT, highlightthickness=1, bd=0
    )
    rule = tk.Frame(frame, bg=BORDER_STRONG, height=2, width=26, bd=0)
    rule.place(x=0, y=0)

    # 右上角切角：用一小块画布把角「切」掉，形成平面几何的开口
    cut = tk.Canvas(frame, width=18, height=18, bg=CARD, highlightthickness=0, bd=0)
    cut.place(relx=1.0, y=0, anchor="ne")
    cut.create_polygon(0, 0, 18, 0, 18, 18, fill=surface_of(parent), outline="")
    cut.create_line(0, 0, 18, 18, fill=BORDER_SOFT)

    # 左下 / 右下角括号：交互卡片悬停时提亮，静态面板保持灰
    corners = []
    for relx, rely, anchor in ((0.0, 1.0, "sw"), (1.0, 1.0, "se")):
        canvas = tk.Canvas(
            frame, width=14, height=14, bg=CARD, highlightthickness=0, bd=0
        )
        canvas.place(relx=relx, rely=rely, anchor=anchor, bordermode="outside")
        corners.append((canvas, relx))
    _paint_corners(corners, BORDER_STRONG)

    state = {"job": None, "hover": False}

    def paint(border: str, rule_color: str, width: int, corner: str) -> None:
        try:
            frame.configure(highlightbackground=border)
            rule.configure(bg=rule_color)
            rule.place_configure(width=width)
            _paint_corners(corners, corner)
        except tk.TclError:
            pass

    def restore() -> None:
        paint(
            BORDER_STRONG if state["hover"] else BORDER_SOFT,
            TEXT if state["hover"] else BORDER_STRONG,
            52 if state["hover"] else 26,
            TEXT if state["hover"] else BORDER_STRONG,
        )

    def reveal() -> None:
        """视图切换后的短暂提亮：只闪一次细线，不做扫光。"""
        if not frame.winfo_exists():
            return
        paint(BORDER_STRONG, TEXT, 52, TEXT)
        if state["job"] is not None:
            try:
                frame.after_cancel(state["job"])
            except tk.TclError:
                pass
        state["job"] = frame.after(220, lambda: (state.update(job=None), restore()))

    frame.play_in = lambda: None   # type: ignore[attr-defined]
    frame.reveal = reveal          # type: ignore[attr-defined]

    if interactive:
        def enter() -> None:
            if not frame.winfo_exists():
                return
            state["hover"] = True
            restore()

        def leave() -> None:
            if not frame.winfo_exists():
                return
            state["hover"] = False
            restore()

        def press() -> None:
            if not frame.winfo_exists():
                return
            paint(TEXT, TEXT, 78, TEXT)

        def release() -> None:
            if not frame.winfo_exists():
                return
            restore()

        bind_hover(frame, enter, leave)
        _bind_card_press(frame, press, release)
        frame.press_card = press     # type: ignore[attr-defined]

    return frame


def _paint_corners(
    corners: list[tuple[tk.Canvas, float]], color: str
) -> None:
    for canvas, relx in corners:
        canvas.delete("all")
        w = int(canvas["width"])
        h = int(canvas["height"])
        if relx < 0.5:
            canvas.create_line(0, h - 9, 0, h, 9, h, fill=color, width=2)
        else:
            canvas.create_line(w - 9, h, w, h, w, h - 9, fill=color, width=2)


_CARD_INTERACTIVE = (
    tk.Entry,
    tk.Text,
    tk.Listbox,
    tk.Button,
    tk.Scrollbar,
    ttk.Entry,
    ttk.Combobox,
    ttk.Spinbox,
    ttk.Treeview,
    ttk.Scrollbar,
    ttk.Button,
    ttk.Checkbutton,
)


def _bind_card_press(
    widget: tk.Misc, on_press: Callable[[], None], on_release: Callable[[], None]
) -> None:
    """把按下/松开反馈绑到卡片背景和装饰子控件，真正的输入控件保持原行为。"""
    if isinstance(widget, FxButton) or isinstance(widget, _CARD_INTERACTIVE):
        return

    def press(_event: tk.Event) -> None:
        on_press()

    def release(_event: tk.Event) -> None:
        on_release()

    widget.bind("<ButtonPress-1>", press, add="+")
    widget.bind("<ButtonRelease-1>", release, add="+")
    for child in widget.winfo_children():
        _bind_card_press(child, on_press, on_release)


def section_label(parent: tk.Misc, text: str, code: str = "") -> tk.Frame:
    """面板与对话框共用同一组标题、强调线和辅助文字。"""
    bg = surface_of(parent)
    box = tk.Frame(parent, bg=bg)
    tk.Frame(box, bg=ACCENT, width=3, height=15).pack(side="left", padx=(0, 10))
    tk.Label(box, text=text, font=FONT_SECTION, fg=TEXT, bg=bg).pack(side="left")
    if code:
        tk.Label(
            box, text=tracked(code), font=FONT_KICKER, fg=FAINT, bg=bg,
        ).pack(side="left", padx=(10, 0), pady=(4, 0))
    return box


class Choice(tk.Label):
    """可用键盘操作的分段选项，焦点与选中状态相互独立。"""

    def __init__(self, parent, title, action, **kwargs):
        self._bg = surface_of(parent)
        super().__init__(parent, text=title, font=FONT_SMALL, anchor="w", cursor="hand2",
                         takefocus=True, bd=0, highlightthickness=1, highlightcolor=ACCENT,
                         padx=10, pady=6, **kwargs)
        self.active = False
        self.select(False)
        self.bind("<Enter>", lambda _: self.select(self.active, hover=True))
        self.bind("<Leave>", lambda _: self.select(self.active))
        for event in ("<Button-1>", "<Return>", "<space>"):
            self.bind(event, lambda _: action())

    def select(self, active, *, hover=False):
        self.active = active
        bg = CARD_2 if active or hover else self._bg
        self.configure(bg=bg, fg=ACCENT if active else TEXT if hover else MUTED,
                       highlightbackground=BORDER if active else bg)


class FxButton(tk.Canvas):
    """画布按钮：悬停提亮并轻微生长，按下下沉，松开时主按钮扫光、次按钮扩散。

    尺寸在创建时按文字测量好，动画只改内部绘制，不触发布局重排。
    """

    _STYLES = {
        "link": {
            "fill": None, "fg": MUTED, "hover_fg": TEXT,
            "hover_fill": CARD_2, "border": None, "hover_border": None,
            "padx": 6, "pady": 5, "font": FONT_SMALL,
        },
        "ghost": {
            "fill": None, "fg": MUTED, "hover_fg": TEXT,
            "hover_fill": CARD_2, "border": None, "hover_border": None,
            "padx": 8, "pady": 5, "font": FONT_SMALL,
        },
        "primary": {
            "fill": ACTION, "fg": ACTION_TEXT, "hover_fg": ACTION_TEXT,
            "hover_fill": ACTION_HOVER, "border": None, "hover_border": None,
            "padx": 22, "pady": 8, "font": FONT_BOLD,
        },
        "secondary": {
            "fill": CARD, "fg": TEXT, "hover_fg": TEXT,
            "hover_fill": CARD_2, "border": BORDER_STRONG, "hover_border": TEXT,
            "padx": 16, "pady": 8, "font": FONT,
        },
        "soft": {
            "fill": CARD_2, "fg": MUTED, "hover_fg": TEXT,
            "hover_fill": CARD_HOVER, "border": BORDER, "hover_border": BORDER_STRONG,
            "padx": 14, "pady": 6, "font": FONT_SMALL,
        },
        "ink": {
            "fill": None, "fg": LIGHT_INK, "hover_fg": LIGHT_INK,
            "hover_fill": LIGHT_LINE, "border": None, "hover_border": None,
            "padx": 6, "pady": 5, "font": FONT_SMALL,
        },
    }

    def __init__(
        self,
        master: tk.Misc,
        text: str,
        command: Optional[Callable[[], None]] = None,
        *,
        variant: str = "link",
    ) -> None:
        style = dict(self._STYLES[variant])
        self._style = style
        self._variant = variant
        self._surface = surface_of(master)
        self._text = text
        self._command = command
        self._enabled = True
        self._focus = False
        self._font_tuple = style["font"]
        self._font = tkfont.Font(root=master, font=self._font_tuple)
        self._btn_w = self._font.measure(text) + style["padx"] * 2
        self._btn_h = self._font.metrics("linespace") + style["pady"] * 2 + 2

        super().__init__(
            master,
            width=self._btn_w,
            height=self._btn_h,
            bg=self._surface,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self._btn_hover = 0.0
        self._press = 0.0
        self._ripple = -1.0
        self._btn_hover_tween: Optional[Tween] = None
        self._press_tween: Optional[Tween] = None
        self._ripple_tween: Optional[Tween] = None

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<space>", lambda _e: self._activate())
        self.bind("<Return>", lambda _e: self._activate())
        self._paint()

    # ----- 兼容 tk.Button 的常用接口 -----

    def configure(self, cnf: Optional[dict] = None, **kwargs: object) -> None:
        text = kwargs.pop("text", None)
        state = kwargs.pop("state", None)
        kwargs.pop("bg", None)   # 颜色由变体控制，这里只做兼容
        kwargs.pop("fg", None)
        if text is not None:
            self._text = str(text)
            self._resize()
        if state is not None:
            self._enabled = str(state) != "disabled"
            if not self._enabled:
                self._btn_hover = 0.0
                self._press = 0.0
            self.configure(cursor="hand2" if self._enabled else "")
        if cnf or kwargs:
            super().configure(cnf, **kwargs)
        self._paint()

    config = configure  # noqa: N815

    def _resize(self) -> None:
        self._btn_w = self._font.measure(self._text) + self._style["padx"] * 2
        self._btn_h = self._font.metrics("linespace") + self._style["pady"] * 2 + 2
        super().configure(width=self._btn_w, height=self._btn_h)

    def _corner_radius(self) -> int:
        """主/次按钮走胶囊，链接与文字按钮保持轻微圆角。"""
        if self._variant in ("primary", "secondary", "soft"):
            return max(RADIUS, self._btn_h // 2)
        return RADIUS

    # ----- 交互 -----

    def _on_enter(self, _event: tk.Event) -> None:
        if not self._enabled:
            return
        self._animate_hover(1.0)

    def _on_leave(self, _event: tk.Event) -> None:
        if self._enabled:
            self._press = 0.0
        self._animate_hover(0.0)

    def _on_focus_in(self, _event: tk.Event) -> None:
        self._focus = True
        self._paint()

    def _on_focus_out(self, _event: tk.Event) -> None:
        self._focus = False
        self._paint()

    def _on_press(self, _event: tk.Event) -> None:
        if not self._enabled:
            return
        self._animate_press(1.0)

    def _on_release(self, event: tk.Event) -> None:
        if not self._enabled:
            return
        self._animate_press(0.0)
        inside = 0 <= event.x < self._btn_w and 0 <= event.y < self._btn_h
        if inside:
            self._start_ripple()
            if self._command is not None:
                self._command()

    def _activate(self) -> None:
        if not self._enabled:
            return
        self._start_ripple()
        if self._command is not None:
            self._command()

    def _animate_hover(self, target: float) -> None:
        if self._btn_hover_tween is not None:
            self._btn_hover_tween.cancel()
        if not effects.enabled():
            self._btn_hover = target
            self._paint()
            return
        start = self._btn_hover

        def frame(t: float) -> None:
            self._btn_hover = start + (target - start) * t
            self._paint()

        self._btn_hover_tween = Tween(self, DUR["hover"], frame)
        self._btn_hover_tween.start()

    def _animate_press(self, target: float) -> None:
        if self._press_tween is not None:
            self._press_tween.cancel()
        if not effects.enabled():
            self._press = target
            self._paint()
            return
        start = self._press

        def frame(t: float) -> None:
            self._press = start + (target - start) * t
            self._paint()

        self._press_tween = Tween(self, DUR["press"], frame)
        self._press_tween.start()

    def _start_ripple(self) -> None:
        if not effects.enabled():
            return
        if self._ripple_tween is not None:
            self._ripple_tween.cancel()
        self._ripple = 0.0

        def frame(t: float) -> None:
            self._ripple = t
            self._paint()

        def done() -> None:
            self._ripple = -1.0
            self._paint()

        self._ripple_tween = Tween(
            self, DUR["icon"], frame, on_done=done
        )
        self._ripple_tween.start()

    # ----- 绘制 -----

    def _paint(self) -> None:
        if not self.winfo_exists():
            return
        style = self._style
        w, h = self._btn_w, self._btn_h
        radius = self._corner_radius()
        self.delete("all")

        hover = self._btn_hover if self._enabled else 0.0
        press = self._press if self._enabled else 0.0
        disabled = not self._enabled
        inset = max(0, min(3, int(round(2 - 2 * hover + 2 * press))))
        press_dy = int(round(2 * press))

        fill = style["fill"]
        fill_color = fill
        if fill is not None:
            if style["hover_fill"]:
                fill_color = lerp_color(fill, style["hover_fill"], hover)
            if press > 0:
                fill_color = lerp_color(fill_color, BG, 0.16 * press)
            if disabled:
                if self._variant == "primary":
                    fill_color = ACTION_DISABLED
                elif self._variant in ("secondary", "soft"):
                    # 次级按钮禁用时退回卡片底色，不再像可点击的实体按钮
                    fill_color = CARD
            radius = self._corner_radius()
            rounded_rect(
                self,
                inset, inset + press_dy, w - inset, h - inset + press_dy,
                radius, fill=fill_color, outline="",
            )
            if self._variant == "primary" and not disabled:
                # 顶部一条极淡的高光，保持胶囊的体积感
                shine = lerp_color(fill_color, "#FFFFFF", 0.16 + 0.10 * hover)
                self.create_line(
                    inset + 10, inset + 1 + press_dy, w - inset - 10,
                    inset + 1 + press_dy, fill=shine,
                )
                if 0 < self._ripple < 1:
                    # 在胶囊两端圆心之间扫过，先绘高光再绘文字，不覆盖标签。
                    travel = w - 2 * radius
                    span = min(10, travel / 5)
                    if span > 1:
                        x = radius + (travel - 2 * span) * self._ripple
                        top, bottom = inset + press_dy + 1, h - inset + press_dy - 1
                        strength = math.sin(math.pi * self._ripple)
                        self.create_polygon(
                            x, bottom, x + span, top, x + 2 * span, top, x + span, bottom,
                            fill=lerp_color(fill_color, "#FFFFFF", .66 * strength), tags="sweep",
                        )
        elif style["hover_fill"] and hover > 0:
            tone = lerp_color(self._surface, style["hover_fill"], hover)
            rounded_rect(
                self, 0, 0, w, h, radius, fill=tone, outline="",
            )

        border = style["border"]
        if border:
            border_color = lerp_color(border, style["hover_border"] or border, hover)
            if disabled:
                border_color = BORDER
            if disabled and self._variant in ("secondary", "soft"):
                # 虚线边框是「当前不可用」最直接的视觉信号
                rounded_rect(
                    self, 1, 1, w - 1, h - 1, radius,
                    outline=border_color, dash=(2, 3),
                )
            else:
                rounded_rect(
                    self, 1, 1, w - 1, h - 1, radius, outline=border_color,
                )

        # 只有主操作保留亮黄反馈；普通按钮用纸白描边，避免满屏闪光
        if self._variant == "primary":
            signal, signal_hot = ACCENT, ACCENT_HOVER
        elif self._variant == "ink":
            signal, signal_hot = LIGHT_INK, LIGHT_INK
        else:
            signal, signal_hot = TEXT, TEXT

        if hover > 0.02 and self._variant == "primary":
            ring = lerp_color(signal, signal_hot, 0.35 + 0.4 * press)
            rounded_rect(
                self, 1, 1, w - 2, h - 2, radius, outline=ring, width=1,
            )

        fg = style["fg"]
        if not self._enabled:
            fg = ACTION_DISABLED_TEXT if self._variant == "primary" else FAINT
        else:
            fg = lerp_color(fg, style["hover_fg"], hover)
        self.create_text(
            w // 2, h // 2 + press_dy, text=self._text,
            font=self._font_tuple, fill=fg, anchor="center",
        )

        if self._variant == "link" and hover > 0.02:
            line_w = max(4, int(self._font.measure(self._text) * hover))
            self.create_line(
                w // 2 - line_w // 2, h - 3 + press_dy,
                w // 2 + line_w // 2, h - 3 + press_dy,
                fill=signal_hot, width=2,
            )

        if self._variant != "primary" and 0 <= self._ripple <= 1:
            # 从按钮中心向外扩散的双圈光环，松开时能给到明确的点击确认
            r = self._ripple
            half = min(w, h) / 2
            pad1 = int(round(max(0, half * (1 - r))))
            pad2 = min(int(half) - 1, pad1 + 4)
            ripple_radius = max(2, int(radius * (1 - r))) if FLAT_UI else 0
            rounded_rect(
                self, pad1, pad1, w - pad1, h - pad1, ripple_radius,
                outline=lerp_color(signal_hot, self._surface, r),
                width=2,
            )
            rounded_rect(
                self, pad2, pad2, w - pad2, h - pad2,
                max(2, ripple_radius - 1),
                outline=lerp_color(signal, self._surface, min(1.0, r + 0.10)),
            )

        if self._focus:
            rounded_rect(
                self, 0, 0, w - 1, h - 1, radius,
                outline=ACCENT if self._variant != "ink" else LIGHT_INK,
                width=1,
            )


def link_button(
    parent: tk.Misc, text: str, command: Callable[[], None]
) -> FxButton:
    """强调色文字按钮，用于「轻量但重要」的操作。"""
    return FxButton(parent, text, command, variant="link")


def ghost_button(
    parent: tk.Misc, text: str, command: Callable[[], None]
) -> FxButton:
    """弱化的灰色文字按钮，用于清空 / 复制这类辅助操作。"""
    return FxButton(parent, text, command, variant="ghost")


def primary_button(
    parent: tk.Misc, text: str, command: Callable[[], None]
) -> FxButton:
    """整屏只应该有一个的主操作按钮：冷白指令键。"""
    return FxButton(parent, text, command, variant="primary")


def secondary_button(
    parent: tk.Misc, text: str, command: Callable[[], None]
) -> FxButton:
    """深底 + 发丝描边的次级按钮，悬停时描边提亮。"""
    return FxButton(parent, text, command, variant="secondary")


def soft_button(
    parent: tk.Misc, text: str, command: Callable[[], None]
) -> FxButton:
    """黄色暗底按钮：重要，但不和主操作抢注意力。"""
    return FxButton(parent, text, command, variant="soft")


def ink_button(
    parent: tk.Misc, text: str, command: Callable[[], None]
) -> FxButton:
    """浅色纸面板上的文字按钮：深墨色文字，悬停转为浅灰底。"""
    return FxButton(parent, text, command, variant="ink")


def scrollbar(
    parent: tk.Misc, command: Callable[..., None], orient: str = "vertical"
) -> ttk.Scrollbar:
    """深色细滚动条。必须是 ttk：经典 tk 滚动条在 Windows 上会被画成白色。"""
    name = "Vertical" if orient == "vertical" else "Horizontal"
    return ttk.Scrollbar(
        parent, orient=orient, command=command, style=f"Dark.{name}.TScrollbar"
    )


def paper_scrollbar(
    parent: tk.Misc, command: Callable[..., None], orient: str = "vertical"
) -> ttk.Scrollbar:
    """纸面滚动条：墨色滑块，避免深色控件在浅色档案页上突兀。"""
    name = "Vertical" if orient == "vertical" else "Horizontal"
    return ttk.Scrollbar(
        parent, orient=orient, command=command, style=f"Paper.{name}.TScrollbar"
    )


def paper_panel(parent: tk.Misc) -> tk.Frame:
    """浅色档案面板：发丝描边 + 顶部一条墨线，作为「已记录」的材料。"""
    frame = tk.Frame(
        parent, bg=LIGHT_BG, highlightbackground=LIGHT_LINE,
        highlightthickness=1, bd=0,
    )
    tk.Frame(frame, bg=LIGHT_INK, height=2).pack(fill="x")
    return frame


def hairline(parent: tk.Misc, color: str = DIVIDER) -> tk.Frame:
    """1px 分隔线：默认比面板边界更克制，避免卡片内部被切碎。"""
    return tk.Frame(parent, bg=color, height=1)


def shorten_path(text: str, limit: int = 74) -> str:
    return text if len(text) <= limit else "…" + text[-(limit - 1):]


class AppHeader(tk.Frame):
    """顶部栏：品牌块 + 当前所在分区 + 时间 / 系统状态。

    导航只保留左侧竖直索引栏一套入口；这里不再重复四个页签，
    只显示当前分区名，切换时由 ``set_active`` 更新，减少两套入口的歧义。
    """

    HEIGHT = 64
    SECTIONS = {
        # 第二项原先是两位编号；左侧导航已不带编号，这里一并去掉，
        # 分区编号不再出现在界面上（快捷键见 Ctrl+K / ? 帮助）。
        "collect": ("采集", ""),
        "flow": ("流水线", ""),
        "site": ("站点", ""),
        "log": ("日志", ""),
        "result": ("结果", ""),
    }

    def __init__(
        self,
        master: tk.Misc,
        base_dir: Path,
        bundled_dir: Optional[Path],
        version: str,
    ) -> None:
        super().__init__(master, bg=HEADER, height=self.HEIGHT)
        self.pack_propagate(False)
        self._clock_job: Optional[str] = None

        self.hatch = tk.Canvas(self, bg=HEADER, highlightthickness=0, bd=0)
        self.hatch.place(x=0, y=0, relwidth=1.0, relheight=1.0)
        self.hatch.bind("<Configure>", lambda _e: self._draw_hatch())

        brand = tk.Frame(self, bg=HEADER)
        brand.pack(side="left", padx=(18, 0))
        mark = tk.Canvas(
            brand, width=30, height=30, bg=HEADER,
            highlightthickness=1, highlightbackground=BORDER, bd=0,
        )
        mark.pack(side="left", padx=(0, 12))
        self._draw_mark(mark)
        texts = tk.Frame(brand, bg=HEADER)
        texts.pack(side="left")
        tk.Label(
            texts, text="LOCAL NODE 01", font=FONT_KICKER, fg=FAINT, bg=HEADER
        ).pack(anchor="w")
        tk.Label(
            texts, text="网页爬虫", font=FONT_BRAND, fg=TEXT, bg=HEADER
        ).pack(anchor="w", pady=(1, 0))

        right = tk.Frame(self, bg=HEADER)
        right.pack(side="right", padx=(0, 16))

        self.clock_var = tk.StringVar(value="")
        tk.Label(
            right, textvariable=self.clock_var, font=FONT_KICKER, fg=MUTED, bg=HEADER
        ).pack(side="right", padx=(10, 0))

        tk.Label(
            right, text=f"v{version}", font=FONT_KICKER, fg=HEADER_SUB,
            bg=HEADER, padx=8, pady=3,
        ).pack(side="right", padx=(10, 0))
        self._build_telemetry(right)

        # 当前分区：只做定位提示，不再提供第二套可点击的页签
        section = tk.Frame(self, bg=HEADER)
        section.pack(side="left", padx=(36, 0), pady=(16, 0))
        tk.Frame(section, bg=DIVIDER, width=1, height=20).pack(side="left")
        self._section_name = tk.Label(
            section, text="采集", font=FONT_SECTION, fg=TEXT, bg=HEADER,
        )
        self._section_name.pack(side="left", padx=(12, 0))
        self._section_code = tk.Label(
            section, text="", font=FONT_KICKER, fg=FAINT, bg=HEADER,
        )
        self._section_var = tk.StringVar(value="采集")
        self._section_label = self._section_name

        self._tick()

    def set_active(self, key: str) -> None:
        label, code = self.SECTIONS.get(key, ("采集", ""))
        self._section_var.set(f"{label} · {code}" if code else label)
        try:
            self._section_name.configure(text=label)
            self._section_code.configure(text=code)
        except tk.TclError:
            pass

    def _tick(self) -> None:
        from datetime import datetime

        self.clock_var.set(datetime.now().strftime("%Y-%m-%d · %H:%M"))
        self._clock_job = self.after(30000, self._tick)

    def _draw_mark(self, canvas: tk.Canvas) -> None:
        """沿用启动图的三条斜切标记。"""
        for i in range(3):
            x = 2 + i * 7
            canvas.create_polygon(x, 22, x + 6, 8, x + 11, 8, x + 5, 22,
                                  fill=ACCENT if i == 0 else TEXT, outline="")

    def _build_telemetry(self, parent: tk.Misc) -> None:
        """顶栏右侧的实时状态：连接状态 + 已抓页数 / 写入条数。"""
        self.telemetry_var = tk.StringVar(value="IDLE · 0 页 · 0 条")
        self._telemetry_label = tk.Label(
            parent, textvariable=self.telemetry_var, font=FONT_CAPTION,
            fg=MUTED, bg=HEADER,
        )
        self._telemetry_label.pack(side="right", padx=(10, 0))

        self._net_canvas = tk.Canvas(
            parent, width=16, height=14, bg=HEADER, highlightthickness=0, bd=0
        )
        self._net_canvas.pack(side="right", padx=(10, 0))
        self._net_color = MUTED
        self._draw_net()
        self.set_telemetry(False, False, 0, 0)

    def _draw_net(self) -> None:
        net = self._net_canvas
        net.delete("all")
        color = self._net_color
        for radius in (3, 6, 9):
            net.create_arc(
                8 - radius, 13 - radius, 8 + radius, 13 + radius,
                start=35, extent=110, style="arc", outline=color, width=1,
            )
        net.create_oval(7.2, 12.2, 8.8, 13.8, fill=color, outline="")

    def set_telemetry(
        self,
        running: bool,
        error: bool,
        pages: object = 0,
        items: object = 0,
    ) -> None:
        """运行中用亮黄、出错用红色、空闲保持灰色；数字直接来自实时统计。"""
        color = ERROR if error else (ACCENT if running else MUTED)
        self._net_color = color
        self._draw_net()
        state = "ERR" if error else ("RUN" if running else "IDLE")
        self.telemetry_var.set(f"{state} · {pages} 页 · {items} 条")
        self._telemetry_label.configure(fg=ACCENT if running and not error else color)

    def _draw_hatch(self) -> None:
        """按当前尺寸重画斜纹；窗口缩放时只重画这一层，开销很小。"""
        canvas = self.hatch
        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width <= 1 or height <= 1:
            return
        canvas.delete("all")
        # 顶栏保持干净的夜空，不再铺斜纹
        canvas.create_rectangle(0, 0, width, height, fill=HEADER, outline="")


_RAIL_ITEMS = (
    ("collect", "采集", "grid"),
    ("flow", "流水线", "nodes"),
    ("site", "站点", "layers"),
    ("log", "日志", "terminal"),
    ("result", "结果", "table"),
    ("guide", "原理", "book"),
    ("settings", "设置", "sliders"),
)


def _paint_icon(canvas: tk.Canvas, kind: str, color: str) -> None:
    """20px 网格、1.6px 描边、四周留 2.5px：导航图标用同一套几何规则。"""
    canvas.delete("all")
    pen = 1.6
    if kind == "grid":
        for x in (3.5, 11.0):
            for y in (3.5, 11.0):
                canvas.create_rectangle(
                    x, y, x + 5.5, y + 5.5, outline=color, width=pen
                )
    elif kind == "nodes":
        # 流水线：三个节点用折线串起来
        canvas.create_rectangle(2.5, 3.0, 8.0, 8.5, outline=color, width=pen)
        canvas.create_rectangle(12.0, 11.5, 17.5, 17.0, outline=color, width=pen)
        canvas.create_line(8.0, 5.75, 14.75, 5.75, 14.75, 11.5, fill=color, width=pen)
        canvas.create_line(5.25, 8.5, 5.25, 14.25, 12.0, 14.25, fill=color, width=pen)
    elif kind == "layers":
        canvas.create_polygon(
            10, 2.5, 17.5, 6.5, 10, 10.5, 2.5, 6.5,
            outline=color, fill="", width=pen,
        )
        canvas.create_line(2.5, 10, 10, 14, 17.5, 10, fill=color, width=pen)
        canvas.create_line(2.5, 13.5, 10, 17.5, 17.5, 13.5, fill=color, width=pen)
    elif kind == "terminal":
        canvas.create_rectangle(
            2.5, 3.5, 17.5, 16.5, outline=color, width=pen
        )
        canvas.create_line(5, 7, 8, 9, 5, 11, fill=color, width=pen)
        canvas.create_line(10.5, 12, 14.5, 12, fill=color, width=pen)
    elif kind == "table":
        canvas.create_rectangle(
            2.5, 3.5, 17.5, 16.5, outline=color, width=pen
        )
        canvas.create_line(2.5, 7.5, 17.5, 7.5, fill=color, width=pen)
        canvas.create_line(7.5, 7.5, 7.5, 16.5, fill=color, width=pen)
        canvas.create_line(12.5, 7.5, 12.5, 16.5, fill=color, width=pen)
    elif kind == "book":
        canvas.create_rectangle(
            2.5, 3.5, 17.5, 16.5, outline=color, width=pen
        )
        canvas.create_line(10, 3.5, 10, 16.5, fill=color, width=pen)
        canvas.create_line(5, 7, 8, 7, fill=color, width=pen)
        canvas.create_line(12, 7, 15, 7, fill=color, width=pen)
        canvas.create_line(5, 11, 8, 11, fill=color, width=pen)
        canvas.create_line(12, 11, 15, 11, fill=color, width=pen)
    else:  # sliders
        canvas.create_line(3, 6, 17, 6, fill=color, width=pen)
        canvas.create_oval(6.5, 3.5, 10.5, 8.5, outline=color, width=pen)
        canvas.create_line(3, 14, 17, 14, fill=color, width=pen)
        canvas.create_oval(10.5, 11.5, 14.5, 16.5, outline=color, width=pen)


class NavRail(tk.Frame):
    """左侧竖直导航：线性图标 + 中文名 + 当前项指示，保持克制。

    默认主题用整块亮黄标出当前位置，冷钢灰保留窄色条；
    编号不再上屏（快捷键帮助里仍有 Ctrl+1–5），设置项沉到栏底。
    """

    WIDTH = 84

    def __init__(
        self, master: tk.Misc, on_select: Optional[Callable[[str], None]] = None
    ) -> None:
        super().__init__(master, bg=HEADER, width=self.WIDTH)
        self.pack_propagate(False)
        self._on_select = on_select
        self._items: dict[str, tuple[tk.Canvas, str, tk.Label, tk.Label, tk.Frame]] = {}
        self._holders: dict[str, tk.Frame] = {}
        self._active = "collect"
        self._hover = ""

        tk.Frame(self, bg=BORDER, width=1).pack(side="right", fill="y")

        for index, (key, label, kind) in enumerate(_RAIL_ITEMS):
            holder = tk.Frame(
                self, bg=HEADER, height=64, takefocus=1,
                highlightthickness=1, highlightbackground=HEADER,
            )
            holder.pack(
                side="bottom" if key == "settings" else "top",
                fill="x", padx=(4, 4), pady=(2, 2),
            )
            if key == "settings":
                tk.Frame(self, bg=BORDER, height=1).pack(
                    side="bottom", fill="x", padx=(10, 12), pady=(0, 8)
                )
            holder.pack_propagate(False)
            accent = tk.Frame(holder, bg=HEADER, width=3)
            accent.pack(side="left", fill="y")
            icon = tk.Canvas(
                holder, width=20, height=20, bg=HEADER, highlightthickness=0, bd=0
            )
            icon.place(relx=0.5, y=13, anchor="n")
            # 编号标签保留给绘制逻辑统一着色，但不再摆上屏，导航更安静
            code = tk.Label(
                holder, text=f"{index + 1:02d}", font=FONT_KICKER, fg=FAINT, bg=HEADER
            )
            text = tk.Label(holder, text=label, font=FONT_SMALL, fg=MUTED, bg=HEADER)
            text.place(relx=0.5, y=40, anchor="n")
            for widget in (holder, icon, text, code, accent):
                widget.bind("<Button-1>", lambda _e, k=key: self._click(k))
            holder.configure(cursor="hand2")
            holder.bind("<Return>", lambda _e, k=key: self._click(k))
            holder.bind("<space>", lambda _e, k=key: self._click(k))
            holder.bind("<Up>", lambda _e, k=key: self._focus_item(k, -1))
            holder.bind("<Down>", lambda _e, k=key: self._focus_item(k, 1))
            bind_hover(
                holder,
                lambda k=key: self._hover_item(k, True),
                lambda k=key: self._hover_item(k, False),
            )
            holder.bind(
                "<FocusIn>",
                lambda _e, w=holder: w.configure(highlightbackground=TEXT),
            )
            holder.bind(
                "<FocusOut>",
                lambda _e, w=holder: w.configure(highlightbackground=HEADER),
            )
            self._holders[key] = holder
            self._items[key] = (icon, kind, text, code, accent)

        self.set_active("collect")

    def _click(self, key: str) -> None:
        if self._on_select is not None:
            self._on_select(key)

    def _focus_item(self, key: str, offset: int) -> str:
        keys = list(self._holders)
        try:
            index = keys.index(key) + offset
        except ValueError:
            return "break"
        index %= len(keys)
        holder = self._holders.get(keys[index])
        if holder is not None:
            holder.focus_set()
        return "break"

    def set_active(self, key: str) -> None:
        self._active = key
        self._hover = ""
        for k in self._items:
            self._paint_item(k)

    def _hover_item(self, key: str, entering: bool) -> None:
        if key == self._active:
            return
        if entering:
            self._hover = key
        elif self._hover == key:
            self._hover = ""
        self._paint_item(key)

    def _paint_item(self, key: str) -> None:
        icon, kind, text, code, accent = self._items[key]
        holder = self._holders[key]
        active = key == self._active
        hovered = key == self._hover and not active
        solid = THEME_VARIANT != "steel"
        if active:
            bg = ACCENT if solid else CARD_2
        else:
            bg = CARD_2 if hovered else HEADER
        holder.configure(bg=bg)
        icon.configure(bg=bg)
        text.configure(bg=bg)
        code.configure(bg=bg)
        accent.configure(
            bg=ACCENT if active else (BORDER_STRONG if hovered else HEADER)
        )
        if active:
            _paint_icon(icon, kind, ACTION_TEXT if solid else ACCENT)
            text.configure(fg=ACTION_TEXT if solid else TEXT)
            code.configure(fg=ACTION_TEXT if solid else MUTED)
        elif hovered:
            _paint_icon(icon, kind, TEXT)
            text.configure(fg=TEXT)
            code.configure(fg=MUTED)
        else:
            _paint_icon(icon, kind, FAINT)
            text.configure(fg=MUTED)
            code.configure(fg=FAINT)


class PhaseRail(tk.Canvas):
    """阶段轨：站点 → 列表 → 详情 → 落盘 → 完成。

    画布只画线、节点和读数，不用发光/扫描；亮黄只点亮当前节点。
    状态由抓取流程显式设置：编号 + 名称、主读数、下面一行上下文说明，
    空闲时说明本轮配置，运行中说明当前进度，完成后说明结果。
    """

    STAGES = ("站点", "列表", "详情", "落盘", "完成")

    def __init__(
        self,
        master: tk.Misc,
        *,
        bg: str = CARD,
        height: int = 64,
    ) -> None:
        super().__init__(
            master, height=height, bg=bg, highlightthickness=0, bd=0
        )
        self._stage = -1
        self._state = "idle"
        self._error_stage = -1
        self._site = ""
        self._notes: list[str] = [""] * len(self.STAGES)
        self._counts = {"pages": 0, "details": 0, "items": 0, "elapsed": 0.0}
        self._signature = None
        self.bind("<Configure>", lambda _e: self._draw())

    def reset(self, site: str = "", notes: Optional[list[str]] = None) -> None:
        self._stage = -1
        self._state = "idle"
        self._error_stage = -1
        self._site = site
        self._notes = _rail_notes(notes)
        self._counts = {"pages": 0, "details": 0, "items": 0, "elapsed": 0.0}
        self._signature = None
        self._draw()

    def set_state(
        self,
        *,
        stage: Optional[int] = None,
        state: Optional[str] = None,
        counts: Optional[dict] = None,
        site: Optional[str] = None,
        error_stage: Optional[int] = None,
        notes: Optional[list[str]] = None,
    ) -> None:
        if stage is not None:
            self._stage = max(-1, min(len(self.STAGES) - 1, stage))
        if state is not None:
            self._state = state
        if counts is not None:
            self._counts.update(counts)
        if site is not None:
            self._site = site
        if error_stage is not None:
            self._error_stage = error_stage
        if notes is not None:
            self._notes = _rail_notes(notes)
        self._draw()

    def _node_color(self, index: int, active: bool, passed: bool) -> str:
        if self._state == "error" and index == self._error_stage:
            return ERROR
        if active:
            if self._state == "running":
                return ACCENT
            if self._state in ("paused", "stopping", "stopped"):
                return WARN
            if self._state == "done":
                return OK
            if self._state == "error":
                return ERROR
        if passed:
            return TEXT
        return BORDER_STRONG

    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        width = max(1, self.winfo_width())
        height = max(1, self.winfo_height())
        signature = (
            self._stage, self._state, self._error_stage, self._site,
            tuple(self._counts.values()), tuple(self._notes),
            width, height,
        )
        if signature == self._signature:
            return
        self._signature = signature
        self.delete("all")
        pad = 24
        step = max(1.0, (width - pad * 2) / (len(self.STAGES) - 1))
        last = len(self.STAGES) - 1
        stage = self._stage
        done = self._state in ("done", "stopped") and stage == last
        y = 20

        # 基线：已走过的段落用纸白，未走的保持发丝灰
        for index in range(last):
            passed = stage > index or done
            color = BORDER_STRONG if passed else BORDER_SOFT
            self.create_line(
                pad + index * step, y, pad + (index + 1) * step, y,
                fill=color, width=1,
            )

        values = (
            self._site or "—",
            str(self._counts["pages"]),
            str(self._counts["details"]),
            str(self._counts["items"]),
            self._elapsed_text(),
        )
        for index, (name, value) in enumerate(zip(self.STAGES, values)):
            x = pad + index * step
            active = index == stage
            passed = index < stage or done
            color = self._node_color(index, active, passed)
            self.create_line(x, y - 5, x, y + 5, fill=color, width=2)
            label_color = color if active or passed else FAINT
            # 三行：编号 + 名称 / 主读数 / 一行上下文
            self.create_text(
                x, 0, anchor="n", text=f"{index + 1:02d} {name}",
                font=FONT_CODE, fill=label_color,
            )
            value_color = TEXT if active or passed else FAINT
            if self._state == "error" and index == self._error_stage:
                value_color = ERROR
            self.create_text(
                x, 22, anchor="n", text=_rail_value(value),
                font=FONT_DATA, fill=value_color,
            )
            note = self._notes[index] if index < len(self._notes) else ""
            if note:
                self.create_text(
                    x, 43, anchor="n", text=_rail_value(note, 16),
                    font=FONT_SMALL,
                    fill=MUTED if active or passed else FAINT,
                )

    def _elapsed_text(self) -> str:
        elapsed = float(self._counts.get("elapsed", 0.0) or 0.0)
        if self._state == "idle":
            return "—"
        if elapsed <= 0:
            return "—"
        return f"{elapsed:.1f}s"


def _rail_notes(notes: Optional[list[str]]) -> list[str]:
    """把外部传入的上下文说明补齐到五段，缺省留空不画。"""
    base = [""] * len(PhaseRail.STAGES)
    if notes:
        for index, text in enumerate(notes[: len(base)]):
            base[index] = str(text or "")
    return base


def _rail_value(text: object, limit: int = 8) -> str:
    value = str(text or "—")
    return value if len(value) <= limit else value[: limit - 1] + "…"


def bind_click(frame: tk.Misc, callback: Callable[[], None]) -> None:
    """让整张卡片都可点击：跳过按钮/输入框/表格，避免抢掉原控件的动作。"""

    def visit(node: tk.Misc) -> None:
        if isinstance(node, FxButton) or isinstance(node, _CARD_INTERACTIVE):
            return
        node.bind("<ButtonRelease-1>", lambda _e: callback(), add="+")
        for child in node.winfo_children():
            visit(child)

    visit(frame)


def bind_row_feedback(
    tree: ttk.Treeview,
    *,
    hover_bg: str = CARD_2,
    press_bg: str = PRESS_BG,
) -> None:
    """给表格行补 hover 高亮和按下闪亮；不动原有的选中/新行高亮。"""
    tree.tag_configure("row_hover", background=hover_bg)
    tree.tag_configure("row_press", background=press_bg)
    state = {"iid": None, "job": None}

    def set_tag(iid: str, tag: str, enabled: bool) -> None:
        if not iid:
            return
        try:
            if not tree.exists(iid):
                return
            tags = [name for name in tree.item(iid, "tags") if name != tag]
            if enabled:
                tags.append(tag)
            tree.item(iid, tags=tuple(tags))
        except tk.TclError:
            pass

    def motion(event: tk.Event) -> None:
        try:
            iid = tree.identify_row(event.y)
        except tk.TclError:
            return
        if iid == state["iid"]:
            return
        set_tag(state["iid"], "row_hover", False)
        state["iid"] = iid
        set_tag(iid, "row_hover", True)

    def leave(_event: tk.Event) -> None:
        set_tag(state["iid"], "row_hover", False)
        state["iid"] = None

    def press(event: tk.Event) -> None:
        try:
            iid = tree.identify_row(event.y)
        except tk.TclError:
            return
        if not iid:
            return
        set_tag(iid, "row_press", True)
        if state["job"] is not None:
            try:
                tree.after_cancel(state["job"])
            except tk.TclError:
                pass
        state["job"] = tree.after(110, lambda: set_tag(iid, "row_press", False))

    tree.bind("<Motion>", motion, add="+")
    tree.bind("<Leave>", leave, add="+")
    tree.bind("<ButtonPress-1>", press, add="+")
