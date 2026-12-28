# 沪上有伴

**简体中文** · [English](README.en.md) · [项目详情](https://a279679426.github.io/shanghai-together.html)

## 一个人在上海过周末，怎么按兴趣找活动和社群？

在上海找一次可以自己去的活动，或者一个能长期参加的兴趣社群。按兴趣浏览、收藏候选，再回到主办方页面核对时间和报名条件。

![社群与活动入口](docs/preview.png)

## 快速开始

用 Python 3 预览静态目录，无需先部署数据库或模型服务。

```sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory public
```

打开 http://127.0.0.1:8080，切换「找社群」和「看活动」，收藏一项再进入「我的收藏」。目录数据来自 `public/catalog.json`。

## 使用说明

静态目录是历史快照。加载失败时页面可能显示早期样例。采集、审核和 AI 查询各有独立服务，静态预览不会更新数据或代办报名。 使用手机浏览时，报名信息以主办方最新通知为准。

## 相关文件

[public/index.html](public/index.html) · [public/catalog.json](public/catalog.json) · [collector/collect.py](collector/collect.py) · [collector/review_server.py](collector/review_server.py) · [详细使用说明](GUIDE.zh-CN.md)
