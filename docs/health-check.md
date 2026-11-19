# 系统体检报告

- 时间：2026-11-20 01:35
- 版本：1.38.1
- 打包版：D:\ForUse\use\code\web-crawler\WebCrawler\WebCrawler.exe
- 结果：**43/43** 项通过（2 项跳过）

| 结果 | 检查项 | 详情 |
|---|---|---|
| ✅ | 打包版版本号 | crawler 1.38.1 |
| ✅ | 打包版 --smoke | exit=0 |
| ✅ | 干净目录首次启动 | exit=0 config=True |
| ⏭️ | 预设 quotes | 域名无法解析（本地 DNS / 上游问题，已跳过） |
| ⏭️ | 预设 books | 域名无法解析（本地 DNS / 上游问题，已跳过） |
| ✅ | 预设 github_search | exit=0 items=2 errors=0 |
| ✅ | 预设 stackoverflow_search | exit=0 items=2 errors=0 |
| ✅ | 预设 bilibili_search | exit=0 items=2 errors=0 |
| ✅ | 预设 bilibili_ranking | exit=0 items=2 errors=0 |
| ✅ | 预设 bilibili_popular | exit=0 items=2 errors=0 |
| ✅ | 预设 bilibili_video | exit=0 items=1 errors=0 |
| ✅ | 预设 bilibili_related | exit=0 items=2 errors=0 |
| ✅ | 预设 bilibili_comments | exit=0 items=2 errors=0 |
| ✅ | 预设 bilibili_comment_replies | exit=0 items=2 errors=0 |
| ✅ | 预设 bilibili_reply_main | exit=0 items=3 errors=0 |
| ✅ | 登录助手保存 Cookie | exit=0 state=True |
| ✅ | 登录态加密落盘 | encrypted=True |
| ✅ | 登录态 Cookie 明细 | exit=0 cookies=1 masked=True |
| ✅ | 登录态被 run 自动复用 | exit=0 {"text": "secret"} |
| ✅ | refresh 保活 | exit=0 |
| ✅ | 多容器列表合并 | exit=0 rows=3 |
| ✅ | POST 请求体翻页 | exit=0 rows=2 |
| ✅ | 账号导入与列表 | imports=[True, True] exit=0 |
| ✅ | 账号保底切换 | exit=0 {"text": "ok"} |
| ✅ | 页面动作点击加载更多 | exit=0 rows=3 |
| ✅ | 接口捕获生成配置 | exit=0 rows=3 |
| ✅ | HAR 导入识别接口 | exit=0 candidates=1 |
| ✅ | XPath 选择器 | exit=0 rows=2 |
| ✅ | 附件并发下载 | exit=0 files=['sample.pdf', 'sample2.pdf'] |
| ✅ | 连续失败熔断 | exit=1 |
| ✅ | 实验：sitemap 模式 | exit=0 rows=2 |
| ✅ | 实验：结构化字段与正文列 | og=['文章 1', '文章 2'] text=[True, True] |
| ✅ | 内置模板可加载 | exit=0 templates=8 |
| ✅ | 模板添加到站点 | exit=0 |
| ✅ | 任务健康命令 | exit=0 tasks=1 |
| ✅ | 站点配置导出 | exit=0 file=True |
| ✅ | 本地 API 令牌 | exit=0 token_len=32 |
| ✅ | 质量报告与变更历史 | exit=0 quality=True history=2 |
| ✅ | check-config 静态体检 | exit=0 strict=1 |
| ✅ | JSON 游标翻页 | exit=0 rows=4 |
| ✅ | Excel 输出可读回 | exit=0 rows=2 |
| ✅ | API 余额 | sk-d4e…4d56 可用状态：可用；余额：CNY 29.54（充值 29.54 / 赠送 0.00） |
| ✅ | 计划任务创建 | ok |
| ✅ | 计划任务实际执行 | start=0 {"text": "scheduled"} |
| ✅ | 计划任务清理 | ok |
