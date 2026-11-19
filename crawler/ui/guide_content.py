"""内置「原理 · 代码导读」的讲解内容。

这里只放纯数据，不引用 Tkinter，方便单元测试在没有界面的环境里
检查章节结构，以及代码块是否还和真实源码对得上。

每个 CodeBlock 可以带三项校验信息：

* ``source_file`` —— 相对项目根目录的源文件；
* ``symbol``      —— 源文件里必须出现的函数/类签名；
* ``anchor``      —— 源文件里必须出现的一行关键代码。

代码重构导致讲解脱节时，``tests/test_guide.py`` 会直接失败，
而不是让窗口里继续显示过期内容。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class CodeBlock:
    caption: str
    text: str
    source_file: str = ""
    symbol: str = ""
    anchor: str = ""


@dataclass(frozen=True)
class Chapter:
    key: str
    kicker: str
    title: str
    summary: str
    paragraphs: Tuple[str, ...]
    code: Tuple[CodeBlock, ...]
    notes: Tuple[str, ...]
    source_file: str = ""
    try_label: str = "跑一遍内置示例（3 条）"
    nav_title: str = ""     # 左侧索引的短标题；为空时用 title


CHAPTERS: Tuple[Chapter, ...] = (
    Chapter(
        key="html-to-data",
        kicker="01 / HTML → 数据",
        title="一条数据是怎么来的",
        summary=(
            "抓取可以拆成三个动作：拿到文本、切成一整条、从每条里取字段。"
            "这一章不碰项目代码，只用几十行看懂全过程。"
        ),
        paragraphs=(
            "下面这段代码读的是随包附带的本地示例页 assets/demo/quotes.html，"
            "不联网。它做的事情和真实抓取完全一样，只是省掉了限速、翻页和去重。",
            "示例页里有 5 个 <div class=\"quote\">，每个里面有一段文字、一个作者和若干标签。"
            "所谓「列表容器」，就是这种一条数据对应一个元素的结构。",
            "先只取第一条，确认字段对不对；再把所有条目组装成一行行数据。"
            "真实项目也是这个顺序：先 check，再 run。",
        ),
        code=(
            CodeBlock(
                caption="讲解版 · 读取本地示例页并取第一条",
                text=(
                    'from bs4 import BeautifulSoup\n'
                    '\n'
                    '# 1) 拿到文本：这里读本地文件，真实抓取时是 requests.get(url).text\n'
                    'html = open("assets/demo/quotes.html", encoding="utf-8").read()\n'
                    '\n'
                    '# 2) 交给解析器：BeautifulSoup 只解析文本，不发请求\n'
                    'soup = BeautifulSoup(html, "html.parser")\n'
                    '\n'
                    '# 3) 切成一整条：一个 div.quote 就是一条数据\n'
                    'cards = soup.select("div.quote")\n'
                    'print(len(cards))                       # 5\n'
                    '\n'
                    '# 4) 在单条内部取字段：选择器只在当前这条里找\n'
                    'first = cards[0]\n'
                    'text = first.select_one("span.text").get_text(strip=True)\n'
                    'author = first.select_one("small.author").get_text(strip=True)\n'
                    'tags = [a.get_text(strip=True) for a in first.select("a.tag")]\n'
                    '\n'
                    'print({"text": text, "author": author, "tags": tags})\n'
                ),
            ),
            CodeBlock(
                caption="讲解版 · 组装全部条目（这就是 CSV 里的一行行）",
                text=(
                    'rows = []\n'
                    'for card in cards:\n'
                    '    rows.append({\n'
                    '        # 字段名由你决定，它会变成 CSV 的列名\n'
                    '        "author": card.select_one("small.author").get_text(strip=True),\n'
                    '        "quote": card.select_one("span.text").get_text(strip=True),\n'
                    '        # 列表字段在 CSV 里用 " | " 拼成一列；JSONL 可以保留数组\n'
                    '        "tags": " | ".join(\n'
                    '            tag.get_text(strip=True) for tag in card.select("a.tag")\n'
                    '        ),\n'
                    '    })\n'
                    '\n'
                    'print(rows[0])\n'
                    'print(len(rows))                        # 5\n'
                    '\n'
                    '# 输出：\n'
                    "# {'author': '示例作者 A', 'quote': '慢一点，先把一件事做完整。',\n"
                    "#  'tags': '专注 | 节奏'}\n"
                ),
            ),
        ),
        notes=(
            "soup.select 用的是 CSS 选择器，和你在浏览器开发者工具里看到的一致。",
            "容器选择器决定「一条数据」的边界；字段选择器只在当前这条里找，不会串到别的条目。",
            "get_text(strip=True) 去掉标签和首尾空白；取不到时返回空字符串，"
            "所以配置里才有默认值和清洗规则。",
            "列表字段直接拼成字符串会丢结构；项目里 CSV 用分隔符拼接，JSONL 保留原始数组。",
            "项目里对应 crawler/parser.py 的 extract_items / _value：做的事一样，"
            "只是把选择器换成了 YAML 里的配置。",
        ),
    ),
    Chapter(
        key="one-request",
        kicker="02 / Fetcher → 网络",
        title="一次请求是怎么发出去的",
        summary=(
            "Fetcher.get / request 是唯一出口：GET 需要渲染时交给浏览器，"
            "GET 静态页与 POST 都走 _get_static；后者负责 robots、限速、重试和重定向。"
        ),
        nav_title="请求是怎么发出去的",
        paragraphs=(
            "上层（CLI 或界面）默认调用 fetcher.get(url)，需要 POST 时调用 "
            "fetcher.request(url, method=\"POST\", json_body=...)，拿回一个带 text 的对象。"
            "至于翻页、解析、写文件，都不在这个文件里。",
            "这一章按调用顺序读五段代码：入口 → robots → 请求与重试 → 退避 → 限速。",
        ),
        code=(
            CodeBlock(
                caption="crawler/fetcher.py · Fetcher.get / request（GET 与 POST 共用入口）",
                text=(
                    'def get(self, url: str) -> Response:\n'
                    '    """抓一个 URL。失败抛 FetchError，调用方决定是跳过还是终止。"""\n'
                    '    return self.request(url)\n'
                    '\n'
                    'def request(self, url, *, method="GET", json_body=None, form=None):\n'
                    '    # render 只对 GET 有意义；POST 请求体交给 _get_static\n'
                    '    if self.site.render:\n'
                    '        if self.respect_robots and not self._allowed(url):\n'
                    '            raise FetchError(f"robots.txt 不允许抓取：{url}")\n'
                    '        self._throttle(url)\n'
                    '        return self._get_rendered(url)\n'
                    '    return self._get_static(\n'
                    '        url, method=verb, json_body=json_body, form=form\n'
                    '    )\n'
                ),
                source_file="crawler/fetcher.py",
                symbol="def request(",
                anchor="return self._get_static(",
            ),
            CodeBlock(
                caption="crawler/fetcher.py · Fetcher._allowed（robots 结论）",
                text=(
                    'def _allowed(self, url: str) -> bool:\n'
                    '    parsed = urlparse(url)\n'
                    '    if parsed.scheme not in ("http", "https"):\n'
                    '        return True          # 非网页地址不归 robots 管\n'
                    '\n'
                    '    parser = self._robots_for(f"{parsed.scheme}://{parsed.netloc}")\n'
                    '    if parser is None:\n'
                    '        # 取不到 robots.txt 时放行并告警：很多站点根本没有这个文件\n'
                    '        return True\n'
                    '\n'
                    '    host = parsed.netloc.lower()\n'
                    '    delay = parser.crawl_delay(self.user_agent)\n'
                    '    if delay is not None:\n'
                    '        # 站点要求的 Crawl-delay 会记下来，后面 _throttle 取最大值\n'
                    '        self._crawl_delay[host] = max(\n'
                    '            self._crawl_delay.get(host, 0.0), float(delay)\n'
                    '        )\n'
                    '\n'
                    '    allowed = parser.can_fetch(self.user_agent, url)\n'
                    '    if not allowed:\n'
                    '        self.logger.warning("robots.txt 禁止抓取：%s", url)\n'
                    '    return allowed\n'
                ),
                source_file="crawler/fetcher.py",
                symbol="def _allowed(self, url: str) -> bool:",
                anchor="allowed = parser.can_fetch(self.user_agent, url)",
            ),
            CodeBlock(
                caption="crawler/fetcher.py · Fetcher._get_static（请求与重试，节选）",
                text=(
                    'for _ in range(max_redirects + 1):\n'
                    '    # 1) 每一跳都先检查 robots，重定向目标也不例外\n'
                    '    if self.respect_robots and not self._allowed(current):\n'
                    '        raise FetchError(f"robots.txt 不允许抓取：{current}")\n'
                    '\n'
                    '    attempts = 0\n'
                    '    while True:\n'
                    '        # 2) 每次尝试都先限速，再发请求\n'
                    '        self._throttle(current)\n'
                    '        try:\n'
                    '            resp = self.session.get(\n'
                    '                current,\n'
                    '                timeout=self.site.timeout,\n'
                    '                allow_redirects=False,     # 手动跟随，才能每跳都限速\n'
                    '                headers=self._request_headers(),  # UA 池在这里轮换\n'
                    '                proxies=self._next_proxy(),      # 代理池在这里轮换\n'
                    '            )\n'
                    '        except requests.exceptions.SSLError as exc:\n'
                    '            # 证书问题重试也没用，直接给出可读提示\n'
                    '            raise FetchError(f"SSL certificate error {current}: {exc}")\n'
                    '        except requests.exceptions.RequestException as exc:\n'
                    '            if attempts >= self.site.retries:\n'
                    '                raise FetchError(f"请求失败 {current}：{exc}") from exc\n'
                    '            attempts += 1\n'
                    '            time.sleep(self._retry_delay(None, attempts))\n'
                    '            continue\n'
                    '\n'
                    '        # 3) 429 / 5xx 按退避重试；Retry-After 优先\n'
                    '        if resp.status_code in _RETRY_STATUSES:\n'
                    '            if attempts >= self.site.retries:\n'
                    '                return resp               # 重试用完，把响应交给上层\n'
                    '            attempts += 1\n'
                    '            time.sleep(self._retry_delay(resp, attempts))\n'
                    '            continue\n'
                    '        break\n'
                ),
                source_file="crawler/fetcher.py",
                symbol="def _get_static(",
                anchor="allow_redirects=False,",
            ),
            CodeBlock(
                caption="crawler/fetcher.py · Fetcher._retry_delay（等多久）",
                text=(
                    'def _retry_delay(self, response, attempt: int) -> float:\n'
                    '    """优先尊重 Retry-After，其次按 0.8 × 2^(n-1) 退避；最长等 60 秒。"""\n'
                    '    if response is not None:\n'
                    '        header = response.headers.get("Retry-After", "").strip()\n'
                    '        if header:\n'
                    '            try:\n'
                    '                # 服务器说等多久就等多久，但不允许被无限拖住\n'
                    '                return min(max(0.0, float(header)), _RETRY_AFTER_LIMIT)\n'
                    '            except ValueError:\n'
                    '                pass             # 既不是秒数也不是日期：回退到指数退避\n'
                    '    return _RETRY_BACKOFF * (2 ** (attempt - 1))\n'
                ),
                source_file="crawler/fetcher.py",
                symbol="def _retry_delay(self, response: Optional[requests.Response], attempt: int) -> float:",
                anchor="return _RETRY_BACKOFF * (2 ** (attempt - 1))",
            ),
            CodeBlock(
                caption="crawler/fetcher.py · Fetcher._throttle（按域名限速）",
                text=(
                    'def _throttle(self, url: str) -> None:\n'
                    '    host = urlparse(url).netloc.lower()\n'
                    '    now = time.monotonic()\n'
                    '\n'
                    '    # 基础间隔按线程各自计算：并发 N 时最多 N 路请求同时在途\n'
                    '    interval = max(0.0, self.site.delay)\n'
                    '    if self.site.jitter > 0:\n'
                    '        interval += random.uniform(0, self.site.jitter)\n'
                    '    last_store = self._thread_last_request()\n'
                    '    last = last_store.get(host)\n'
                    '    start_at = now if last is None else max(now, last + interval)\n'
                    '\n'
                    '    # robots 的 Crawl-delay 必须全局生效，多线程也不能突破\n'
                    '    with self._throttle_lock:\n'
                    '        crawl = self._crawl_delay.get(host, 0.0)\n'
                    '        if crawl > 0:\n'
                    '            start_at = max(start_at, self._crawl_next.get(host, 0.0))\n'
                    '            self._crawl_next[host] = start_at + crawl\n'
                ),
                source_file="crawler/fetcher.py",
                symbol="def _throttle(self, url: str) -> None:",
                anchor="last_store = self._thread_last_request()",
            ),
        ),
        notes=(
            "限速记录的是「这个线程在这个域名上一次请求的时间」，不是全局定时器；"
            "不同站点互不影响，并发详情也不会互相拖慢。",
            "重试没有交给 requests 的 adapter，而是放在这个循环里；"
            "否则重试会绕过 _throttle，形成突发请求。",
            "代理池只在每次尝试时取下一个，所以失败重试会自然换代理。",
            "SSL 证书错误不重试：换几次网络也不会让证书变对，直接提示检查系统证书或公司代理。",
            "retries=2 表示「首次请求 + 2 次重试」，一共最多 3 次尝试。",
            "返回的是项目自己的 Response（url / status / text / encoding），"
            "上层不直接依赖 requests 对象。",
        ),
        source_file="crawler/fetcher.py",
    ),
    Chapter(
        key="config-yaml",
        kicker="03 / YAML → 配置对象",
        title="配置是怎么变成代码参数的",
        summary=(
            "sites.yaml 本身不会被业务代码直接读取：启动时先合并 defaults、"
            "校验未知键，再变成一组 SiteConfig / FieldRule 对象。"
        ),
        nav_title="配置怎么变成参数",
        paragraphs=(
            "这样做的好处是：配置文件写错时，程序在启动阶段就明确报错，"
            "而不是抓到一半才因为某个字段名写错而静默产出空列。",
            "每个站点先继承 defaults，再被站点自己的同名键覆盖；headers 是三层合并："
            "内置默认头 → defaults.headers → 站点 headers。",
        ),
        code=(
            CodeBlock(
                caption="crawler/config.py · load_config（读取、合并、校验）",
                text=(
                    'path = Path(path)\n'
                    'if not path.is_file():\n'
                    '    raise ConfigError(f"配置文件不存在：{path}")\n'
                    '\n'
                    '# 1) 只允许顶层出现 defaults 和 sites，写错键名会立刻报错\n'
                    'unknown = set(data) - {"defaults", "sites"}\n'
                    'if unknown:\n'
                    '    raise ConfigError(f"不支持的键 {sorted(unknown)}")\n'
                    '\n'
                    'defaults_raw = data.get("defaults") or {}\n'
                    'settings = dict(DEFAULT_SETTINGS)\n'
                    'settings.update(defaults_raw)      # defaults 覆盖内置默认值\n'
                    '\n'
                    '# 2) 每个站点独立解析：继承 settings，再被站点自己的键覆盖\n'
                    'sites = {\n'
                    '    str(key): _parse_site(str(key), value, settings)\n'
                    '    for key, value in sites_raw.items()\n'
                    '}\n'
                    'return AppConfig(path=path, defaults=settings, sites=sites)\n'
                ),
                source_file="crawler/config.py",
                symbol="def load_config(path: str | Path) -> AppConfig:",
                anchor="settings = dict(DEFAULT_SETTINGS)",
            ),
            CodeBlock(
                caption="crawler/config.py · FieldRule（一个字段的全部选项）",
                text=(
                    '@dataclass\n'
                    'class FieldRule:\n'
                    '    selector: str\n'
                    '    attr: str = "text"          # text / html / href / 其它属性名\n'
                    '    multiple: bool = False      # True 时返回列表（或按 join 拼接）\n'
                    '    join: Optional[str] = None  # multiple=True 时的分隔符\n'
                    '    regex: Optional[str] = None # 取值后再做一次正则清洗\n'
                    '    default: str = ""           # 没匹配到时的兜底值\n'
                    '    strip: bool = True          # 去掉首尾空白、压缩连续空白\n'
                    '    replace: List[Tuple[str, str]] = field(default_factory=list)\n'
                ),
                source_file="crawler/config.py",
                symbol="class FieldRule:",
                anchor='default: str = ""',
            ),
            CodeBlock(
                caption="sites.yaml · 简写与完整写法（同一个字段的两种配法）",
                text=(
                    'sites:\n'
                    '  my_site:\n'
                    '    start_urls: "https://example.com/list"\n'
                    '    list:\n'
                    '      container: "article.post"\n'
                    '      fields:\n'
                    '        title: "h2 a"                 # 简写：只写选择器，取文本\n'
                    '        url:\n'
                    '          selector: "h2 a"            # 完整写法：取属性\n'
                    '          attr: href\n'
                    '        tags:\n'
                    '          selector: ".tag"\n'
                    '          multiple: true\n'
                    '          join: " | "                 # CSV 里拼成一列\n'
                    '    unique_by: [title]                # 去重键：同名标题只留一条\n'
                    '    max_pages: 3\n'
                ),
            ),
        ),
        notes=(
            "配置校验发生在启动阶段：未知键、类型不对、detail.url_from 不在列表字段里，都会直接报错。",
            "max_pages 大于 1 时必须配 next，否则程序会提示「翻页规则缺失」。",
            "简写只适合取文本；要取 href、src 或做多值拼接时，必须写完整映射。",
            "headers 是三层合并，站点级可以只写需要覆盖的那几个键。",
            "unique_by 同时决定 SQLite / MySQL 的跨次去重键；不配就只能靠数据库自增。",
        ),
        source_file="crawler/config.py",
    ),
    Chapter(
        key="parser-fields",
        kicker="04 / 选择器 → 字段",
        title="一条条目里的字段是怎么取出来的",
        summary=(
            "解析层只做三件事：按容器切条、按字段取值、找下一页。"
            "所有「取不到怎么办」的规则都集中在这里，不散落到调度层。"
        ),
        nav_title="字段怎么取出来",
        paragraphs=(
            "先看列表：extract_items 把整页 soup 交给容器选择器，"
            "每个命中的元素再交给 extract 逐字段取值。",
            "单值字段优先取第一个非空匹配；多值字段收集全部再按 join 拼接。"
            "这是 check 命令能报告字段填充率的原因。",
        ),
        code=(
            CodeBlock(
                caption="crawler/parser.py · extract_items（一页 → 多条，支持多容器）",
                text=(
                    'def extract_items(soup, site, base_url):\n'
                    '    """多容器按顺序合并，同一个节点只算一条。"""\n'
                    '    seen_nodes: set[int] = set()\n'
                    '    items = []\n'
                    '    for selector in site.list_rule.all_containers:\n'
                    '        for node in soup.select(selector):\n'
                    '            if id(node) in seen_nodes:\n'
                    '                continue\n'
                    '            seen_nodes.add(id(node))\n'
                    '            items.append(extract(node, site.list_rule.fields, base_url))\n'
                    '    return items\n'
                ),
                source_file="crawler/parser.py",
                symbol="def extract_items(soup: BeautifulSoup, site: SiteConfig, base_url: str) -> List[Dict[str, Any]]:",
                anchor="for selector in site.list_rule.all_containers:",
            ),
            CodeBlock(
                caption="crawler/parser.py · extract（单条数据：单值与多值）",
                text=(
                    'item: Dict[str, Any] = {}\n'
                    '\n'
                    'for name, rule in fields.items():\n'
                    '    if rule.multiple:\n'
                    '        # 多值：先全部收集，丢掉空值，再决定是列表还是拼接\n'
                    '        values = [_value(node, rule, base_url) for node in scope.select(rule.selector)]\n'
                    '        values = [value for value in values if value != ""]\n'
                    '        item[name] = rule.join.join(values) if rule.join is not None else values\n'
                    '        continue\n'
                    '\n'
                    '    # 单值：先查第一个节点；它为空时才回退到全量查找\n'
                    '    node = scope.select_one(rule.selector)\n'
                    '    value = _value(node, rule, base_url) if node is not None else ""\n'
                    '    if value == "":\n'
                    '        value = rule.default\n'
                    '        for candidate in scope.select(rule.selector):\n'
                    '            candidate_value = _value(candidate, rule, base_url)\n'
                    '            if candidate_value != "":\n'
                    '                value = candidate_value   # 找到第一个非空就停\n'
                    '                break\n'
                    '    item[name] = value\n'
                ),
                source_file="crawler/parser.py",
                symbol="def extract(scope: Any, fields: Dict[str, FieldRule], base_url: str, page: Any = None) -> Dict[str, Any]:",
                anchor="for selector in selectors:",
            ),
            CodeBlock(
                caption="crawler/parser.py · _value（文本、属性、链接、清洗）",
                text=(
                    'def _value(node: Tag, rule: FieldRule, base_url: str) -> str:\n'
                    '    attr = (rule.attr or "text").lower()\n'
                    '\n'
                    '    if attr == "text":\n'
                    '        # 所有文本节点用空格连起来，避免把换行带进 CSV\n'
                    '        raw = node.get_text(" ", strip=True) if rule.strip else node.get_text()\n'
                    '    elif attr == "html":\n'
                    '        raw = node.decode_contents()       # 保留内部标签\n'
                    '    elif attr in _URL_ATTRS:\n'
                    '        raw = node.get(rule.attr) or ""\n'
                    '        if raw.lower() in _INVALID_URLS:   # "#" / "javascript:" 之类\n'
                    '            return ""\n'
                    '        # 相对链接转绝对：最常见、也最容易被忽略的坑\n'
                    '        raw = urljoin(base_url, str(raw))\n'
                    '    else:\n'
                    '        raw = node.get(rule.attr) or ""\n'
                    '\n'
                    '    if rule.strip:\n'
                    '        # 压缩空白放在正则之前：很多站点的文本里夹着大量换行/缩进\n'
                    '        raw = re.sub(r"\\s+", " ", str(raw)).strip()\n'
                    '\n'
                    '    for old, new in rule.replace:          # 顺序替换，例如删除 ￥\n'
                    '        raw = raw.replace(old, new)\n'
                    '\n'
                    '    if rule.regex and raw:\n'
                    '        match = re.search(rule.regex, raw)\n'
                    '        if match is None:\n'
                    '            raw = ""\n'
                    '        else:\n'
                    '            # 有捕获组就取第 1 组，否则取整个匹配\n'
                    '            raw = match.group(1) if match.groups() else match.group(0)\n'
                    '\n'
                    '    return raw\n'
                ),
                source_file="crawler/parser.py",
                symbol="def _value(node: Tag, rule: FieldRule, base_url: str) -> str:",
                anchor='raw = node.get_text(" ", strip=True) if rule.strip else node.get_text()',
            ),
            CodeBlock(
                caption="crawler/parser.py · find_next_url（下一页）",
                text=(
                    'def find_next_url(soup, base_url, rule):\n'
                    '    """找到下一页的绝对 URL；没有规则或没有下一页时返回 None。"""\n'
                    '    if rule is None:\n'
                    '        return None            # 没配 next：只抓第一页\n'
                    '\n'
                    '    node = soup.select_one(rule.selector)\n'
                    '    if node is None:\n'
                    '        return None            # 选择器没命中：通常意味着已经是最后一页\n'
                    '\n'
                    '    if rule.attr == "text":\n'
                    '        return None            # 文本不能当链接用\n'
                    '\n'
                    '    raw = node.get(rule.attr)\n'
                    '    if not raw or not str(raw).strip():\n'
                    '        return None\n'
                    '\n'
                    '    raw = str(raw).strip()\n'
                    '    if raw.lower() in _INVALID_URLS:\n'
                    '        return None            # "#" / "javascript:" 不是下一页\n'
                    '    return urljoin(base_url, raw)   # /page/2 → 完整地址\n'
                ),
                source_file="crawler/parser.py",
                symbol="def find_next_url(soup: BeautifulSoup, base_url: str, rule: Optional[NextRule]) -> Optional[str]:",
                anchor="return urljoin(base_url, raw)",
            ),
        ),
        notes=(
            "容器选择器返回什么，就会切出多少条；它写宽了会把页眉页脚也算成数据。",
            "multiple=True 且没配 join 时字段是列表：JSONL 保留结构，CSV 会再拼成字符串。",
            "清洗顺序是：压缩空白 → replace → regex；默认值只在最后兜底。",
            "链接字段会自动转绝对地址，所以列表页里的 /detail/123 也能直接抓。",
            "check 命令报告填充率，就是逐字段统计这里返回的非空值比例。",
        ),
        source_file="crawler/parser.py",
    ),
    Chapter(
        key="spider-pages",
        kicker="05 / Spider → 调度",
        title="翻页、详情和停止条件",
        summary=(
            "Spider 不负责发请求，也不负责解析细节；它只决定「下一页是谁、"
            "这条数据要不要补详情、什么时候该停」。"
        ),
        nav_title="翻页与停止条件",
        paragraphs=(
            "翻页循环有四个退出条件：没有下一页、达到 max_pages、"
            "这一页抓过、用户点了停止。",
            "JSON 源多了游标翻页：从响应里取下一页游标，填回网址的 {cursor}；"
            "游标为空、为 0、is_end 为 true 或与上一页相同时停止。",
            "详情页失败不会丢掉整条数据：列表字段通常已经够用，"
            "失败会记进错误统计并保留原条目。",
        ),
        code=(
            CodeBlock(
                caption="crawler/spider.py · Spider.run（入口与提前结束）",
                text=(
                    'def run(self) -> Stats:\n'
                    '    started = time.monotonic()\n'
                    '    # 搜索类站点先用关键词填进 start_urls，再进入翻页\n'
                    '    if self.site.needs_keyword and not self.keyword:\n'
                    '        raise ValueError("该站点需要关键词：请在启动前输入关键词")\n'
                    '    try:\n'
                    '        # 一个站点可以配多个入口，每个入口独立翻页\n'
                    '        for start_url in self.site.start_urls:\n'
                    '            if self.should_stop():\n'
                    '                raise StopCrawl()\n'
                    '            self._crawl(self._fill_vars(self._fill_keyword(start_url)))\n'
                    '    except StopCrawl:\n'
                    '        # 达到 --limit 或点了停止：保留已经抓到的数据\n'
                    '        self.logger.info("提前结束（达到上限或收到停止指令）")\n'
                    '    self.stats.elapsed = time.monotonic() - started\n'
                    '    return self.stats\n'
                ),
                source_file="crawler/spider.py",
                symbol="def run(self) -> Stats:",
                anchor="self._crawl(self._fill_vars(self._fill_keyword(start_url)))",
            ),
            CodeBlock(
                caption="crawler/spider.py · _crawl（翻页循环的四个退出条件）",
                text=(
                    '# 带 {page} 的搜索入口：首屏自己填第 1 页\n'
                    'paged = "{page}" in start_url\n'
                    'url: Optional[str] = self._fill_page(start_url, 1) if paged else start_url\n'
                    'visited: set[str] = set()\n'
                    'pages = 0\n'
                    '\n'
                    '# 四个退出条件：没有下一页 / 到 max_pages / 抓过这一页 / 用户停止\n'
                    'while (\n'
                    '    url\n'
                    '    and pages < self.site.max_pages\n'
                    '    and urldefrag(url)[0] not in visited   # 忽略 #fragment\n'
                    '    and not self.should_stop()\n'
                    '):\n'
                    '    visited.add(urldefrag(url)[0])\n'
                    '    self._wait_if_paused()\n'
                    '\n'
                    '    try:\n'
                    '        # 按站点配置发 GET / POST，页码与游标都会填进请求体\n'
                    '        resp = self._send(url, page=page_no, cursor=cursor_value)\n'
                    '    except FetchError as exc:\n'
                    '        # 列表页失败就停：下一页地址也就无从得知了\n'
                    '        self.stats.errors += 1\n'
                    '        self._report_page_error("list", url, str(exc))\n'
                    '        break\n'
                    '\n'
                    '    pages += 1\n'
                    '    self.stats.pages += 1\n'
                    '    # ... 解析、逐条处理、取 next_url ...\n'
                    '    url = next_url\n'
                ),
                source_file="crawler/spider.py",
                symbol="def _crawl(self, start_url: str) -> None:",
                anchor="urldefrag(url)[0] not in visited",
            ),
            CodeBlock(
                caption="crawler/spider.py · _handle_item（列表字段 + 详情字段）",
                text=(
                    'def _handle_item(self, row: Dict[str, Any], base_url: str) -> None:\n'
                    '    item = dict(row)            # 复制一份，避免改到解析结果\n'
                    '\n'
                    '    if self.site.detail:\n'
                    '        raw_url = str(item.get(self.site.detail.url_from) or "").strip()\n'
                    '        if raw_url:\n'
                    '            detail_url = urljoin(base_url, raw_url)  # 详情链接可能相对\n'
                    '            try:\n'
                    '                item.update(self._fetch_detail(detail_url))\n'
                    '            except FetchError as exc:\n'
                    '                # 详情页失败不丢整条：列表字段通常已经够用了\n'
                    '                self.stats.errors += 1\n'
                    '                self.logger.warning("详情页抓取失败，保留列表字段：%s", exc)\n'
                    '\n'
                    '    if self.on_item(item):\n'
                    '        self.stats.items += 1        # 回调返回 True：这条被接收\n'
                    '    else:\n'
                    '        self.stats.duplicates += 1   # False：被判成重复\n'
                ),
                source_file="crawler/spider.py",
                symbol="def _handle_item(self, row: Dict[str, Any], base_url: str) -> None:",
                anchor="item.update(self._fetch_detail(detail_url))",
            ),
            CodeBlock(
                caption="crawler/spider.py · _fetch_detail（同一详情只抓一次）",
                text=(
                    'def _fetch_detail(self, url: str) -> Dict[str, Any]:\n'
                    '    """抓详情页并抽取字段；同一 URL 只抓一次（列表页常有重复链接）。"""\n'
                    '    if url in self._detail_cache:\n'
                    '        return self._detail_cache[url]\n'
                    '\n'
                    '    resp = self.fetcher.get(url)\n'
                    '    self.stats.detail_pages += 1\n'
                    '    soup = make_soup(resp.text)\n'
                    '    data = extract(soup, self.site.detail.fields, resp.url)\n'
                    '\n'
                    '    # 空值不要覆盖列表页已有的同名字段\n'
                    '    cleaned = {\n'
                    '        key: value for key, value in data.items()\n'
                    '        if value not in (None, "", [])\n'
                    '    }\n'
                    '    self._detail_cache[url] = cleaned\n'
                    '    return cleaned\n'
                ),
                source_file="crawler/spider.py",
                symbol="def _fetch_detail(self, url: str) -> Dict[str, Any]:",
                anchor="if url in self._detail_cache:",
            ),
        ),
        notes=(
            "max_pages 是硬上限：配置写错也不会把整站爬完，适合先小范围试跑。",
            "visited 用去掉 #fragment 的地址比较，防止「下一页指回自己」造成死循环。",
            "列表页失败会直接结束该入口；详情页失败只记错误，保留列表字段继续跑。",
            "详情页结果有缓存，列表里多个条目指向同一详情时不会重复请求。",
            "--limit 在逐条处理时检查，因此达到上限会立刻停止，而不是等这一页跑完。",
        ),
        source_file="crawler/spider.py",
    ),
    Chapter(
        key="pipeline-store",
        kicker="06 / Pipeline → 落盘",
        title="去重和写文件是怎么做的",
        summary=(
            "Pipeline 是所有数据离开程序的最后一站："
            "先判断重不重复，再按你要的格式写入 CSV / JSONL / Excel / SQLite / MySQL。"
        ),
        nav_title="去重与落盘",
        paragraphs=(
            "去重优先交给数据库：SQLite / MySQL 有唯一索引，跨次运行也生效。"
            "只写 CSV / JSONL 时，用一个内存集合挡住本次运行内的重复。",
            "每条写入后立即 flush，所以 Ctrl+C 中断也不会丢掉已经抓到的数据。",
        ),
        code=(
            CodeBlock(
                caption="crawler/pipeline.py · add（去重 → 写入 → 计数）",
                text=(
                    'def add(self, item: Dict[str, Any]) -> bool:\n'
                    '    """写入一条数据；返回 False 表示被判为重复、没有写入。"""\n'
                    '    if self._mysql is not None:\n'
                    '        # 数据库自己维护跨次 + 本次的唯一索引，以库里的结果为准\n'
                    '        if not self._mysql.add(item):\n'
                    '            return False\n'
                    '    elif self._store is not None:\n'
                    '        if not self._store.add(item):\n'
                    '            return False\n'
                    '    else:\n'
                    '        # 只写 CSV / JSONL 时，用内存集合挡住本次运行内的重复\n'
                    '        key = self._key(item)\n'
                    '        if key is not None:\n'
                    '            if key in self._seen:\n'
                    '                return False\n'
                    '            self._seen.add(key)\n'
                    '\n'
                    '    if self._csv_writer is not None:\n'
                    '        self._csv_writer.writerow(self._row(item))\n'
                    '        self._csv_file.flush()      # 每条都刷盘：Ctrl+C 也不丢数据\n'
                    '\n'
                    '    if self._jsonl_file is not None:\n'
                    '        line = json.dumps(item, ensure_ascii=False, default=str)\n'
                    '        self._jsonl_file.write(line + "\\n")\n'
                    '        self._jsonl_file.flush()\n'
                    '\n'
                    '    self.count += 1\n'
                    '    return True\n'
                ),
                source_file="crawler/pipeline.py",
                symbol="def add(self, item: Dict[str, Any]) -> bool:",
                anchor="self._csv_file.flush()",
            ),
            CodeBlock(
                caption="crawler/pipeline.py · _key / _row（去重键与 CSV 行）",
                text=(
                    'def _key(self, item: Dict[str, Any]) -> Optional[tuple[str, ...]]:\n'
                    '    if not self.unique_by:\n'
                    '        return None        # 没配 unique_by：本次运行内也不去重\n'
                    '    # 把配置里的字段名依次取出、去空白，组成一个不可变的键\n'
                    '    return tuple(str(item.get(name, "")).strip() for name in self.unique_by)\n'
                    '\n'
                    'def _row(self, item: Dict[str, Any]) -> Dict[str, Any]:\n'
                    '    """CSV 行：把列表/字典序列化成可读字符串，并固定列顺序。"""\n'
                    '    row: Dict[str, Any] = {}\n'
                    '    for name in self.field_names:\n'
                    '        value = item.get(name, "")\n'
                    '        if isinstance(value, (list, tuple)):\n'
                    '            # CSV 里列表用 " | " 拼成一列，JSONL 仍保留原始列表\n'
                    '            value = LIST_SEPARATOR.join(str(part) for part in value)\n'
                    '        elif isinstance(value, dict):\n'
                    '            value = json.dumps(value, ensure_ascii=False)\n'
                    '        row[name] = value\n'
                    '    return row\n'
                ),
                source_file="crawler/pipeline.py",
                symbol="def _key(self, item: Dict[str, Any]) -> Optional[tuple[str, ...]]:",
                anchor='return tuple(str(item.get(name, "")).strip() for name in self.unique_by)',
            ),
            CodeBlock(
                caption="crawler/pipeline.py · 打开输出文件（BOM 与固定列）",
                text=(
                    'if "csv" in self.formats:\n'
                    '    # utf-8-sig 带 BOM，Excel 直接双击打开不会乱码\n'
                    '    csv_path = self._path_for("csv")\n'
                    '    self._csv_file = csv_path.open(\n'
                    '        "w", encoding="utf-8-sig", newline=""\n'
                    '    )\n'
                    '    self._csv_writer = csv.DictWriter(\n'
                    '        self._csv_file,\n'
                    '        fieldnames=self.field_names,   # 列顺序固定，跨次运行不会错位\n'
                    '        restval="",\n'
                    '        extrasaction="ignore",\n'
                    '    )\n'
                    '    self._csv_writer.writeheader()\n'
                    '    self._csv_file.flush()\n'
                ),
                source_file="crawler/pipeline.py",
                symbol="",
                anchor='encoding="utf-8-sig"',
            ),
        ),
        notes=(
            "CSV 用 utf-8-sig：带 BOM 是为了让 Excel 双击打开时认出 UTF-8。",
            "JSONL 每行一个完整对象，列表字段保持数组，适合再导入别的程序。",
            "SQLite / MySQL 的唯一索引建在 (site, unique_key) 上，所以跨次运行也去重。",
            "没配 unique_by 时数据库仍会写入，但无法跨次去重，日志里会有一条提醒。",
            "close() 时会记录数据库里的累计条数，但即使读取失败也不影响正常退出。",
        ),
        source_file="crawler/pipeline.py",
    ),
    Chapter(
        key="common-edits",
        kicker="07 / 常见改动",
        title="想改东西，改哪里",
        summary=(
            "大多数需求不用改 Python：换选择器、加字段、加站点、调速度都在 YAML 里。"
            "这一章按「你想做什么」给出最小改动。"
        ),
        nav_title="想改东西改哪里",
        paragraphs=(
            "改完配置不用重启界面：点「重载配置」即可；命令行每次运行都会重新读取。"
            "改字段或选择器后，先跑 check 看命中条数和填充率，再正式抓。",
        ),
        code=(
            CodeBlock(
                caption="加一个字段：在 list.fields 里加一行",
                text=(
                    'list:\n'
                    '  container: "div.quote"\n'
                    '  fields:\n'
                    '    author: "small.author"\n'
                    '    quote: "span.text"\n'
                    '    # 新增：字段名就是输出列名，值是选择器\n'
                    '    likes:\n'
                    '      selector: "span.likes"\n'
                    '      regex: "(\\\\d+)"        # 从「赞 128」里只取数字\n'
                    '      default: "0"\n'
                ),
            ),
            CodeBlock(
                caption="换选择器 / 加翻页 / 加详情：改这三块",
                text=(
                    'list:\n'
                    '  container: "div.item"        # 容器写宽会把页眉页脚也算成数据\n'
                    '  fields:\n'
                    '    title: "h2 a"\n'
                    '    detail_url:\n'
                    '      selector: "h2 a"\n'
                    '      attr: href               # 详情链接必须先出现在列表字段里\n'
                    '\n'
                    'next:\n'
                    '  selector: "a.next"           # 没有下一页时这个选择器会命中 0 个\n'
                    '  attr: href\n'
                    '\n'
                    'detail:\n'
                    '  url_from: detail_url         # 值必须是上面列表字段的名字\n'
                    '  fields:\n'
                    '    content: "div.article"\n'
                ),
            ),
            CodeBlock(
                caption="关键词搜索站点：网址里写 {keyword} / {page}",
                text=(
                    'start_urls:\n'
                    '  - "https://api.bilibili.com/x/web-interface/wbi/search/type'
                    '?search_type=video&keyword={keyword}&page={page}&page_size=20"\n'
                    'list:\n'
                    '  container: "data.result"    # JSON 源用点路径，不写 CSS 选择器\n'
                    '  fields:\n'
                    '    bvid: "bvid"\n'
                    '    title: "title"\n'
                    '    url:\n'
                    '      template: "https://www.bilibili.com/video/{bvid}"\n'
                    'max_pages: 1                  # 页码由 {page} 递增，按需放开\n'
                ),
            ),
            CodeBlock(
                caption="调速度 / 重试：优先改 defaults，只给单个站点改就写站点里",
                text=(
                    'defaults:\n'
                    '  delay: 1.5        # 每个请求至少间隔 1.5 秒\n'
                    '  jitter: 0.5       # 再随机加 0~0.5 秒，避免整秒节奏\n'
                    '  timeout: 20       # 单次请求超时（秒）\n'
                    '  retries: 3        # 首次 + 3 次重试\n'
                    '  respect_robots: true\n'
                    '\n'
                    'sites:\n'
                    '  slow_site:\n'
                    '    delay: 4        # 站点级覆盖：这个站更慢\n'
                ),
            ),
        ),
        notes=(
            "加字段只改 list.fields；如果是详情字段，改 detail.fields，并确保 url_from 已在列表字段里。",
            "换容器后一定重跑 check：命中条数应从「0 或异常多」变成预期值。",
            "调速度先改 delay / jitter；不要靠调大 retries 硬扛限流。",
            "网址里有 {keyword} 的站点，界面会自动出现关键词输入框；命令行用 --keyword。",
            "命令行临时试跑用 --max-pages 1 --limit 3，确认无误再放开。",
            "配置写错会在启动时报出具体键名，按提示改即可，不会带病运行。",
        ),
    ),
    Chapter(
        key="login-session",
        kicker="08 / 登录与续期",
        title="登录、验证码与自动续期",
        summary=(
            "验证码不能绕过，也不该绕过。工具的做法是打开真实浏览器让人过一次，"
            "再把会话 Cookie 变成可复用的 storage_state，抓取时自动带上。"
        ),
        nav_title="登录与自动续期",
        paragraphs=(
            "有些站点必须登录才出数据。直接抓会 401 / 403，或者被跳到登录页。"
            "这时需要的是「人过一次验证，程序长期复用」，而不是自动识别验证码。",
            "login_site() 用系统 Edge / Chrome 开一个可见窗口，停在登录页；"
            "用户完成账号、扫码、短信或滑块验证码后，程序通过 DevTools 协议读取"
            "当前浏览器的 Cookie 和 localStorage，写成 Playwright 兼容的 storage_state。",
            "抓取时 Fetcher 把 storage_state 里的 Cookie 拼进请求头；"
            "如果站点配置了 render: true，整份 state 会交给浏览器，连 localStorage 一起恢复。",
            "会话会过期。每轮抓取结束时，Fetcher 把服务端新下发的 Set-Cookie 合并回文件，"
            "所以只要定时任务还在跑，登录态通常会自动续期；长时间不抓取时，"
            "可以单独执行 refresh 访问一次站点保活。",
            "边界：不自动打码、不托管账号密码、不伪造签名。登录态文件等同于密码，"
            "不要提交到 Git，也不要发给别人。",
        ),
        code=(
            CodeBlock(
                caption="登录助手：可见浏览器 + 手动完成 + 导出 Cookie",
                text=(
                    'browser = CDPBrowser(headless=False, timeout=30.0)\n'
                    'try:\n'
                    '    browser.start()\n'
                    '    browser.navigate(target, wait_until="domcontentloaded", timeout=30.0)\n'
                    '    wait_for_user()          # 在浏览器里完成登录 / 验证码\n'
                    '    cookies = browser.cookies()\n'
                    '    local_storage = browser.local_storage()\n'
                    'finally:\n'
                    '    browser.close()\n'
                    '...\n'
                    'count = save_storage_state(path, cookies, origins)\n'
                ),
                source_file="crawler/login.py",
                symbol="def login_site(",
                anchor="browser = CDPBrowser(headless=False, timeout=30.0)",
            ),
            CodeBlock(
                caption="storage_state：Cookie 与 localStorage 都是普通 JSON",
                text=(
                    '{\n'
                    '  "cookies": [\n'
                    '    {"name": "sid", "value": "...", "domain": ".example.com",\n'
                    '     "path": "/", "httpOnly": true, "expires": -1}\n'
                    '  ],\n'
                    '  "origins": [\n'
                    '    {"origin": "https://example.com",\n'
                    '     "localStorage": [{"name": "token", "value": "..."}]}\n'
                    '  ]\n'
                    '}\n'
                ),
            ),
            CodeBlock(
                caption="自动续期：一轮结束把 Set-Cookie 合并回登录态",
                text=(
                    'if self._storage_state and not self._state_persisted:\n'
                    '    self._state_persisted = True\n'
                    '    self._persist_login_state()\n'
                ),
                source_file="crawler/fetcher.py",
                anchor="if self._storage_state and not self._state_persisted:",
            ),
            CodeBlock(
                caption="保活：CLI refresh 访问一次站点并回写",
                text=(
                    'WebCrawler.exe --cli login mysite\n'
                    'WebCrawler.exe --cli run mysite\n'
                    'WebCrawler.exe --cli refresh mysite   # 长时间不抓时保活\n'
                    'WebCrawler.exe --cli cookies mysite   # 看登录态里有什么 Cookie\n'
                ),
            ),
        ),
        notes=(
            "验证码、扫码、短信、2FA 都必须人在真实浏览器里过一次；工具不破解。",
            "登录态默认存到 data/<站点>.storage.json，run / check 会自动读取。",
            "HTTP 抓取只取 Cookie；render: true 时会同时恢复 localStorage。",
            "每轮结束自动回写 Set-Cookie；refresh 可单独保活，适合挂计划任务。",
            "想确认保存了什么：界面「登录态 → 明细」或 crawler cookies（默认打码）。",
            "服务端彻底失效时日志会提示「登录态可能已过期」，重跑 login 即可。",
            "登录态文件等同于账号密码，不要提交 Git、不要外发。",
        ),
    ),
)
