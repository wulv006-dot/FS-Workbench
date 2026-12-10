# FS 首页多游戏（G1）发布方案

更新：2026-12-10。基线 `origin/main` 661220e5（含 #1544）。

## 开关

| 项 | 内容 |
|---|---|
| 开关名 | `python ui-system/prepare_home_motion.py --multigame` |
| 默认 | 关。不加 `--multigame` 时构建结果与 #1544 一字不差（同一 capture 下 `index.html` SHA 为 `f628d0b9847ac5a976a3e0a3933dd3b8c6d05ce81b5e0511116594197669404a`），线上首页保持现状 |
| 合并的影响 | 只新增文件和构建选项。合并后不需要发布，#1544 按既有流程正常部署 |
| 打开 | 授权发布会话按 #1544 README「构建、发布与回滚」第 1 步取 capture（此时线上首页应已是 #1544 版本 `f628d0b9…`），构建时加 `--multigame`，再跑 `release_ui.py inspect` 和 `release_ui.py apply "$UI_SHA" "$UI_ID"` |
| 回滚 | `release_ui.py rollback "$UI_BACKUP" "$UI_SHA"`，回到打开前的首页字节；后台快照不受影响 |

### 已重建的发布清单（本地 capture，供核对）

| 构建 | 发布前首页 SHA | 候选首页 SHA | 清单 SHA |
|---|---|---|---|
| 默认（开关关） | `267e6ee7…`（#1544 之前） | `f628d0b9…`（= #1544） | `ebd6207e…` |
| `--multigame`，从 #1544 之前 | `267e6ee7…` | `0b921284…` | `80593dcb…` |
| `--multigame`，从 #1544 线上版（12/10 14:26 只读核对） | `f628d0b9…` | `0b921284…`（同上） | `08929f43…` |

清单只有一个目标文件 `/var/www/dashboard/fs-home/index.html`；保护文件为首页壳 `homepage-shell.js`（`15e8003a…`）和 `/var/www/dashboard/index.html`（`5ec1ac5c…`）；`businessWrites:false`、`timersChanged:false`。发布时以当时真实 capture 重建为准，上表只作核对。

## 打开开关时一并做：停掉 #1544 的「今天」每小时预算

多游戏首页只读收口到昨天的快照，不再需要 #1544 每小时 :26 跑的「今天」采集（`home_worker.run` 每轮都抓今天到当前截止，并重算含当天的 `month` 汇总、目标和明细）。#1544 没有单独关「今天」的配置项，代码里 `today` 固定在每轮工作里。G1 不改 #1544 代码，用 systemd drop-in 把定时器改成每天一次，跑在昨天收口之后：

| 项 | 内容 |
|---|---|
| 哪个 timer | `fs-home-precompute.timer`（触发 `fs-home-precompute.service` → `/opt/fs-exact-range-20261001/home_worker.py`） |
| 怎么关 | 新建 `/etc/systemd/system/fs-home-precompute.timer.d/closed-only.conf`：<br>`[Timer]`<br>`OnCalendar=`<br>`OnCalendar=*-*-* 00:26:00`<br>然后 `systemctl daemon-reload` 和 `systemctl restart fs-home-precompute.timer`（只重启 timer，不手动 start oneshot） |
| 效果 | 每天 00:26 一轮：昨天整天收口重抓，发布昨天、近 7 天的 main 和近 7 天的 detail。当轮抓到的「今天」只有 00:00–00:26，可忽略。准入、错峰让出、闭合日分片复用、迟到回看和五段计时日志（queue / admin / order_pages / native_summary / attribution）都是同一份代码，不变 |
| 代价 | 迟到交易的回看从每小时一次变成每天一次；昨天的数在 00:26 那轮发布后才更新 |
| 怎么确认已关 | 1. `systemctl cat fs-home-precompute.timer` 末尾有 `closed-only.conf` 和 `OnCalendar=*-*-* 00:26:00`；2. `systemctl list-timers --all fs-home-precompute.timer` 的 NEXT 是下一个 00:26，不是下一个整点 :26；3. 次日 `journalctl -u fs-home-precompute.service --since today` 只有一轮 `home_cycle`，`published period=today` 的 `sourceCutoff` 不晚于 00:26 |
| 回滚时怎么恢复 | 先恢复每小时，再回滚首页：`rm /etc/systemd/system/fs-home-precompute.timer.d/closed-only.conf`、`systemctl daemon-reload`、`systemctl restart fs-home-precompute.timer`；核 `systemctl cat` 已无 drop-in、`list-timers` NEXT 回到下一个整点 :26；等一轮 `published period=today` 出现后，再执行 `release_ui.py rollback` 回到 #1544 首页，避免旧首页「今天」先显示一小时前的过期快照 |
| 与 #1544 发布命令的关系 | `home_release.py arm-timer / disarm-timer` 只 enable/start/stop/disable timer，不碰 drop-in；drop-in 由打开多游戏的同一发布会话加、回滚会话删 |

## 首发范围（协调方 12/10）

- 热门 5 款 × 昨天／近 7 天／本月四卡：全站昨天、近 7 天已有快照；单游戏和全站本月等 G0-2 的 `summary`、`month-closed`，接上前显示「—」和「该游戏／区间的后台快照接入中（G0-2）」，不发请求。
- 非 FC 游戏站点销售：随 `summary` 上线。
- FC27 走势和平台：近 7 天已有；昨天（24 个整点）和本月等 G0-2 放开。
- 全站贡献排行（按销售额）：昨天、近 7 天等 `main` 加 `games` 维度；本月暂用管理台立项游戏月销售额。
- 全站目标环：直接取经营管理台首页总览卡同一组数。单游戏目标环：管理台口径，截至昨天。
- 非 FC 游戏的毛利走势放到 G2。

快照约定见同目录 `snapshot-contract.md`。

## 待吴律

- 真机（手机）试用：390px 浅色、深色已在 Chromium 截图核对，真机未测。
- 快捷入口里「客户维护」「销售部系统」不在导航注册表，本版没有加。
