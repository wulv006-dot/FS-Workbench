# 老客维护与邮件营销升级 · 阶段 0 技术核实

2026-12-06 核对 187。本文时间均为 UTC+8。回调覆盖 11/30 00:00 至 12/06 当晚，最后一天为截至核对时的部分日。发送账本截至 12/06 21:04:02，SQLite 以 `mode=ro` 打开，仅取聚合。

## 1. Mamba 回调、后台群发和重试

**逐日 HTTP 成功和 `batch not recorded yet` 拒收次数均不可回溯。** 187 专用 Nginx location 设有 `access_log off`，错误日志发往 `/dev/null`。通用日志含轮转文件，连同 `nginx.service`、`marketing-worker.service` 的 journal 均未检出相应回调路由或拒收记录。Worker 的请求日志回调为空实现。现有日志没有可用于汇总被拒请求的 `deliver_status`，账本保留的是匹配成功的事件。

| 日期 | HTTP 成功请求 | 未登记批次拒收请求 | 账本去重事件，按事件发生日 |
| --- | ---: | ---: | --- |
| 11/30 | 不可回溯 | 不可回溯 | 0 |
| 12/01 | 不可回溯 | 不可回溯 | 0 |
| 12/02 | 不可回溯 | 不可回溯 | 0 |
| 12/03 | 不可回溯 | 不可回溯 | 0 |
| 12/04 | 不可回溯 | 不可回溯 | 0 |
| 12/05 | 不可回溯 | 不可回溯 | 31（delivery 8、open 14、click 9） |
| 12/06 | 不可回溯 | 不可回溯 | 3（open 3） |

