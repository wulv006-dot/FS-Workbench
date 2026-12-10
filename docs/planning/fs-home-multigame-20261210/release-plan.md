# FS 首页多游戏（G1）发布方案

更新：2026-12-10。基线 `origin/main` 661220e5（含 #1544）。

## 开关

| 项 | 内容 |
|---|---|
| 开关名 | `python ui-system/prepare_home_motion.py --multigame` |
| 默认 | 关。不加 `--multigame` 时构建结果与 #1544 一字不差（同一 capture 下 `index.html` SHA 为 `f628d0b9847ac5a976a3e0a3933dd3b8c6d05ce81b5e0511116594197669404a`），线上首页保持现状 |
| 合并的影响 | 只新增文件和构建选项。合并后不需要发布，#1544 按既有流程正常部署 |
| 打开 | 先完成下文「切换前验收与调度前提」①②，再由授权发布会话按 #1544 README「构建、发布与回滚」第 1 步取 capture（此时线上首页应已是 #1544 版本 `f628d0b9…`），构建时加 `--multigame`，再跑 `release_ui.py inspect` 和 `release_ui.py apply "$UI_SHA" "$UI_ID"` |
| 回滚 | `release_ui.py rollback "$UI_BACKUP" "$UI_SHA"`，回到打开前的首页字节；后台快照不受影响 |

### 已重建的发布清单（本地 capture，供核对）

| 构建 | 发布前首页 SHA | 候选首页 SHA | 清单 SHA |
|---|---|---|---|
| 默认（开关关） | `267e6ee7…`（#1544 之前） | `f628d0b9…`（= #1544） | `ebd6207e…` |
| `--multigame`，从 #1544 之前 | `267e6ee7…` | `5fc459e4…` | `345b3a71…` |
| `--multigame`，从 #1544 线上版（12/10 14:26 只读核对） | `f628d0b9…` | `5fc459e4…`（同上） | `1fc00724…` |

清单只有一个目标文件 `/var/www/dashboard/fs-home/index.html`；保护文件为首页壳 `homepage-shell.js`（`15e8003a…`）和 `/var/www/dashboard/index.html`（`5ec1ac5c…`）；`businessWrites:false`、`timersChanged:false`。发布时以当时真实 capture 重建为准，上表只作核对。

## 切换前验收与调度前提（突击队队长 12/10）

### ① 最低覆盖逐格对账

合并时保持多游戏开关关闭。切换前，187 用正常登录角色，在候选入口逐格对账。

| 范围 | 内容 |
|---|---|
| 四卡 | 全站及 FC27、D4、POE2、WoW Forever、Aion2，各看昨天、近七个完整日、本月一日至昨天，共 18 格、72 个四卡指标 |
| 站点销售 | 四个非 FC 游戏 × 三档，共 12 格 |
| FC27 | 三档的走势及三平台明细；昨天按小时，00–23 时共 24 点 |
| 全站排行 | 三档都按已付款销售额排。热门五款加其他游戏的合计，要与同一次 Admin 返回的总额对平到美分 |
| 全站目标环 | 实绩、目标、覆盖款数，与同角色、同月、同截止的管理台核对 |
| 单游戏目标 | 核对目标与实绩是同一版（`facts.targetVersion`） |
| 与旧「昨日经营」对读 | 按相同口径直接对读：用新页全站「昨天」四卡下方「其中 MMOEXP 主站」那一行的销售额、订单数、预估毛利，对旧首页「昨日经营」的三个数（都只算 MMOEXP 主站 www.mmoexp.com）。全站四卡本身是全部网站口径，比旧首页多出其他站点，两者本来就不同，不拿来直接对读 |

每格都要记录：
- 来源版本；
- 实际起止和截止；
- 页面值和差额。

来源确认是零的，以及按业务规则留空的，各记一条原因。还没接数或还没对账的格，继续等预热。

### ② 冷开、月初、默认入口

- 冷开候选入口：昨天尚未收口时，显示上一份有效闭合版和它实际的日期；首页、排行和复制摘要三处一致。
- 月初：本月还没有闭合日时，显示原因和上月入口。
- 默认是全站·昨天；旧的 `range=today` 链接回落到昨天。

完成最低覆盖和读回之后，才可以切换真实首页；切换后再从正常入口复读一次。

### ③ 调度单列

1. 先向总司令报告：哪些入口和作业实际在用「今天」的小时快照，以及含今天的月版。
2. 确认没有其他消费者后，再关闭对应预算。关闭时保留闭合分片复用、改价优先和五段日志。

注意：
- 只把 timer 改成 00:26/06:26，只是降低频率，不能当作已停采的证明；要核对实际作业和日志。
- 06:26 那轮只补失败或未完成的部分；强制整日重抓另行评估。

下一节是改 timer 的具体做法，必须先完成本节第 1、2 步才能执行。

## 调度做法：停掉 #1544 的「今天」每小时预算（须先满足上文③）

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

### G0-2 后台增量

`home_closed.py` 对已发布 native 原件、FC 已闭日分片及同区间整份原件作只读预检。单游戏三档使用本游戏的整段 Admin / Order 数据。全站排行只使用同份 Admin 的 games，原已发布主卡任一来源读时较新就保留该份主卡；此时排行可能仍缺。FC 缺冲突后的完整整段时保留具体缺口。#1548 负责默认 MMOEXP 单日 summary 归档的统一与迁移，增量不运行其候选或清理旧件。

1. 独审、CI 和合并完成后，由既有发布会话运行 `python releases/fs-dashboard/fc-detail-analytics-20261012/home-deploy/home_closed_release.py prepare STAGE`。清单含 3 个后端 Python 文件及现役 oneshot 的服务文件，保护现役首页和 #1544 worker。上线前用旧发布 journal 核 187 的当前文件摘要，按 #1544 流程私有传输并运行 `home_closed_release.py inspect`。
2. 在共享 range 空闲时按既有发布锁运行 `home_closed_release.py apply --approved-manifest-sha SHA --release-id ID`。待 range 空闲再重载 systemd 和重启 `fs-business-range.service`。保留现役 timer 的时点和启用状态，由原 :26 作业先检查改价准入并本地发布，随后运行原 #1544 作业。预热使用同一把单实例锁、维护读锁及准入复查，业务上游请求为 0；从日志记录 `closed_cycle`、`closed_waiting` 和 `closed_published`。
3. 已登录的普通 range 入口只读按游戏、期间、part 原子替换的聚合包。先核 `sourceVersion`、实际起止、`sourceCutoff`，再逐格对同版。冷开跨日退回上一份合格包时返回 `retained=true` 及其原北京 `sourceAnchor`。月初本月空白。沿用原页面读取当时的权限与撤回结果。逐格发布与正常入口对账完成后再更新候选前端的就绪格。G1 正式开关仍按本方案单独验收。
4. 如需回退，由同一发布会话用原备份和批准清单运行 `home_closed_release.py rollback --backup BACKUP --approved-manifest-sha SHA`，按上述空闲条件重载 systemd、重启 range 并核原入口。已落盘私有分片、原版发布库及调度时间维持原状。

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
