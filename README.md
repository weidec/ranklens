# RankLens

**本地 SEO / GEO 内容审计与 30 天行动计划。** 给 RankLens 一篇公开网页 URL 或一段 HTML，它会读取真实页面、给出带证据的 30 项检查、生成可复制的内容简报，并把缺口排成一份可下载的 30 天行动计划。

不是又一个提示词生成器：每一条结论都能回溯到已返回 HTML 中的标题、段落、链接、标签或长度；不需要 API Key，不调用第三方服务，所有处理都在 `127.0.0.1` 上完成。

`Python 3.10+` · `零第三方依赖` · `无需构建` · `原生 JS/CSS` · `MIT License`

## 它做什么

- **三种输入**：公开网页 URL（本机服务端抓取初始 HTML）、粘贴 HTML（可选填原始 URL 以解析相对链接）、内置演示样本（虚构品牌「北岸增长实验室」）。
- **30 项真实检查，7 个评分维度**：标题与摘要、内容与关键词、语义结构、链接与媒体、技术 SEO、E-E-A-T 启发式信号、GEO 可引用性。
- **透明评分**：每项检查都有固定分值与证据；不适用项（如未填关键词、没有图片、粘贴 HTML 未给原始 URL）从分母剔除，扣分可逐项复核。
- **内容简报**：建议标题（含候选与显示宽度）、Meta 摘要、H1、H2/H3 大纲、FAQ 问题、建议 Schema 类型与参考 JSON-LD、站内链接建议、快速回答、其他可复制片段。
- **30 天行动计划**：四周主题、逐日任务、具体做法、验收标准、负责人占位（`【待指定】…`）、预计用时；CSV 含全部四周，Markdown 可读。
- **导出与复制**：报告 Markdown、计划 Markdown、计划 CSV、审计摘要文本，所有建议文案都能单独复制。
- **安全边界**：仅绑定 `127.0.0.1`；SSRF 防护；抓取有超时、字节数、重定向次数与 HTML Content-Type 校验；禁止 `file://` 等协议与带凭据 URL；CSP 禁止加载第三方资源。
- **完全确定性**：同一输入得到同一份报告、同一份简报与同一份计划；不在报告中混入时间戳或随机数。

## 快速开始

环境：Python 3.10 及以上（仅标准库）。无需 `pip install`，无需 Node 构建。

**Windows**：双击或运行

```bat
start.cmd
```

**macOS / Linux**：

```sh
chmod +x start.sh
./start.sh
```

脚本会启动服务并打开 `http://127.0.0.1:8765/`。也可以直接运行：

```sh
python -m ranklens --open
python -m ranklens --port 8800 --open
```

可选参数：

| 参数 | 说明 |
| --- | --- |
| `--port N` | 指定本地端口（1–65535，默认 `8765`） |
| `--open` | 启动后用默认浏览器打开界面 |
| `--version` | 显示版本 |
| `--allow-private-network-for-tests` | **仅限自动化测试**：允许抓取回环/私有地址。切勿对不受信任用户启用 |

环境变量（都只影响本地进程）：`RANKLENS_PORT`、`RANKLENS_FETCH_TIMEOUT`、`RANKLENS_MAX_FETCH_BYTES`、`RANKLENS_MAX_REDIRECTS`、`RANKLENS_MAX_REQUEST_BYTES`、`RANKLENS_MAX_RAW_HTML_BYTES`。测试专用变量 `RANKLENS_TEST_ALLOW_PRIVATE_NETWORK=1` 与上述测试参数等价，**不要用于正常使用**。

## 使用方式

1. 打开 `http://127.0.0.1:8765/`。
2. 选择「网页 URL」或「粘贴 HTML」。粘贴 HTML 时可在「页面原始 URL」填入原页面地址，它只用于解析相对 href，不会发起网络请求。
3. 可选填写目标关键词（逗号、中文逗号、分号或换行分隔，最多 12 个，单个不超过 60 字符）。第一个词作为主关键词参与标题、H1、摘要与正文的计分检查；全部关键词进入覆盖矩阵。
4. 点击「开始审计」。或者点击「加载演示页面」查看内置样本。
5. 在结果中切换「审计发现 / 内容简报 / 30 天计划」；用右上角按钮复制摘要、下载报告 Markdown 与计划 CSV。

