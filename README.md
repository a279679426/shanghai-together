# 沪上有伴 / shanghai-together

简体中文 · [English](README.en.md)

**通过地图和列表浏览上海兴趣社群及公开活动。**

Shanghai interest groups and community event discovery.

面向希望发现同城活动的用户，仓库包含活动来源采集和展示流程。

## 项目入口

[package.json](package.json)

## 当前范围

活动数据和外部接口按部署环境配置。

---

<!-- catalog-intro-end -->
## 沪上有伴 · 上海公开活动采集与发现

当前为公开、无需登录的上海活动目录。网站使用 `public/catalog.json`，已接通实际采集输出，不再依赖手填 4 条场次。`public/data.js` 只在主数据加载失败时提供显式标注的早期样例，不能当作采集成功。

## 当前批次

2026-11-01：182 条不同来源记录，经核验规则、过期过滤和去重后公开 97 条活动/场次；59 条待核验，26 条已过期，0 条完全重复；另合并了 17 次对同一来源记录的重复观察。数字是该批次快照，会随时间与来源变化。

| 来源 | 公开条数 |
|---|---:|
| Meetup 上海公开列表/社群页 | 23 |
| 上海市政府活动预告 | 25 |
| 中国上海国际艺术节公开节目详情 | 28 |
| 豆瓣上海同城 | 9 |
| 上海图书馆 | 5 |
| 梅赛德斯-奔驰文化中心 | 4 |
| 上海博物馆 | 3 |

兴趣社交 32、文化展览 11、亲子体验 15、演出娱乐 39。兴趣社交仍偏语言、读书和公开国际社群，中文球类及小众社群还需要补源。活动行兴趣参数页没有可解析卡片，明确记为失败，不拿商业大会填充。

## 已实现的采集能力

- 公开 HTML、页面内 JSON / JSON-LD 样式数据提取；不执行页面脚本，不用登录态、验证码规避或未公开签名 API。
- 适配：Meetup、上图、豆瓣、上博、市政府预告、奔驰文化中心、艺术节详情、黄浦文化馆线索；活动行列表适配保留但线上筛选源默认关闭。
- 艺术节按公开 `sessions` 抽取真实具体场次，不把多日节目展开成虚构日历。
- 上海、线下、日期/星期一致性、重复、外地目的地、缺地点、过长场次等检查；亲子单列，未知价格不补免费。
- SQLite：`records` / `revisions` / `runs`，以及规范层 `events` / `occurrences` / `venues` / `offers` / `field_evidence`、审核决策、重复候选、日预算、HTTP 条件缓存、调度锁。
- 跨源重复只生成人工候选（同日+同地点+标题相似），永不自动合并；审核决策可撤销。
- 失败时保留最近合格记录；来源观察超过 72 小时进入待核验；输出大幅缩减时保护已有目录。
- 日请求预算（默认 200）、单域至少 3 秒间隔+抖动、robots 检查、异常域暂停、ETag/304、5xx 退避、429/403/验证码停源、20 秒超时、4 MB 限制、原子替换输出。
- 采集时间取实际 HTTP 响应缓存的保存时间。重复解析缓存不冒充新采集；处理时间另记 `processedAt`。

方案对照与边界见 [PLAN-STATUS.md](PLAN-STATUS.md)；研究原型全文见 `../shanghai-events-mvp/方案与核验报告.md`。

v0.4 起另含：黄浦详情拆分、活动行读书/手工/运动筛选源、改期/取消/疑似下架变更流、来源健康告警、近 48h 复核、缓存清理、结构验收报告、可选 Playwright 场馆渲染、本机审核 API 与 crontab 安装脚本。

## 执行一次真实采集

