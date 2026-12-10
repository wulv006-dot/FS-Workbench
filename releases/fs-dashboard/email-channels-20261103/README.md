## Mamba 回调与熔断恢复（2026-12-09 变更）

回调应用按北京时间登记请求。同一请求的原结果只记一次。成功请求按外部抑制 `blocked`、已归属 `accepted`、其余 `ignored` 的优先级分类，HTTP 拒绝记 `rejected`。Nginx 专用 location 继续关闭访问日志。在网关或 HTTP 分发层直接结束的请求不进入这份账。

`mamba_callback_detail_daily(day, code, requests)` 是附加日账。405 记录方法，403 记录鉴权，400 区分长度、媒体类型、JSON、结果数组、事件对象、批次、邮箱、状态、时间戳，503 区分收件人不符和在途回执。鉴权通过且 JSON 可解析后，结果数组无效记 `unclassified_results`；有效数组按声明的状态记 `has_suppression_event` 或 `no_suppression_event`。退信、投诉、两类退订分别按请求记 `has_bounce`、`has_complaint`、`has_unsubscribe`，同请求可以命中多项。信号数包含后来拒绝的请求。新增抑制须通过单行校验，按原表的邮箱、原因和来源主键去重。日账只保留日期、固定代码和数量，旧日账、事件表与抑制表结构均沿用。

### 回调状态与未知值诊断

通过鉴权后，应用逐行校验事件、收件人、批次、状态和时间戳。状态为非空字符串且整行有效时，`delivery`、`open`、`click`、`delay` 和四种抑制状态沿用原有归属及对账逻辑。其他状态（包括 `initial_open`）跳过业务对账，不写事件、抑制记录或退信投诉分子。此类行无需等待在途发送确认。纯未知请求成功返回 HTTP 200，计一次 `ignored`。混批里的已知行决定原请求结果，四种抑制状态继续独立处理。

格式错误保留 HTTP 400。每次 `400_status` 按首个失败事件在同一事务写入一次 `rejected`、一次原原因和一项细分。

| 分项 | 首个状态错误 |
|---|---|
| `status_missing` | 缺少 deliver_status 键 |
| `status_null` | 值为 JSON null |
| `status_empty` | 值为空字符串 |
| `status_non_string` | 值属于其他 JSON 类型 |

含未知行且整批成功时，在同一对账事务计一次 `status_ignored`，并按请求向 `mamba_callback_ignored_status_value_daily(value, day, requests)` 的每个命中桶各加一。完整匹配 ASCII `[a-z_]{1,32}` 的值按原值累计，两个版本都从原枚举子账读取跨日共用的 20 个原值名额。新版首次保留新原值时在原表写一条 requests=0 的占位，同一事务只在忽略子账增加本次请求数。代码回退后，#1537 能识别已占名额，遇到已满额的新值继续归入空串桶。满额后的新值与不满足留存格式的字符串合入空串桶，合法字面值 `other` 单独计数。其他行导致整批拒绝时，忽略值计数随业务对账回滚。重复请求重新计诊断，业务事件和抑制仍按原主键去重。历史 `status_unrecognized` 及 `mamba_callback_status_value_daily` 的原拒绝值计数保留。普通回执接口只提供固定分类，枚举子账仅在服务端做聚合。

本次兼容发布只用下表第一行的回调范围。两次发布可以使用各自合并到 main 的版本，先用 #1537 观察脱敏拒绝分布，再发布 200 兼容。每批以合并提交的 Git blob 为候选，核现场文件及四个保护文件 SHA，执行原发布器 `inspect`。发布前可用 SQLite 在线 backup 从只读源连接生成该时间点的一致副本，存入 187 私有备份目录，校验 `PRAGMA integrity_check`；发布器在锁内备份并复核目标文件的 before SHA，落盘清单及 journal 后才替换。按本批备份和清单 SHA 回退代码，保留继续到达的业务账和诊断计数。

第二批加载后，按下文一小时自然观察取 S、E。核计 `ignored`、`accepted`、`blocked`、`rejected` 和 `status_ignored` 的增量；四类格式错误之和应等于 `400_status` 增量，旧 `status_unrecognized` 和旧枚举子账的 SUM(requests) 增量应为零。按值统计历史拒绝分布时只计 requests > 0 的行，零计数占位只计入已保留值种数。忽略子账按桶统计增量，同请求可命中多桶，纯未知请求与混批均贡献 `status_ignored`。另核 `events` 按状态计数、四种原因的独立抑制记录、已受理发送及同一发送队列口径的退信和投诉分子。无自然样本的分支注明无样本；账本聚合只覆盖应用处理的请求。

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