URL 示例：`https://example.com/guides/your-article`。从本机启动服务并抓取一次公开页面；不批量爬站、不登录、不绕过付费墙或反爬。

## 审计口径

| 类别 | 名义权重 | 包含检查（满分） |
| --- | ---: | --- |
| 内容与关键词 | 25 | 标题命中主关键词 3、H1 命中主关键词 3、正文自然使用主关键词 4、正文深度 6、可读性代理 5、可扫描结构 4 |
| 标题与摘要 | 15 | `<title>` 存在 3、标题长度 4、Meta 摘要存在 2、摘要长度 3、摘要命中主关键词 3 |
| 语义结构 | 13 | 唯一 H1 4、标题层级 4、H2 覆盖 3、语义化容器 2 |
| 链接与媒体 | 12 | 站内链接数量 5、描述性锚文本 3、图片 alt 覆盖 4 |
| 技术 SEO | 15 | canonical 3、meta robots 2、viewport 2、JSON-LD 3、Open Graph 3、`<html lang>` 2 |
| E-E-A-T 信任信号 | 10 | 作者线索 3、日期线索 3、信任页面链接 4 |
| GEO 可引用性 | 10 | 开头直接回答 4、问答结构 3、可核验证据线索 3 |

合计 30 项、名义权重 100。计算方式：

- `检查得分`：通过 = 满分；需改进 = 明确给定的部分分；未通过 = 0；不适用 = 0 且不计入分母。
- `类别得分 = round(100 × 类别适用项得分 / 类别适用项满分)`。
- `综合得分 = round(100 × 全部适用项得分 / 全部适用项满分)`，范围 0–100。
- 等级参考：A ≥ 85「优秀」，B ≥ 70「良好」，C ≥ 50「待改进」，D < 50「亟需改进」。

当关键词缺失时 4 项关键词检查不适用；没有 `<img>` 时图片 alt 不适用；粘贴 HTML 且没有原始 URL / 绝对 `<base href>` 时，两项站内链接检查不适用。所以「适用分值」可能小于 100，界面与报告都会显示 `earned / applicable_points`。总分不是 30 项的机械加总，也不补不适用项的分。

关键口径（均为透明的启发式代理，不是平台官方算法）：

- **内容单位**：中日韩字符按字计，其他文字按连续字母数字词计；用于词数、关键词密度、句长与段长。
- **关键词密度**：`关键词出现次数 × 关键词内容单位数 ÷ 正文内容单位数`。建议观察区间 0.2%–3.0%，只在正文出现但超出区间时提示，不把它当作排名公式。
- **主内容范围**：优先取最大的 `<article>`，其次 `<main>`，否则整个文档；脚本、样式、模板、`noscript`、`svg` 不进入正文。标题、列表项、引用、表格单元格等块级文本用于可读性与结构统计。
- **标题/摘要长度**：用显示宽度估算（东亚宽字符按 2、其他按 1、组合字符按 0）。标题建议 24–64，摘要建议 120–320。这是近似值，真实搜索结果按像素与语言截断。
- **可读性代理分**：`60%` 句长分 + `40%` 段长分。平均句长 ≤ 28 个单位、平均段长 ≤ 140 个单位为满分起点，超出后按线性衰减；≥ 70 通过、45–69 提示、< 45 未通过。不是 Flesch、不是中文可读性标准。
- **链接分类**：仅 `http(s)` 且同站（忽略 `www.` 前缀）算站内；`mailto:`、`tel:`、`javascript:`、`#` 片段等不计。锚文本为空、或为「点击这里 / 了解更多 / click here」等通用词时记为待改；链接数量按去重后的站内 URL 目标计数。
- **E-E-A-T 线索**：作者来自 `meta author`、JSON-LD `author/creator`、`rel=author` 或开头署名；日期来自 `article:published_time`、`article:modified_time`、`og:updated_time`、JSON-LD 日期或 `<time>`；信任页按链接 URL/锚文本匹配关于/团队、联系、隐私/条款/纠错三类。只检查线索是否存在，不验证真实身份或页面质量。
- **GEO**：开头直接回答 = 前 10 个内容块中有「快速回答 / 核心结论 / TL;DR」等提示块，或问句 H2/H3 后紧跟 15–300 个单位的回答；问答结构统计 H2–H4 问句（带冒号的陈述式标题不算问句）；可核验证据 = 至少 2 个外链域名且至少 2 处数字/量化表达（更强），或其中一项存在（提示）。不验证来源权威性、数字真伪或 AI 平台实际引用。
- **严重级别**：P0 立即处理（如缺少标题、meta robots 阻止索引），P1 本周处理（如正文深度、canonical、H1），P2 排期优化（如 Schema、社交标签、GEO 细化）。P0/P1/P2 是编辑排期建议，不是搜索引擎官方优先级。

