# 名言离线包

用随包的 HTML 样本离线复现列表、翻页、详情和去重，不访问原网站。

这个 zip 是一份离线站点包：里面有站点配置和五份样本页面（两页列表、三份作者详情）。导入后可以不访问 quotes.toscrape.com，也不用自己起静态文件服务，就复现一次抓取。

## 导入后怎么跑

```text
python -m crawler templates import-pack examples/packs/quotes-offline.zip
python -m crawler run quotes_offline
```

样本会装到 `data/fixtures/quotes_offline/`。起始地址是 `http://pack.invalid/quotes_page1.html`，抓取时直接读这些文件，不会去连这个域名。

预期：2 个列表页、4 条名言里去掉 1 条重复，写入 3 条；爱因斯坦那条的出生日期是 March 14, 1879。结果在 `data/quotes_offline.csv` 和 `data/quotes_offline.jsonl`。

界面：站点库 → 模板市场 →「导入站点包…」，选这个 zip，然后选中「名言（离线样本）」点「开始抓取」。
