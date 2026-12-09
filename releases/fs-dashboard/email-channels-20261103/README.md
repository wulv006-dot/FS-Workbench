## Mamba 回调与熔断恢复（2026-12-09 变更）

回调应用按北京时间登记请求。同一请求的原结果只记一次。成功请求按外部抑制 `blocked`、已归属 `accepted`、其余 `ignored` 的优先级分类，HTTP 拒绝记 `rejected`。Nginx 专用 location 继续关闭访问日志。在网关或 HTTP 分发层直接结束的请求不进入这份账。

`mamba_callback_detail_daily(day, code, requests)` 是附加日账。405 记录方法，403 记录鉴权，400 区分长度、媒体类型、JSON、结果数组、事件对象、批次、邮箱、状态、时间戳，503 区分收件人不符和在途回执。鉴权通过且 JSON 可解析后，结果数组无效记 `unclassified_results`；有效数组按声明的状态记 `has_suppression_event` 或 `no_suppression_event`。退信、投诉、两类退订分别按请求记 `has_bounce`、`has_complaint`、`has_unsubscribe`，同请求可以命中多项。信号数包含后来拒绝的请求。新增抑制须通过单行校验，按原表的邮箱、原因和来源主键去重。日账只保留日期、固定代码和数量，旧日账、事件表与抑制表结构均沿用。

### 回调状态拒绝诊断

回调状态诊断按请求的首个失败事件计数。每次 `400_status` 在同一事务写入一次 `rejected`、一次原原因和一项细分。

| 分项 | 首个状态错误 |
|---|---|
| `status_missing` | 缺少 deliver_status 键 |
| `status_null` | 值为 JSON null |
| `status_empty` | 值为空字符串 |
| `status_non_string` | 值属于其他 JSON 类型 |
| `status_unrecognized` | 批次和收件人均匹配，非空字符串未命中允许表 |

最后一类另写 `mamba_callback_status_value_daily(value, day, requests)`。完整匹配 ASCII `[a-z_]{1,32}` 的值按原值累计，全表保留期间合计最多 20 个不同值。满额后已有值继续累计，其他新值及格式不符的值合入同一桶，以空串存储。合法字面值 `other` 和这个桶各自计数。普通回执接口只提供固定分类。枚举子账限服务端聚合核对，导出或交接只报告数量。

此诊断单独发布时，沿下表第一行的回调范围对合并提交的 `email_channels.py` 执行原发布器 `inspect`。回退同一文件时使用本次清单和备份，保留原账及新子账。读取自然样本时，取加载成功后的 S、E 两次只读聚合差额，先核五类合计等于新增 `400_status`，再核子账全部 `SUM(requests)` 增量等于新增 `status_unrecognized`，单列其他桶与保留值种数。历史行没有细分，区间内未出现的分支注明无自然样本。重复推送按请求重新计数。

### 发布、读回与回退

| 原发布器和范围 | 合并提交中的源 | 187 目标与运行时加载 |
|---|---|---|
| 本目录 `deploy/v3/release_email.py`，`email-channels-callback-20261206` | `source/email_channels.py` | `/opt/marketing-worker/email_channels.py`，发布器重启 `marketing-worker.service` |
| 相邻 `hermes-customer-lifecycle-20261019/deploy/customer_zone_delta.py`，`customer-zone-mail-recovery-20261209` | 客户维护目录 `source/maintenance_reminders.py` | `/opt/fs-hermes-fc/maintenance_reminders.py`，发布器重启 `fs-business-range.service`，由客户维护控制器加载 |
| 同一客户维护增量 | 客户维护目录 `frontend/index.html`、`frontend/phase.js` | 分别落入 `/var/lib/fs-navigation-formal-static/customer-maintenance-20261124/` 下的同名文件。首页保留活动导航版本，并引用新版本的 `phase.js` |

从合并提交准备两份清单，先邮件、后客户维护。各自核活动文件的 before SHA 和保护目标，走原锁、CAS、备份和发布日志。保存两份清单 SHA、各自实际备份路径、文件发布后 SHA，以及各自服务的新 PID、启动时间和 active 状态。由已授权管理会话只读打开原邮件配置与客户维护入口，核新脚本版本、三个开关的启用状态及当前熔断清单。如需回退，按反序使用各自原发布器、本批备份和对应清单 SHA 恢复代码及运行时，保留两个 SQLite 账本。旧版读取者继续使用 `mamba_callback_daily`；附加日账和已确认的抑制记录保留。