## 内容简报与 30 天计划

- 简报完全本地确定性生成，不调用模型。标题/摘要优先保留已符合关键词与宽度建议的现有内容；缺失或不达标时，只基于**用户关键词、现有标题/H1/H2/H3 与真实标签**做组合，不伪造事实。
- 建议文案统一标注「由页面可见信息与关键词确定性生成，不是页面原文；复制前请核对事实」。模板中的 `【…】` 是人工填写占位，不属于页面事实。
- 大纲保留现有 H2/H3，对缺失的「快速回答」、H2 覆盖与 FAQ 给出「建议补充」标记；FAQ 的「页面已有 / 建议新增」分开显示。
- Schema 推荐按现有 JSON-LD、内容形态与意图选择 Article / BlogPosting / HowTo / FAQPage / Product 等；参考 JSON-LD 只写入已观察到的作者、日期、图片，其余以占位符标出。JSON-LD 存在不等于获得富媒体结果。
- 每个未通过或需改进的检查都会变成一个计划任务，带证据、做法、验收标准与关联检查 ID；再加 8 个固定任务（第 1 周目标确认、第 2 周原创信息增量、第 3 周信任与来源机制、第 4 周复核、重新抓取、30 天可见性基线、内链/CTA 巡检、复盘）。负责人全部是 `【待指定】…` 占位。
- 目标分是内部内容质量目标，不是排名、流量或 AI 引用承诺。计划中同时列出 Google Search Console / Bing Webmaster Tools 人工操作与固定问题的 AI 引用抽查，作为可复测基线。

计划 CSV 列为：`任务ID, 周次, 天数, 主题, 优先级, 任务, 具体做法, 验收标准, 建议负责人, 预计分钟, 关联审计项, 证据/备注`。CSV 带 UTF-8 BOM，方便 Excel 直接打开中文；以 `= + - @` 开头的单元格会加前导单引号，避免公式注入。

## 架构

```text
ranklens/
├─ ranklens/
│  ├─ __main__.py      命令行入口，仅绑定 127.0.0.1
│  ├─ server.py        ThreadingHTTPServer、静态白名单、JSON API、安全响应头
│  ├─ engine.py        请求校验、模式调度、报告组装
│  ├─ fetcher.py       安全 HTTP(S) 抓取：DNS 校验与地址钉定、重定向、限额、编码/压缩
│  ├─ extractor.py     HTMLParser 子类：元数据、标题、锚点、图片、块级正文、JSON-LD
│  ├─ audit.py         30 项检查、证据、优先级、分类与综合评分
│  ├─ brief.py         确定性内容简报、建议文案与复制片段
│  ├─ plan.py          四周 30 天行动计划
│  ├─ exporter.py      Markdown / CSV / 摘要文本导出
│  ├─ textutil.py      内容单位、显示宽度、截断与关键词工具
│  ├─ config.py        默认限额与测试专用开关
│  └─ demo/sample-page.html   内置虚构演示样本（非真实商业网站）
├─ web/
│  ├─ index.html       中文 SPA 外壳
│  ├─ styles.css       暖纸色编辑风设计、响应式布局
│  ├─ app.js           原生 JS：表单、渲染、复制与下载（无框架、无构建）
│  └─ favicon.svg
├─ tests/              59 个 unittest（规则、评分、简报/计划、导出、抓取、API 集成）
├─ docs/screenshots/   截图目录（见下方说明）
├─ start.cmd / start.sh
├─ LICENSE（MIT，2026 RankLens contributors）
└─ README.md
```

数据流：`浏览器 → POST /api/analyze → 校验 → [URL 抓取 | HTML | 演示样本] → HTMLParser 抽取 → 检查与评分 → 简报 → 计划 → 导出 → JSON 响应`。服务端不保存报告，不写数据库，不在磁盘缓存页面。

### API

- `GET /api/health`：版本、绑定地址、限额与演示元信息（不含测试开关）。
- `POST /api/analyze`：JSON 请求 → 完整报告 JSON。

