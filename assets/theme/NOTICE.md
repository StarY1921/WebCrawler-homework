# 主题素材说明（第三方 AI 生成图，仅本地自用）

`assets/theme/` 下的 `hero.png`、`hero-band.png`、`avatar.png`
由用户提供的 AI 生成立绘（`design/source/theme-source.png`）裁剪、缩放、合成而来，
仅作为本地素材保留，不再显示在主界面。

`hero-blur.png` 是主视觉黑条的虚化底图，由另一张用户提供的立绘
（`design/source/hero-source.png`）经 `tools/make_hero_backdrop.py` 处理：
缩放、虚化、降饱和、左暗右透遮罩，并在发梢加一道很淡的酸柠边光。
程序找不到它时会退回纯石墨标题栏。

`app.png`、`app-48.png`、`app.ico` 由 `tools/make_icon.py` 独立绘制
（石墨圆角方块 + 酸柠檬放大镜），不包含人物形象，可随项目代码一起分发。

## 来源与权利

- 原图由用户使用 AI 图像生成工具制作并提供。
- 早期素材中含 DeepSeek 名称、鲸鱼标识及相关品牌元素；"DeepSeek" 等商标归其权利人所有。
- 本项目与 DeepSeek 官方无关，不代表官方认可、合作或背书。
- AI 生成图的著作权归属在不同法域仍有争议；人物形象、商标元素的使用也需自行评估。

## 使用限制

- `hero.png` / `hero-band.png` / `avatar.png` / `hero-blur.png` **不适用** 本项目根目录的 MIT 许可，仅限个人、非商业、本地使用。
- 请勿再分发上述人物素材，也请勿分发包含这些素材的 exe。
- `app.png` / `app-48.png` / `app.ico` 是纯几何图标，不受此限制。
- 公开或商业使用前，请自行确认商标、形象与 AI 生成内容的合规性。

## 想公开分发怎么办

1. 删除 `assets/theme/` 目录；
2. 把 `build_exe.ps1` 里的 `--icon "assets\theme\app.ico"` 改回 `--icon "assets\app.ico"`；
3. 重新打包。

程序找不到 `theme/hero-blur.png` 时会自动回退成纯石墨标题栏，
找不到 `theme/app.png` 时会回退成 `assets/app.png` 的同一枚放大镜图标。

`assets/mascot.png` 是原创的「鲸鱼女仆」吉祥物，可随 MIT 代码一起分发，可作为替代形象。
