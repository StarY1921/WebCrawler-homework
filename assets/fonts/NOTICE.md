# 随包字体

界面的拉丁字母与数字使用下面两款开源字体，授权均为 SIL Open Font License 1.1
（许可证全文见同目录 `OFL-*.txt`）。程序启动时只以「本进程私有」方式载入
（Windows `AddFontResourceExW` + `FR_PRIVATE`），不会安装到系统，也不需要管理员权限；
文件缺失或载入失败时自动退回 Bahnschrift / Segoe UI。

| 文件 | 字族 | 用在哪里 | 来源 |
| --- | --- | --- | --- |
| `Michroma-Regular.ttf` | Michroma | 页面小标题（eyebrow）、状态大数字、顶栏读数 | https://github.com/googlefonts/Michroma-font |
| `ChakraPetch-SemiBold.ttf` | Chakra Petch SemiBold | 概览/本次运行里的小读数 | https://github.com/m4rc1e/Chakra-Petch |

两款字体都不含中文：中文标题走系统里的 Noto Sans SC Bold（缺失时用微软雅黑 UI）。
不想用随包字体时，设置环境变量 `CRAWLER_BUNDLED_FONTS=0` 即可。