```json
{
  "mode": "url",
  "url": "https://example.com/guides/your-article",
  "keywords": ["内容营销", "线索转化"]
}
```

HTML 模式使用 `{"mode":"html","html":"<!doctype html>…","base_url":"https://example.com/page","keywords":["…"]}`；演示模式使用 `{"mode":"demo","keywords":[]}`。关键词可以是数组或带 `, ， ; ；`/换行分隔的字符串。省略演示模式的关键词时使用内置的三个演示词。

成功响应顶层键：`meta`、`source`、`summary`、`categories`、`checks`、`issues`、`facts`、`brief`、`plan`、`exports`（`report_markdown`、`plan_markdown`、`plan_csv`、`summary_text`）。

错误统一为 `{"error":{"code":"…","message":"中文说明","upstream_status":404}}`（`upstream_status` 可选）。常见状态：400 参数/网址无效、403 `blocked_host`、413 超限、415 非 JSON 请求、422 非 HTML/空 HTML、502 上游网络/HTTP/解析错误、504 抓取超时。

## 抓取与安全

- 仅接受 `http://` 与 `https://`；拒绝 `file://`、`ftp://`、`javascript:`、`data:` 等协议和带用户名/密码的 URL。默认忽略环境代理，避免绕过本机网络策略。
- 每次请求（包括每个重定向目标）都重新解析主机并检查**所有**返回地址必须是全局可路由 IP；回环、私有、链路本地、多播、保留、未指定、CGNAT 与 IPv4 映射到回环的地址都会拒绝。
- 连接直接钉定到通过校验的 IP，同时保留原主机名做 Host、TLS SNI 与证书校验，降低 DNS 重绑定窗口；重定向次数独立计数，默认上限 5。
- 默认超时 8 秒、响应上限 1,500,000 字节、最多 5 次重定向、最多 1,200,000 字节 JSON 请求体、原始 HTML 上限 1,000,000 字节；支持 gzip/deflate 解压并对解压后大小再次限额。只接受 `text/html` 与 `application/xhtml+xml`；自动识别响应头/`<meta>` 字符集。
- Cookie、Authorization、浏览器登录态一概不使用；页面里的脚本不会执行（只解析服务端返回的原始 HTML），懒加载、前端渲染 SPA、付费墙后内容不可见。
- 本地服务不提供认证，**请只在可信的本机环境运行，不要把端口暴露到公网或反向代理到不可信用户**。`--allow-private-network-for-tests` / `RANKLENS_TEST_ALLOW_PRIVATE_NETWORK=1` 仅供自动化测试的本地 fixture server；正常启动脚本不会开启。
- HTTP 响应带严格 CSP（`default-src 'self'`、`frame-ancestors 'none'`、`object-src 'none'` 等）、`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer` 与 `Cache-Control: no-store`。前端无内联脚本、无外部字体或 CDN，所有页面文本在 DOM 中以文本节点渲染，避免把被审计页面当成 HTML 注入。

## 测试

测试只使用 Python `unittest` 与临时本机 fixture server，不访问外网、不需要浏览器。

```sh
python -m unittest discover -s tests -v
```

本次实际运行结果（Python 3.12.14，Windows）：

```text
Ran 59 tests in 4.693s
OK
```

59 个测试覆盖：

- 文本工具、HTMLParser 抽取（隐藏标签、主内容范围、alt 缺省与空串、锚点是否在正文、JSON-LD 错误）。
- 标题/摘要、H1、标题跳级、关键词 NA 与密度、内链分类/锚文本、图片 alt、robots/canonical/Schema、E-E-A-T 线索、GEO 直接回答与证据、可读性代理等规则。
- 权重与逐项得分恒等、不适用分母、总分公式、问题排序与一致性、同输入字节级确定性。
- 简报的保留/生成逻辑、建议文案标注、HowTo/Article Schema 选择、内链已有与建议目标区分、复制片段附着、计划四周/占位负责人/优先级映射/无问题页面仍有任务。
- CSV 列与行数、BOM、公式注入保护；Markdown/摘要导出各章节与确定性重建。
- `file://` 与私有/回环/链路本地/CGNAT/IPv4-mapped 地址阻断、URL 凭据/端口校验；本地 fixture 的重定向链与循环、Content-Type、404、空正文、响应字节上限、超时、gzip 与 GBK 解码。
- 本地 RankLens 服务：健康检查、静态资源、CSP 等响应头、路径穿越与 404、HEAD、演示模式 API 与字节级确定性、HTML 关键词归一化、错误 JSON、请求体与原始 HTML 上限、URL 模式端到端（经本地 fixture server、重定向、非 HTML 拒绝与重定向超限）。