Python 3.10+，安装 `collector/requirements.txt`。在本项目目录运行：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r collector/requirements.txt
mkdir -p .local/cache
.venv/bin/python collector/collect.py run --fetch --cache .local/cache --db .local/events.sqlite --max-requests 60
```

兼容旧写法：`collect.py --fetch ...` 会自动落到 `run` 子命令。输出为 `public/catalog.json` 与 `public/collection-report.json`。不加 `--fetch` 仅重放缓存。SQLite 与原始 HTML 仅留本地，禁止把页面令牌、成员名单或整篇介绍放入公开目录。

常用子命令：

```sh
.venv/bin/python collector/collect.py export-board
.venv/bin/python collector/collect.py import-json collector/fixtures/submission.json
.venv/bin/python collector/collect.py import-ai path/to/ai-candidates.json
.venv/bin/python collector/collect.py decide --id <id> --action approve|reject|hold
.venv/bin/python collector/collect.py schedule --slot "$(TZ=Asia/Shanghai date +%Y-%m-%dT%H:%M)"
.venv/bin/python collector/collect.py serve-review          # 127.0.0.1:8787 编辑 API
.venv/bin/python collector/collect.py verify-upcoming
.venv/bin/python collector/collect.py acceptance
.venv/bin/python collector/collect.py cleanup-cache --days 7
```

注册源是 `collector/sources.json`（含 `slots` / `max_requests_per_run` / `follow_details` / 可选 `render=playwright`）。缺失 robots 的少量公开事实来源已记录研究复核；这不等于全面复用许可。明确拒绝路径、HTTP 403/429 或验证码均停止对应来源；robots 响应异常不继续。部分站点对网络环境敏感，采集成功率必须看运行报告，不能看 HTTP 200。

当前程序不自动发现政府下一月预告、新的艺术节栏目或全站所有页。新增来源必须先验证页面结构和数据用途，再更新注册表；不是任意 URL 的通用爬虫。浏览器场馆源默认关闭；安装 Playwright 后以 `run --browser` 试用，出现挑战即停。

### 审核台与定时脚本

- 编辑打开 `public/review.html`，加载 `review-board.json`；可下载 `review-decisions.json` 覆盖后 `run`，或先 `serve-review` 再点「同步到本机 API」。硬性屏蔽码即使点通过也不会公开。
- macOS 优先：`scripts/install-launchd.sh`（本机已可安装 LaunchAgent）。Linux 可用 `scripts/install-cron.sh`。`--remove` 卸载。装上后仍需观察满 7 天日志，才能谈「无人值守达标」。

## 验证与发布

```sh
.venv/bin/python -m unittest discover -s tests -v
node --check public/app.js public/review.js
```

本轮采集+运维相关单元测试见 `validation.json`（含日期精度、跨月展期、亲子分类、重复候选、审核门控、规范模型、投稿导入、时段过滤、日预算等）。已检查页面三类筛选、加载更多、来源明细与真实场次详情。

现有 Sites project_id 保存在 `.openai/hosting.json`；后续发布复用它，保持 `public`。通过 Sites 源码工作流保存并发布采集后的静态数据。

## 页面行为

默认活动视图，支持三大类与细分兴趣筛选、关键词、收藏、来源统计、采集时间、详情、原站报名和分批加载。社群目录仅列社区组织，机构来源不冒充兴趣社群。收藏和推荐草稿仍保存在浏览器本机，投稿不上传，也不自动公开。用户无需登录；本站不代付、不代报名。编辑复核使用独立的 `review.html`，不对普通访客冒充已审核后台。

## AI 接入（DeepSeek，服务端）

新增两条真实模型调用路径，不用登录。未配置密钥时界面明确显示“待配置”，不会用关键词规则冒充 AI 回答。

1. `POST /api/ai/recommend`：将自然语言要求与最多150条未结束活动的精简资料发送给 DeepSeek；输出日期、预算、行政区和候选活动ID；服务端再验证ID、原文引文、日期、明确费用和行政区。返回的活动事实与来源链接取自原库。
2. `node collector/ai-extract.mjs <公开页面正文.txt> <HTTPS原文链接> [待核验输出.json]`：对已获准获取的正文提取候选活动，每个字段带原文引文，未知保持空值；只输出待核验文件，不写公开库。此工具供维护者离线运行，没有公开付费写入接口。当前未接自动采集批处理和去重缓存。

### 配置与启动

站点现从静态托管升级为 Vinext + Cloudflare Worker；原页面、收藏和活动目录在 `public/`，采集器默认写 `public/catalog.json`。原 `dist/` 是构建输出，不再编辑。

- 生产：在 Sites 原生环境变量配置中将 `DEEPSEEK_API_KEY` 设为 secret；`DEEPSEEK_MODEL` 可选，默认 `deepseek-flash`。不把密钥写到代码、浏览器、聊天、README或部署清单。
- 本地：复制 `.env.example` 为被忽略的 `.dev.vars`，仅在本机填写密钥。采集 CLI 使用进程环境变量，不自动读取 `.dev.vars`。
- 先安装依赖，再 `npm run db:generate`（仅首次或新增schema），运行已存在的D1本地迁移，最后 `npm run dev`。生产迁移由 Sites 部署流程应用。`d1: "DB"` 是跨实例限流所需的数据库绑定。
- `node --test tests/ai.test.mjs` 验证调用格式、拒绝虚构ID/引文、预算与日期过滤、密钥缺失、匿名访问限流等。测试用模拟模型响应，不代表真实账号联网调用通过。

### 限制和验收

每IP每小时最多5次，全站每天最多100次（UTC桶），每次输出最多4096 token，30秒超时，不自动付费重试。失败请求也占配额。D1原子计数跨实例有效；不记录原始IP、问句或密钥，IP哈希按日变化。普通活动浏览不受影响。

密钥配置状态不等于上游账号已验证；需要配置后人工提交真实问题，核对返回模型、原文和日期，才能验收端到端连接。当前模型语义解析依旧可能错，界面展示“AI理解的要求，请核对”。证据子串校验只能证实原文存在，不能证明语义正确；“独自参加/不饮酒/新手友好/余票”等尚未建立结构化证据，始终提示待确认。模型不会自动新增来源，也不能解决登录墙后的信息缺口。

DeepSeek接口和模型名按[官方 Chat Completions 文档](https://api-docs.deepseek.com/api/create-chat-completion/)及[JSON Output指南](https://api-docs.deepseek.com/guides/json_mode/)实现。仅调用固定官方HTTPS端点，用户不能指定模型服务器地址。
