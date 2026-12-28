# 方案落地状态（对照 `shanghai-events-mvp/方案与核验报告.md`）

更新日期：2026-11-05。工程主线在 `shanghai-social-site`；MVP 目录保留作证据与合规边界参考。

## 已落地（工程可运行）

| 方案项 | 落地位置 | 说明 |
|---|---|---|
| source 登记 + slots/预算 | `collector/sources.json` | 复核字段、启停、时段、每轮上限 |
| source_record / revision / runs | SQLite | 幂等写入与变更历史 |
| event / occurrence / venue / offer / field_evidence | `ops` + 表 | 公开合格记录映射为规范层 |
| 跨源重复候选 | `ops.duplicate_candidates` | 同日+同地点+标题≥0.88；永不自动合并 |
| 审核决策可撤销 | `decide` + `review-decisions.json` | approve/reject/hold/merge/unmerge |
| 人工审核界面 + 本机 API | `review.html` + `serve-review` | 下载文件或 `POST /decisions` 同步 |
| 主办方投稿 / AI 入队 | `import-json` / `import-ai` | 默认进复核 |
| ETag/304、5xx 退避、429/挑战停源 | `fetch_body` | 条件缓存与失败策略 |
| 日预算 + 文件锁 + 时段过滤 + 任务租约表 | `schedule` / `lifecycle` | 默认 ≤200 请求/日 |
| 黄浦线索 **+ 详情拆分** | `follow_details` + `parse_huangpu_detail` | 正文含活动时间/地点时拆出候选 |
| 活动行生活类筛选源 | `hdx_reading/handmade/sports` | 已启用；EMPTY 记失败不取消既有 |
| 浏览器场馆适配（可选） | `venue_browser` + Playwright | 东艺/大剧院默认 `enabled=false`；需 `--browser` |
| 改期 / 明确取消 / 疑似下架 | `change-feed.json` | 两轮未见不自动删目录 |
| 来源健康告警 | 连续失败≥3、条数腰斩、核心字段缺失>10% | 写入 alerts |
| 近 48h 复核清单 | `verify-upcoming` | 超 24h 未核验则标注原站 |
| 过期归档逻辑 | `archive_expired` | 日期边界结束，不伪造分钟 |
| 缓存 7 天清理 | `cleanup-cache` | 配合 cron |
| 定时安装脚本 | `install-launchd.sh` / `install-cron.sh` | macOS 已可装 LaunchAgent；crontab 备选 |
| 结构验收看板 | `acceptance` / `acceptance-report.json` | 对照方案 11-B 目标，不冒充抽检通过 |

## 仍依赖人工 / 环境（无法单靠代码宣称完成）

| 项 | 说明 |
|---|---|
| 连续 7 天无人值守成功率 ≥95% | 需 cron 实际跑满一周后看日志 |
| 人工抽检准确率 ≥95%、去重 100 对标注 | 编辑运营验收 |
| 浏览器场馆源默认开启 | 需本机安装 Playwright 且站点无挑战后再 `enabled=true` |
| 活动行线上版面长期稳定 | 筛选 URL 已登记；版面变更仍要人工复核 |
| 生产 Sites `DEEPSEEK_API_KEY` | 维护者配置 secret（与采集方案独立） |
| 公网鉴权审核后台 | 刻意不做；仅 127.0.0.1 编辑 API |

## 命令速查

```sh
.venv/bin/python collector/collect.py run --fetch
.venv/bin/python collector/collect.py run --fetch --browser   # 含 Playwright 源
.venv/bin/python collector/collect.py export-board
.venv/bin/python collector/collect.py serve-review            # http://127.0.0.1:8787
.venv/bin/python collector/collect.py verify-upcoming
.venv/bin/python collector/collect.py acceptance
.venv/bin/python collector/collect.py cleanup-cache --days 7
scripts/install-cron.sh          # 安装
scripts/install-cron.sh --remove # 卸载
```
