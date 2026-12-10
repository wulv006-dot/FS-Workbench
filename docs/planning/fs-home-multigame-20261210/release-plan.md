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

多游戏首页只读收口到昨天的快照，不再需要 #1544 每小时 :26 跑的「今天」采集（`home_worker.run` 每轮都抓今天到当前截止，并重算含当天的 `month` 汇总、目标和明细）。#1544 没有单独关「今天」的配置项，代码里 `today` 固定在每轮工作里。做法是用 systemd drop-in 把定时器改成每天两轮（协调方 12/10）：00:26 出昨天的首版，06:26 只补 00:26 失败或没完成的部分，不覆盖已成功的结果。G1 不改后台代码。

| 项 | 内容 |
|---|---|
| 哪个 timer | `fs-home-precompute.timer`（触发 `fs-home-precompute.service` → `/opt/fs-exact-range-20261001/home_worker.py`） |
| 怎么关 | 新建 `/etc/systemd/system/fs-home-precompute.timer.d/closed-only.conf`：<br>`[Timer]`<br>`OnCalendar=`<br>`OnCalendar=*-*-* 00:26:00`<br>`OnCalendar=*-*-* 06:26:00`<br>然后 `systemctl daemon-reload` 和 `systemctl restart fs-home-precompute.timer`（只重启 timer，不手动 start oneshot）。空的 `OnCalendar=` 先清掉原来的每小时设置，187 的 systemd 219 支持（已只读核对 man 页） |
| 00:26 那轮 | 昨天的明细输入此前只抓到前一天 00:26，被判为未收口（落盘截止的日期还是昨天），整日重读到今天 00:00；昨天、近 7 天的 main 是新日期键，首次发布。当轮的「今天」只抓 00:00–00:26，可忽略 |
| 06:26 那轮 | 只补 00:26 失败的部分（main 带 failure，或明细输入未收口），这些会重取；00:26 已成功的不重取，原因有两处：main 在 12 小时内发布过就跳过，昨天的明细已整日全读，不进入重读列表。06:26 现在只算失败补跑，不能当作昨天已整日重读。**待评估、未启用**：06:26 整日重抓昨天、补迟到交易（`FS_HOME_CLOSED_RECHECK` 方案），由突击队队长单独评估 |
| 怎么判断收口 | 后台：某格的来源 `period.end` 等于今天 00:00（近 7 天、本月同样以今天 00:00 为止），且明细的每个日分片都整日全读，才发布为该日期键的版本。页面：按快照自己的 `period.end` 标「收口至 MM-DD」；当天的键还没有版本时（`not_ready`、503、超时），保留同一游戏、同一区间的上一版，并标它自己的收口日期和「已过期」（MERGED §8 第 7 条） |
| 06:26 覆盖 00:26 的条件 | 只在 00:26 该格失败或没完成时：06:26 重取成功，且来源 `period.end` 为今天 00:00，就发布为该日期键的版本。00:26 已成功的格，06:26 不动它。06:26 也失败时只记 failure；如果有同键版本，页面照常显示它，否则保留上一版并标收口日期 |
| 不变的部分 | 准入、错峰让出、闭合日分片复用、迟到回看和五段计时日志（queue / admin / order_pages / native_summary / attribution）都是同一份代码 |
| 代价 | 迟到交易回看从每小时一次变成按闭合日轮换（每轮最多回看一个全读超过 24 小时的最早闭合日）；昨天 00:26 之后到账的迟到交易，要等后续回看轮到该日才计入；昨天的数最早在 00:26 那轮发布后更新 |
| 怎么确认已关 | 1. `systemctl cat fs-home-precompute.timer` 末尾有 `closed-only.conf`，里面是两行 `OnCalendar`（00:26、06:26）；2. `systemctl list-timers --all fs-home-precompute.timer` 的 NEXT 是下一个 00:26 或 06:26，不是下一个整点 :26；3. 次日 `journalctl -u fs-home-precompute.service --since today` 只有两轮 `home_cycle`（00:26、06:26），`published period=today` 的 `sourceCutoff` 不晚于对应轮次的启动时刻 |
| 回滚时怎么恢复 | 先恢复每小时，再回滚首页：删除 `/etc/systemd/system/fs-home-precompute.timer.d/closed-only.conf`，`systemctl daemon-reload`，`systemctl restart fs-home-precompute.timer`；核 `systemctl cat` 已无 drop-in、`list-timers` NEXT 回到下一个整点 :26；等一轮 `published period=today` 出现，再执行 `release_ui.py rollback` 回到 #1544 首页，避免旧首页「今天」先显示几小时前的过期快照 |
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