另外做过 `node --check web/app.js`（退出码 0）与 `python -m compileall -q ranklens` 的语法检查。界面交互（运行 `python -m ranklens --open`）为人工可验证路径，未纳入自动浏览器测试。

## 限制（请先读）

- **启发式不等于 Google 排名**。本工具不是 Google Search Console、Bing 或任何 AI 平台的官方诊断；分数、类别权重、P0/P1/P2 与 30 天目标仅用于内容排期，不预测、不保证排名、点击、流量、线索或 AI 引用。
- **不执行 JavaScript**。URL 抓取只拿到服务器返回的初始 HTML；客户端渲染、按需加载、交互后才出现的 FAQ、被反爬或登录拦截的页面可能抽不到完整内容。可在浏览器「查看网页源代码」后剪贴渲染后的 HTML，但这种 HTML 不代表搜索引擎抓取结果。
- **不检查页面外因素**：实际索引状态、robots.txt、`X-Robots-Tag`、sitemap 状态、Canonical 是否被搜索引擎采纳、Core Web Vitals、移动端真实渲染、HTTPS、hreflang、外链质量、品牌、竞品与搜索量均未覆盖。
- **长度与可读性只是估算**：标题/摘要的「显示宽度」按字符宽度近似，不等于搜索结果像素级截断；可读性不是 Flesch 或正式中文可读性量表；关键词密度没有排名阈值。
- **E-E-A-T 与 GEO 只识别线索**：作者/日期来自元数据或开头署名的正则/结构识别，可能漏掉模板化或图片署名；不验证作者资历、来源权威与事实真伪；不查询 ChatGPT、Perplexity、Google AI 概览等平台是否实际引用。AI 引用受登录、地区、时间与模型随机性影响，30 天计划里的抽查只能作为小样本观察。
- **Schema 只做 JSON 语法与顶层类型提取**：不验证必填属性、富媒体结果资格或与可见内容的逐字一致性；占位 JSON-LD 不能直接发布。外部链接与数字可能来自导航/页脚或日期，属于「有线索」而非「已核实」。
- **演示数据为虚构**：内置样本的品牌、作者、指标与链接路径仅用于演示审计规则；外部资料链接指向真实网站，但演示站点自身不存在。不要把演示结论当作真实业务建议。
- **仅本机、单用户**：无认证、无并发限速、无持久化或多项目工作区；一个 URL 一次审计，不爬全站。请勿公开暴露端口。

## 截图目录

`docs/screenshots/` 为界面截图预留。当前提交未包含 PNG：构建环境的无头 Chrome 截图超时，按任务要求跳过，以免把不稳定步骤带入仓库。界面无需截图即可运行；启动后访问 `http://127.0.0.1:8765/` 点击「加载演示页面」即可查看完整仪表盘、简报与 30 天计划视图。

## 许可

[MIT License](LICENSE) © 2026 RankLens contributors。


---

<!-- series-index -->
## 同系列：7 个方向，7 个独立仓库

这是「AI 工具 · 7 个方向」系列之一。每个方向拆成独立项目，可以单独下载、运行、反馈：

- [创作 · BrandLoom](https://github.com/weidec/brandloom) — 本地品牌视觉生成工作台
- **营销 · RankLens**（本仓库）— 本地 SEO / GEO 内容审计
- [广告 · AdLoom](https://github.com/weidec/adloom) — 付费投放预算与实验作战室
- [短视频 · ClipWright](https://github.com/weidec/clipwright) — 本地 9:16 短视频剪辑台
- [Agent 智能体 · AgentLoom](https://github.com/weidec/agentloom) — 通用本地 Agent Harness
- [游戏 · LowPoly Lab](https://github.com/weidec/lowpoly-lab) — 游戏低模 3D 资产生成器
- [3D · MeshMint](https://github.com/weidec/meshmint) — 文本 / 图片 → 真实 3D 模型

每个仓库都有自己的 README、测试、许可证与可下载产物；没有把 21 个小工具揉进一个平台。
