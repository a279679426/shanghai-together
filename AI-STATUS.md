# 大模型接入状态

已实现：DeepSeek服务端调用、免登录自然语言推荐、事实引文校验、日期/预算/区域复核、跨实例限流，以及供维护者使用的活动正文提取工具。

本地：本会话已用 `.dev.vars` 完成真实 DeepSeek 调用冒烟。生产 Sites 的 `DEEPSEEK_API_KEY` 仍需维护者写入 secret 并重新部署。

采集侧 AI 候选：`collector/ai-extract.mjs` → `collect.py import-ai` 进入复核队列，须人工通过后才可能公开。方案工程全集对照见 [PLAN-STATUS.md](PLAN-STATUS.md)。