一个请求可携带多条事件，重复推送会被账本去重，事件发生日也可能早于请求收到日。账本事件数无法换算 HTTP 请求数。来源为 187 `/etc/nginx/conf.d/iggm-web.conf:312-323`、Nginx 通用日志与上述 unit journals、线上 `/opt/marketing-worker/market_worker.py:453-455` 及 [仓库对应日志处理](../../../../releases/fs-dashboard/email-channels-20261103/source/market_worker.py#L453)。

- **后台群发是否打到 FS 回调仍待核。** 官方状态报告挂在批量邮件发送 API 文档下。现有 187 日志无法判定后台群发请求是否到达。若回调抵达且校验通过，FS 找不到对应 Mamba 批次和收件人时会返回 HTTP 503。该请求中已尝试插入的事件也会随事务回滚，因此未登记的后台群发事件无法进入 FS 账本。来源为 [批次匹配与事务](../../../../releases/fs-dashboard/email-channels-20261103/source/email_channels.py#L245)、[HTTP 状态映射](../../../../releases/fs-dashboard/email-channels-20261103/source/email_channels.py#L288)、[Mamba 邮件状态报告](https://mambasms.readme.io/reference/邮件状态报告回调)。
- **单个回调异常后有有限重试，目前积压待核。** Mamba 文档列出请求超时 5 秒、异常重试 5 次、按 5 的幂次分钟调度。FS 这条处理路径没有本地回调重试队列。持续收到未知批次可增加供应商侧待重试量，187 现有证据无法量化重试次数和供应商侧积压。来源为 [FS 回调处理](../../../../releases/fs-dashboard/email-channels-20261103/source/email_channels.py#L245)、[Mamba 邮件状态报告](https://mambasms.readme.io/reference/邮件状态报告回调)。

## 2. 回调账本与自动券邮件

来源为 187 `/opt/marketing-worker/_email_private/tests.sqlite3` 的 `sends`、`events` 两表，以下为账本全量聚合。

| provider | state | 发送记录 | mode 构成 |
| --- | --- | ---: | --- |
| aurora | accepted | 1 | 通道测试 1 |
| mamba | accepted | 8 | 通道测试 1、券邮件测试 7 |
| mamba | rejected | 1 | 通道测试 1 |
| 合计 | | 10 | |

| event status | 去重事件数 |
| --- | ---: |
| delivery | 8 |
| open | 17 |
| click | 9 |
| delay | 0 |
| bounce | 0 |
| spam_complaint | 0 |
| list_unsubscribe | 0 |
| link_unsubscribe | 0 |
| 合计 | 34 |

自动券邮件开关于 12/05 19:18:26 开启。以账本的精确启用时间为起点，筛选 Mamba 的 `mode=maintenance_coupon` 发送记录，并用供应商批次与收件人关联事件。至 12/06 21:04:02，发送尝试 **0**、API 受理 **0**、delivery **0**、open **0**、click **0**、bounce **0**，两类退订合计 **0**。测试模式不纳入该批次范围。事件计数按账本去重键聚合，open、click 数为事件次数。来源为 187 `/var/lib/fs-hermes-fc/fs/customer-tracking/tracking.db` 的 `maintenance_email_policy`、[发送与事件表结构](../../../../releases/fs-dashboard/email-channels-20261103/source/email_channels.py#L82)、[券邮件模式和发送入账](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L144)、[开关与候选时间边界](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L275)。

## 3. 发信路径与退订过滤

- FS 通道测试和自动券邮件的 Mamba 请求均无跳过已退订联系人的参数。自动券邮件发送前，根据 FS 自己的事件账本拦截该地址已记录的 `bounce`、`spam_complaint`、`list_unsubscribe` 和 `link_unsubscribe`。来源为 [通道测试请求](../../../../releases/fs-dashboard/email-channels-20261103/source/email_channels.py#L191)、[券邮件请求和本地拦截](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L144)。
- **Mamba 批量发送 API 会否自动跳过其后台已退订联系人，待核。** 官方发送接口说明了退订链接模板、批次状态、受理数量和部分失败详情，未说明按后台订阅状态过滤的契约。FS 回执中认定受理所用的批次状态和接受数量也无法证明该行为。来源为 [Mamba 批量邮件发送指南](https://mambasms.readme.io/reference/集成指南-2)、[通道测试回执判定](../../../../releases/fs-dashboard/email-channels-20261103/source/email_channels.py#L213)、[券邮件回执判定](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L167)。

## 4. 自动邮件与联系效果

**自动券邮件不写 `vip_events.contacted`。** 发信路径写 `sends`，回调写 `events`。联系效果只从带维护客户标识的 `vip_events.contacted` 取样，`email` 渠道来自人工提交的维护反馈。187 按同一入样条件读取到联系事件 **0** 条。来源为 [自动券邮件写入](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L157)、[回调写入](../../../../releases/fs-dashboard/email-channels-20261103/source/email_channels.py#L267)、[反馈入口](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/tracking_controller.py#L503)、[反馈落账](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/vip_maintenance.py#L638)、[联系效果取样](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_contact_effects.py#L25)、187 `tracking.db` 的 `vip_events`。

## 5. 调度状态与下次运行

| 项目 | 187 当前状态 | 下次运行 |
| --- | --- | --- |
| `fs-fc-audience.timer` | `enabled`，`active (waiting)`，尚无触发记录 | 12/07 周一 **06:00:00** |
| Mamba 每周同步 | 开关开启。由 `fs-hermes-fc.service` 内的任务循环每轮结束后等 60 秒再检查。最近一轮正式账本在 12/05 18:11 为 `ready`，`written=77`、`replayed=0` | 12/07 00:00 起进入新一周检查窗口。上周日订单数据视图就绪后才执行，实际时刻待核 |
| 自动券到账邮件 | 开关开启，同服务内循环每轮结束后等 60 秒再检查 | 无固定时间。下轮检查未单独发布时间戳，实际发送取决于合格候选和发信保护 |

`fs-hermes-fc.service` 为 `active (running)`。187 systemd 的 timer 清单未见 Mamba 同步或券到账邮件的专用 timer。方案里的周一约 04:25 未在该任务调度代码中配置。最近正式同步轮的账本写入 77 条，方案记录的是 78 人，这一差异的原因待核。来源为 187 `systemctl list-timers --all`、`systemctl show`、`tracking.db` 策略和同步账本，[循环注册](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/tracking_controller.py#L133)、[循环间隔](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/tracking_controller.py#L348)、[同步周窗口](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_mamba_sync.py#L174)、[周末数据就绪条件](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_mamba_sync.py#L247)、[券邮件发信条件](../../../../releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py#L275)。
