# FC 闭合周、闭合月按日补片

适用基线为 FS-Workbench `78bd12692cfbb41484ed0db9ed12aad0b8c115a4`，目标为已安装 #1544 和 #1550 的 187 首页。北京昨日、截至昨日的近七日和本月已闭合自然日沿用原选择。月首无闭合月。含今天的 `home=month` 继续使用开放月快照。

## 来源与可发布条件

- 正常 `FCDetails.get` 从 #1550 的 closed 文件及原权限回执读取。预计算前置步骤继续只读归档。原 worker 在已获准的改价让行窗口内串行使用 `Sources.capture`，经共享 Order 会话、原列表和原汇总核实日期。修复成功后在同一窗口调用原 closed publisher，只重新检查 FC 周、闭合月明细。窗口中断时，下一次正常前置步骤可从已提交日片继续。
- 日期、原 revision、完整连续的付款/发货窗口、付款覆盖、原生归属合同、Order 销售额、采购额、原生交易数及明细行数均须吻合。既有平台未归属金额按原口径留空。独立 FC range 日缓存的键不含首页签名。它可以印证同一份已签名事实，或指出需要复核的日期。缺日时，同范围且观察时间足够新的原生整段缓存仍可沿原合同读回。
- 以网站与商户订单号关联付款、原生归属查询和发货，以 delivery ID 独立识别跨日移动。纠正包含冲突的发货日及有时间证据的付款日。两侧可能跨周。未闭合、未知或超出原 38 天保留期的另一侧保持待核。已闭日轮查发现身份消失时，在原 SQLite 内按 revision 记录原日期与身份；新日期未出现前保持待核。修复组的原生金额、行数及身份重新吻合后，一次事务替换日片并清除已核移动。
- 普通读取失败保留原可用版本及其原时间。明确拒权沿原首页撤回协议，原日片、精确范围缓存与历史投影都不能解除撤回。原生授权恢复沿用既有流程。

## 兼容准备

本次更改了 #1544 哈希输入中的 `home_source.py`、`home_worker.py`，以及 #1550 单独哈希的 `home_closed.py`。生产签名须按安装字节生成。`closed_day_migration.py` 只在新的私有目录中生成离线候选，输入为同一时点的完整只读状态副本和两个安装清单目录。

1. 将旧安装的 `fc_detail_config.json`、`fc_detail.py`、脚本中 `NATIVE` 的 15 个文件和 `CLOSED` 的两个文件按文件名摊平到 BEFORE。外部的 `channel_cost_source.py` 取 /opt/fs-hermes-fc，`collector.py` 与 `primary_fields.py` 取 /opt/fs-transaction-snapshot，其余取 /opt/fs-exact-range-20261001。包括现场 overlay 生成的 `admin_summary.py`。AFTER 复制同一组实际输入，仅替换本 PR 三份安装字节。三组前后 SHA-256 在脚本的 `REVIEWED`，清单中的其它文件逐字节相等才可继续。
2. SRC 是业务范围根的一致性副本，含 `fc-home/inputs.sqlite3`、`fc-home/published.sqlite3`、`fc-home/closed/` 及现有 `fc-detail/` 原生缓存。保留数据库、权限回执和程序原件。部署负责人在原 worker 锁、维护准入与既有发布器下冻结本次切换，先核查已排队及在读的 FC、summary 和 native 原请求。等待原 ID 完成并落盘。进程内仍有未恢复的 FC 拒权记录、待完成原回执或无法证明已排空时，保留原进程和原入口。
3. 在安装了本任务候选模块的隔离环境运行以下命令。OUT 是 SRC 外侧全新的私有目录。逐一比对输出的 sourceRevision、targetRevision 与两侧实际 `home_snapshot.signature(config)`，两项 closed revision 与两侧 `home_closed_store.projection_revision`。所有观察时间、快照 ID、selector、范围和拒权逐项验收。只有 `withheld=0` 或逐项确认待核原因及旧值展示影响后才能决定切换。

```sh
python closed_day_migration.py --before BEFORE --after AFTER --source SRC --output OUT/fc-home
```

4. 两份 SQLite 都使用 backup API 导出。新 revision 的日片沿用旧 revision 的原始载荷和 cutoff，旧 revision 日片保留至原到期日。开放范围、昨日和 summary 沿用原载荷、发布时间、失败及撤回；闭合周/月 FC 明细另从同范围来源重放并比对完整四平台数据，不匹配的候选保留待核。已受理 FC range、原导出 ID 及通用 native 完成文件继续使用原目录。首次正常 worker 依原 cutoff 增量执行。
5. 迁移和回退均先用原 native revision 调用 #1550 的 `source_receipts`，合并 `closed/source-receipts.json` 与 `published.sqlite3` 的有效见证。分别核对主汇总的 yesterday/main、FC 明细的 today/detail 和 FC 汇总的 month/goal。候选回执保留各来源原有的 end、授权成功时间 at 和撤权原因 denied，SQLite 日后按原期限清理时仍有效。原文件缺失但库中有见证时，候选也写入回执。原文件 revision 不符时终止。切换前从原入口逐项对照已有 403 的原因及已有 200 的 sourceVersion、publishedAt、覆盖和到期日。
6. 总司令确认事项 60 并合并后，由唯一发布者从已合并版本准备原发布器清单。仅替换三个运行文件和该次迁移生成的两份数据库、closed 投影及来源回执。保持源目录的服务身份、访问模式和原 worker.lock。源版本或状态自取副本后发生变化时重新取一致性副本。切换和恢复期间禁止新旧读写进程交叉使用不同版本的文件。首次从原授权入口核周、闭合月、开放月及拒权，随后等正常闭合轮次核对逐日原生销售、采购、行数、最终覆盖和四平台卡片。

## 回退

以切换后的最新一致性副本为 SRC，沿相同发布锁和准入在新 OUT 执行上面的命令并追加 `--rollback`。回退由当前新 revision 生成旧读取键，携带最新撤回回执和已验证纠正。存在旧代码无法表达的待核移动时，离线回退会明确报错；保留当前程序与拒权，先对原日期和身份完成对账。旧程序可能重新产出错误的归属，故回退切换前还须从旧入口对照最后的已核版本。证据仍有冲突时保持当前可用程序。只恢复同次清单并读回，原始全库备份用于取证，不能覆盖后续的其他正常业务写入。离线候选准备中断时从原一致性副本生成新目录。

## 本地回放

Windows、Python 3.9，合成输入和离线 Admin / Order 应答。完整闭合月回放使用 30 天、3,000 个付款订单和 3,000 笔发货。普通前置发布加入口回读耗时 0.661 秒，FC 明细上游请求为 0，发货毛利为 ¥123,000。以下修复耗时包含本机 worker 和同轮重新发布。其它开放月正常 summary 在夹具内模拟，计数只覆盖本任务的 FC 明细读取。

| 事件 | 重读日期 | 离线 Admin | Order 明细页 | Order 汇总 | 秒 |
| --- | --- | ---: | ---: | ---: | ---: |
| 同日付款、发货归属修订 | 10 月 25 日 | 15 | 1 | 1 | 0.096 |
| 付款、发货分日 | 10 月 25、28 日 | 32 | 2 | 2 | 0.089 |

两例各保留 1 个付款订单、USD 20、1 笔发货、销售 ¥120、采购 ¥79、毛利 ¥41，逐日对账并核完整 7 天和 30 天。187 一日 60–100 次、2–6 分钟是任务提供的业务量估计。本阶段没有生产采集、部署或自然周期结果。