### 首发后一小时自然观察

在两端加载并读回后记起点 S，满 3600 秒后取 E。每个端点使用同一只读 SQLite 事务，从 `/opt/marketing-worker/_email_private/tests.sqlite3` 读取下列累计聚合，记录实际快照时间及上海日期。两次使用相同表和过滤范围，以 E 减 S。下列查询按全日期累计，跨零点仍涵盖同一窗口。新表尚未由运行时创建时单列“尚未建表”，历史日期没有分项的时段单列“无覆盖”。

```sql
SELECT outcome, SUM(requests) FROM mamba_callback_daily GROUP BY outcome;
SELECT code, SUM(requests) FROM mamba_callback_detail_daily GROUP BY code;
SELECT reason, COUNT(*) FROM external_suppressions
 WHERE source='mamba_callback' GROUP BY reason;
```

报告原四类请求、三类 2xx 合计、各拒绝原因、负面信号请求数、各原因新增抑制记录数。新增记录的单位是邮箱与原因的组合，每种原因内按邮箱去重。若还要核对实际发信受理，在 E 的读事务中按发送账本 `provider='mamba' AND created>=S AND created<E` 分 mode、state 计数；这是窗口内新建发送在 E 的状态。重复回调可有信号而无新增抑制。完备窗口没有事件填 0，并注明该分支无自然样本。缺快照或存在运行中断时注明覆盖缺口。全程仅取聚合，不发送邮件、不构造回调、不读取收件人明细。

当前版本及平台阻碍以 [STATUS.md](STATUS.md) 为准；下文为初始配置版本范围。

# FS 邮件通道配置 · 2026-11-03

在既有营销页面启用“邮件营销配置”，接入 Aurora SendCloud 与 MambaSMS 账户配置和指定单邮箱测试。复用原营销 worker、门户登录和实时管理员角色，不改站内广告接口、共享导航及定时任务。

## 当前交付范围

- 两个平台分别保存发件人、回复/测试邮箱及密钥；密钥只写服务器私有目录，读取接口只返回是否配置。
- Aurora 使用按账户地区选定的官方域名；Mamba 使用官方邮件批量接口但测试仅传一个指定邮箱。
- 发送必须显式确认；持久化唯一请求标识，超时或未知结果不会自动重发。平台受理与送达分开，部分成功不得被误认整批成功。
- 未接入客户群发、客户筛选、共享抑制、回调、定时/灰度调度和订单归因。这些仍属于附件后续需求，不以本次配置接入冒充完成。

## 维护与验证

可编辑源码为 source/ 下的 market_worker.py、email_channels.py 和 marketing.html。页面脚本已包含在HTML中。market_worker.py 基于2026-11-03实际活动文件，仅增加邮件路由分发。

10项隔离测试在Windows与生产同版Linux/Python3.9通过；既有pr-fast调用source/test_email_channels.py。新增脚本Node语法检查通过。线上入口的管理员配置读取、配置保存、密钥保留、匿名403及三个文件SHA读回通过。平台真实投递仍须以测试记录和收件结果为准。

运行入口：/dashboard/modules/marketing/#mail。服务：marketing-worker.service。现有广告功能继续沿用原路径。

## 凭据与数据

生产运行配置在 /opt/marketing-worker/_email_private/channels.json（目录0700、文件0600），测试账本同目录tests.sqlite3。不得复制进Git或交付包。网页登录密码未保存。此仓库不含真实API密钥。

## 发布与回退

沿用既有冻结publisher及双发布锁，deploy/release_email.py只适配三个精确目标，保留版本比较、备份及原子写入；重启仅marketing-worker.service。deploy/manifest.json保存本批三个文件SHA及受保护首页版本。

本批正式暂存：/opt/fs-release-stage/email-channels-20261103-v1。
备份：/var/backups/fs-navigation-20261006/nav-20261103T083000Z。
清单SHA：96be18ff6505fee6e4688322ea5d446b67115b1b70e0e8fe3013d9bfa225d2ce。

回退前核对本批版本无后续改动，然后执行：

    /opt/python39/bin/python3.9 /opt/fs-release-stage/email-channels-20261103-v1/release_email.py rollback /var/backups/fs-navigation-20261006/nav-20261103T083000Z 96be18ff6505fee6e4688322ea5d446b67115b1b70e0e8fe3013d9bfa225d2ce

回退保留私有配置与测试账本，避免丢失凭据或发送幂等记录。不得直接重放本批清单覆盖后续版本。