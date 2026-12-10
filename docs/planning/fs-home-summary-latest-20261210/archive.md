# MMOEXP 全站闭日 summary 归档

## 选择与消费者

仅匹配经营汇总的默认查询 `mode=summary&profile=MMOEXP&start=D&end=D`。D 是北京已闭合且仍在原保留期内的自然日。认证路由解析后，除日期和读者身份外，键必须与下表完全相同。

| 字段 | 取值 |
| --- | --- |
| profile / grain | MMOEXP / day |
| contractId | admin-paid-order-labelled-supplement-v3-scope-repeat |
| profit_source / profit_site / profit_category | order-shipping-v1 / main / -1 |

Admin 的 requested_scope、effective_scope 均为全部网站、全部游戏、全部国家。Order primary 保留全网站参考值，Shipping 保留 MMOEXP 主站、全游戏、全类目发货汇总。每份归档需通过三个原生来源的窗口、筛选、币种、状态、来源时间及内容校验。必需指标是 Admin 原生订单数与美元销售额、Order 百分比参考率及 Shipping 人民币销售、采购和毛利。真实零和原合同认可的空期分别保留。显式主站已有 `admin_site=266`，其它站点、游戏、profit_basis、国家、小时和多日 selector 均保留原键。

- 登录与读权限沿用入口的 `unified-business/view`。读回时恢复当前读者的 query 和 rangeId。账号本地复购仍由 `range_api.get_range` 的 `attach` 处理。此默认查询缺少独立主站 Admin 选择，本地复购沿原规则返回 `main_site_required`。带个人复购值的旧件不能迁移。
- `archive_jobs.run_once` 使用原后台身份请求原范围。已核验的缓存依原有效期复用，冷读及纠正沿既有调度。专用归档身份是私有存储标签。外部请求只能指定业务筛选。原已知读者的日键保留；合法读者既有多日派生仍逐日取验过的同范围汇总。只有原请求精确到本文的闭合单日子窗口时才可共用日件。
- 管理台 `management_facts.read_query` 调用登录后的默认 summary；只有此精确单日匹配。G1 页面从 `fc-detail/home` 读取已发布投影，首页预计算的 `home_runtime.summary` 直接调用其 Admin、Order reader。两者与此归档有独立状态，清理范围只含本表匹配的版本。
- 源码发布对象是 dashboard-refresh 的 `daily_archive.py`、`live_summary.py` 及 nightly-pipeline 的 `archive_jobs.py`。范围路由沿用现场版本。生产角色、凭据和定时器配置均沿原合同。

## 逐日试运行与切换

在本地隔离副本上先将 `daily_archive.ROOT`、`archive_jobs.ROOT` 指向同一私有测试目录，或沿测试使用 `Archive(root, today)`。以下是既有夜间程序的参数，数据库与 gzip 应来自同一一致性备份；本次只运行了合成测试。每一步的输入均为一个日期。已有目标旧件的日期须显式发布才能切换布局。切换前，自然任务复用原调度读者的归档，必要的新取数沿原调度读者键暂存，其他读者指针保持原值。无目标旧件的新闭日直接由夜间写入唯一服务件。

| 阶段 | 参数 | 验收 |
| --- | --- | --- |
| 盘点 | `--summary-day D` | 只读。核对 verified 中的旧 key、版本、原指针及来源时间。尚未切换时 cleanable 为空。 |
| 发布 | `--summary-day D --publish-summary` | 从各读者当前完整版本选出三源时间分别最新的一份，写成专用对象，并原子切换已有读者指针。原件保留。时间互有先后、同时间内容矛盾或当前版本损坏时保留证据。 |
| 回读 | 再运行 `--summary-day D` | canonical 的 gzip SHA、业务窗口、三源及原读者键回读通过后才列出 cleanable。上线验收还须走实际授权入口核对原读者的范围和数据，检查无权会话拒绝以及各自的本地复购。 |
| 清理 | `--summary-day D --clean-summary CANONICAL_SHA256` | SQLite 写锁内重算该日，再核同一 canonical；只处理已覆盖的版本。旧日期和其它 family 继续沿用原业务日期保留策略。 |

后续正常后台写入的合格纠正版在已提交的当前对象回读成功后清理前一服务版本。替代指针和前一服务件的退休回执在同一事务提交。中断后，同日重复发布或调度复用都会续办已登记的文件操作。仍被指针引用的对象保留。当前件损坏时读路由走原生缺失处理；较早单源或旧读者的对象不能自动冒充新版本。正常任务后来获得全量新原生证据后才可修复，损坏文件保留。历史窗口没有合格版本时，迁移命令只给出结果，真实来源仍归原有调度控制。已观察到的原生拒绝会按该闭日保存在私有归档，进程重启后仍阻止旧数据回放。调度身份的拒绝另按其身份记录。每日和历史两条调度沿既有退避原生复查；只有拒绝之后完成的三源新证据才能恢复。普通上游不可用仍沿原过期/陈旧结果规则。

## 回退与证据

发布前保留同一时点的旧程序、SQLite 一致性备份，以及计划涉及日期的旧 gzip 和预览清单。恢复按日、精确 key 和原 version 处理。先用隔离副本校验 gzip 与版本 SHA，再从备份恢复该日原 objects、versions 和原 latest 映射，核原读者能读回后再回退程序。对生效后新增的闭日，先记录并保全新的合格数据。整库替换会覆盖其它正常任务的并发写入。完成物理清理后的旧原件恢复依赖备份。

协调人 2026-12-10 的只读盘点为 100 个闭日、385 份旧版本和 130 个 actor 最新指针。255 份已是同一读者的旧版，其余最多 30 个跨读者指针需随日切换。7 日的三源最新版来自当前调度身份之外。这些是原始盘点数，本 PR 尚未对生产原件运行新预览或做物理清理。
