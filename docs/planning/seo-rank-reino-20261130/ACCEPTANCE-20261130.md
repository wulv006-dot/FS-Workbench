# 上线与验收记录（2026-11-30）

## 合并与部署

| 项 | PR / 提交 | 部署 | 回滚点 |
|---|---|---|---|
| 方案定稿 | #1418 → 951e9779 | — | — |
| PR-A 后端、指标、告警、推送 | #1419 → 23858bb8（两轮审查；主控补修 7c8ff8be） | SEO 版本 `seo-daily-64b9879a1dbed20d` | `/var/backups/fs-navigation-20261006/nav-20261130T090718Z` |
| 数据连接器（7 个 seo 排名操作） | 在现场目录上合入 #1419 的增量 | 镜像 `sha256:59bed889…`，公开入口校验通过 | `/var/backups/fs-data-connector/seo-reino-23858bb8bec7` |
| PR-B 页面与行动台 | #1420 → 90be367b（两轮审查；主控补修 3cc4fddf） | SEO 版本 `seo-daily-9b9e59acc7177978` | `nav-20261130T093113Z` |
| PR-C 周复盘接入 | #1421 → 41b391b9（两轮审查，第二轮通过） | range_api 改 1 行、`fc_project_review/{api,seo_week}.py`、`review.js`、`index.html` | `nav-20261130T094655Z` |

部署要点：

- 在 187 上用 `git archive` 导出的源码构建；本机 Windows 检出是 CRLF，哈希对不上。
- `details/*` 沿用现场字节。
- 连接器目录只在现场 catalog 上合入增量，不整份替换。
- 周复盘的 `index.html` 是构建产物，只插入一行卡片容器。

## 已读回

- Reino 只读：用 187 上的真实凭据往**临时库**执行一次读取，7 次请求，读回当日 90 个词，桌面和移动全部有效，命中情况与 P0 基线一致；生产库未写入。
- systemd：`fs-seo-web`、`fs-seo-daily.timer`（03:20）、`fs-seo-notify.timer`（09:30）均为 active。`reino.env` 只由 daily unit 加载；`notify.json` 不存在，推送处于关闭状态。
- 真实入口：
  - SEO 监控台显示 4 个页签，默认移动端，带“去 Reino 改词”入口。当前快照是旧代码产出的，排名卡显示“无观测”。
  - 数据连接器 `seo.reino_health` 返回 200。
  - 周复盘页面加载新版 `review.js`，出现排名卡位置；旧归档显示“这份复盘没有排名摘要”。

## 待自然周期验收

1. 2026-12-01 03:20 的首个自然批次：reino 来源发布、能见度和告警生成、页面出现真实排名、深度 20 是否生效（看 `reino-health` 中的 `max_effective_depth`）。
2. 连续 3 晚验收通过后，把 `/etc/fs-seo/config.json` 的 `sources.serp.enabled` 改为 false，停用 Bright Data，经原发布器执行。
3. 钉钉推送：由吴律指定群后写入 `/etc/fs-seo/notify.json`（root 0600）并开启。
4. 技术侧清单见 [TECH-CHECKLIST.md](TECH-CHECKLIST.md)，包括深度 20 是否生效、墨西哥地区映射、单端同步写坏另一端等。

## 已知限制（审查后保留）

- 某一端为空的观测日会被记为完整（Reino 两端同时写入，实测未出现）。
- 行动台账文件丢失后，连续两次轮换会删掉含台账的备份；满 28 天后才补登的动作，GSC 点击变化为空。
- 90 天趋势的历史权重受 GSC 保留期影响；GSC 全角等价词可能召回不全。
- 群名与 webhook 的绑定由管理员核对。
