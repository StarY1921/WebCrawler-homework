# 系统体检报告

- 时间：2026-11-19 00:03
- 版本：1.31.0
- 打包版：D:\ForUse\use\code\web-crawler\WebCrawler\WebCrawler.exe
- 结果：**29/29** 项通过（2 项跳过）

| 结果 | 检查项 | 详情 |
|---|---|---|
| ✅ | 打包版版本号 | crawler 1.31.0 |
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
| ✅ | check-config 静态体检 | exit=0 strict=1 |
| ✅ | JSON 游标翻页 | exit=0 rows=4 |
| ✅ | Excel 输出可读回 | exit=0 rows=2 |
| ✅ | 计划任务创建 | ok |
| ✅ | 计划任务实际执行 | start=0 {"text": "scheduled"} |
| ✅ | 计划任务清理 | ok |
