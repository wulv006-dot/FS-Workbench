# 十条旧 PR 的归档清单

整理日期为 2026-12-10，核对主线 `a83cc05819a02d4472381fd8f9ccc7288049a77e`。本页按旧 PR 查阅历史决定、缺失的验收记录与本次本机测试。历史金额、菜单、权限、定价设计和主机状态均以各记录日期为限。

| 原 PR | 归档内容 | 本次处置或验证范围 | 最终仓库路径 |
| --- | --- | --- | --- |
| [#1510](https://github.com/wulv006-dot/FS-Workbench/pull/1510) | 互动日报口径、统计去重与覆盖 | 2 项通过 | [opt/mmoexp-fc-community/docs/INTERACTION-STATS.md](../../../opt/mmoexp-fc-community/docs/INTERACTION-STATS.md)<br>[opt/mmoexp-fc-community/tests/test_interaction_stats.py](../../../opt/mmoexp-fc-community/tests/test_interaction_stats.py) |
| [#1458](https://github.com/wulv006-dot/FS-Workbench/pull/1458) | Gallery 私密报价卡的两个标签与完整 URL | 32 项报价面板测试通过 | [opt/mmoexp-fc-community/tests/test_quote_panel.py](../../../opt/mmoexp-fc-community/tests/test_quote_panel.py) |
| [#1285](https://github.com/wulv006-dot/FS-Workbench/pull/1285) | 追加两笔狂欢看板/GA4 发布回执 | 追加前两个发布号均缺失；原条目逐字节保留 | [releases/fs-dashboard/campaign-analytics-20261023/DELIVERY.md](../../../releases/fs-dashboard/campaign-analytics-20261023/DELIVERY.md) |
| [#988](https://github.com/wulv006-dot/FS-Workbench/pull/988) | 隐私迁移、历史验收与合成归档工具 | Linux 合成回放 7 + 8 项通过 | [docs/archive/old-prs-20261210/pr-988-privacy.md](pr-988-privacy.md)<br>[opt/mmoexp-guardbot/archive/pr-988/archive-journals.cjs](../../../opt/mmoexp-guardbot/archive/pr-988/archive-journals.cjs)<br>[opt/mmoexp-guardbot/archive/pr-988/archive-text-logs.cjs](../../../opt/mmoexp-guardbot/archive/pr-988/archive-text-logs.cjs)<br>[opt/mmoexp-guardbot/archive/pr-988/test-journal-archive.cjs](../../../opt/mmoexp-guardbot/archive/pr-988/test-journal-archive.cjs)<br>[opt/mmoexp-guardbot/archive/pr-988/test-text-archive.cjs](../../../opt/mmoexp-guardbot/archive/pr-988/test-text-archive.cjs) |
| [#972](https://github.com/wulv006-dot/FS-Workbench/pull/972) | 12 款游戏与 Other Games 的角色、两套专测 | 公开欢迎通过；13 项角色导航与主线冲突，保留文档 | [docs/archive/old-prs-20261210/pr-972-roles.md](pr-972-roles.md)<br>[opt/mmoexp-guardbot/tests/test-public-welcome.cjs](../../../opt/mmoexp-guardbot/tests/test-public-welcome.cjs) |
| [#586](https://github.com/wulv006-dot/FS-Workbench/pull/586) | 三块失败隔离设计与八项热修 | 保留第 7 项未验、第 8 项无效及原回滚边界 | [docs/archive/old-prs-20261210/pr-586/DECOUPLE-DESIGN.md](pr-586/DECOUPLE-DESIGN.md)<br>[docs/archive/old-prs-20261210/pr-586/HOTFIX-REGISTER-20261028.md](pr-586/HOTFIX-REGISTER-20261028.md) |
| [#1315](https://github.com/wulv006-dot/FS-Workbench/pull/1315) | MLB26 补采回执与只读预览 | 已停试点；原记录及未验事项 | [docs/archive/old-prs-20261210/pr-1315-mlb-preview.md](pr-1315-mlb-preview.md) |
| [#1308](https://github.com/wulv006-dot/FS-Workbench/pull/1308) | SBC/Packs 同操作回执与站点绑定 | 已停试点；46 项合成及 4 项既有取价验证属原时点 | [docs/archive/old-prs-20261210/pr-1308-sbc-receipts.md](pr-1308-sbc-receipts.md) |
| [#1180](https://github.com/wulv006-dot/FS-Workbench/pull/1180) | FC27 单人试点与周榜授权缺口 | 已停试点；保留脱敏回执、领取 1 使用 0 和未验项 | [docs/archive/old-prs-20261210/pr-1180-weekly-prize.md](pr-1180-weekly-prize.md) |
| [#894](https://github.com/wulv006-dot/FS-Workbench/pull/894) | Hermes 插件范围、187 源码盘点与当时验收 | 已停；数字及状态只对应 2026-11-07 | [docs/archive/old-prs-20261210/pr-894-hermes-codegraph.md](pr-894-hermes-codegraph.md) |

## 可重跑的检查

FC 模块使用其 `requirements.txt` 固定的 discord.py；在 `opt/mmoexp-fc-community` 下运行以下两项。Gallery 校验从私密报价卡读取两个按钮的标签和完整商店地址。

```sh
python -B -m unittest discover -s tests -p test_interaction_stats.py -v
python -B -m unittest discover -s tests -p test_quote_panel.py -v
```

以下命令从仓库根执行。公开欢迎使用 GuardBot 锁定的 discord.js，可用 `NODE_PATH` 指向该依赖的本地安装。两套日志回放使用 Linux 临时文件系统和合成记录。专测自行准备所有路径与临时密钥，调用当前主线的存储适配器。

```sh
node opt/mmoexp-guardbot/tests/test-public-welcome.cjs
node opt/mmoexp-guardbot/archive/pr-988/test-journal-archive.cjs
node opt/mmoexp-guardbot/archive/pr-988/test-text-archive.cjs
python tools/knowledge_directory.py --check
```

## 来源

每条 PR 均通过 GitHub PR 元数据和 `refs/pull/<编号>/head` 核实最终提交。下列链接固定到该提交中的源路径，右列为 Git blob 对象 ID。含实采或离线断言数的作者回执见对应 PR 的说明。脱敏摘要只保留其证明范围。

### PR 1510

[#1510](https://github.com/wulv006-dot/FS-Workbench/pull/1510) · 最终 head [`780e7f9d9324118a16ce27520f31f73393013b12`](https://github.com/wulv006-dot/FS-Workbench/commit/780e7f9d9324118a16ce27520f31f73393013b12)

| 源路径 | Blob |
| --- | --- |
| [opt/mmoexp-fc-community/docs/INTERACTION-STATS.md](https://github.com/wulv006-dot/FS-Workbench/blob/780e7f9d9324118a16ce27520f31f73393013b12/opt/mmoexp-fc-community/docs/INTERACTION-STATS.md) | `935fb6a93ef2bcb3d48c7ee0f4a1f5b5348a5344` |
| [opt/mmoexp-fc-community/tests/test_interaction_stats.py](https://github.com/wulv006-dot/FS-Workbench/blob/780e7f9d9324118a16ce27520f31f73393013b12/opt/mmoexp-fc-community/tests/test_interaction_stats.py) | `127e66432824616b2aa9dedebfb62d982dc9987e` |

### PR 1458

[#1458](https://github.com/wulv006-dot/FS-Workbench/pull/1458) · 最终 head [`502f93d727618aee8663f463c4439c96e5cdd1ac`](https://github.com/wulv006-dot/FS-Workbench/commit/502f93d727618aee8663f463c4439c96e5cdd1ac)

| 源路径 | Blob |
| --- | --- |
| [opt/mmoexp-fc-community/tests/test_quote_panel.py](https://github.com/wulv006-dot/FS-Workbench/blob/502f93d727618aee8663f463c4439c96e5cdd1ac/opt/mmoexp-fc-community/tests/test_quote_panel.py) | `6508663f2b77ae1194a17504e56e0ca8b7e5ccae` |

### PR 1285

[#1285](https://github.com/wulv006-dot/FS-Workbench/pull/1285) · 最终 head [`d69041c9a9e230b80afef7c7779e8fd5ef57f2be`](https://github.com/wulv006-dot/FS-Workbench/commit/d69041c9a9e230b80afef7c7779e8fd5ef57f2be)

| 源路径 | Blob |
| --- | --- |
| [releases/fs-dashboard/campaign-analytics-20261023/DELIVERY.md](https://github.com/wulv006-dot/FS-Workbench/blob/d69041c9a9e230b80afef7c7779e8fd5ef57f2be/releases/fs-dashboard/campaign-analytics-20261023/DELIVERY.md) | `5063516412dca61974c97b28f3aac92c61b6a0af` |

### PR 988

[#988](https://github.com/wulv006-dot/FS-Workbench/pull/988) · 最终 head [`ad593828a54901dd5072442c33922034c0c0011f`](https://github.com/wulv006-dot/FS-Workbench/commit/ad593828a54901dd5072442c33922034c0c0011f)

| 源路径 | Blob |
| --- | --- |
| [docs/ops/mmoexp-privacy-20261111/README.md](https://github.com/wulv006-dot/FS-Workbench/blob/ad593828a54901dd5072442c33922034c0c0011f/docs/ops/mmoexp-privacy-20261111/README.md) | `a16091d0056af49aebd58e7a23d2b76a2edc2027` |
| [docs/ops/mmoexp-privacy-20261111/test-summary.json](https://github.com/wulv006-dot/FS-Workbench/blob/ad593828a54901dd5072442c33922034c0c0011f/docs/ops/mmoexp-privacy-20261111/test-summary.json) | `8f5477a8599cc1bb5ad5f31e642557efd6c8e56f` |
| [docs/ops/mmoexp-privacy-20261111/archive-journals.cjs](https://github.com/wulv006-dot/FS-Workbench/blob/ad593828a54901dd5072442c33922034c0c0011f/docs/ops/mmoexp-privacy-20261111/archive-journals.cjs) | `934b5e71ca2a50316efc7a16fc3183d260b67206` |
| [docs/ops/mmoexp-privacy-20261111/archive-text-logs.cjs](https://github.com/wulv006-dot/FS-Workbench/blob/ad593828a54901dd5072442c33922034c0c0011f/docs/ops/mmoexp-privacy-20261111/archive-text-logs.cjs) | `86c191dd366c75220ff975ac1a4da3fc90566cfc` |
| [docs/ops/mmoexp-privacy-20261111/test-journal-archive.cjs](https://github.com/wulv006-dot/FS-Workbench/blob/ad593828a54901dd5072442c33922034c0c0011f/docs/ops/mmoexp-privacy-20261111/test-journal-archive.cjs) | `736eeb8eef1f956c16d8968beb3ecea404afea3b` |
| [docs/ops/mmoexp-privacy-20261111/test-text-archive.cjs](https://github.com/wulv006-dot/FS-Workbench/blob/ad593828a54901dd5072442c33922034c0c0011f/docs/ops/mmoexp-privacy-20261111/test-text-archive.cjs) | `081585782700ebda3c1d1ab44be9b7cb9deb4f30` |

### PR 972

[#972](https://github.com/wulv006-dot/FS-Workbench/pull/972) · 最终 head [`9d65b63ba84d8d7dbf3711ee0ccc4ccdc0e22099`](https://github.com/wulv006-dot/FS-Workbench/commit/9d65b63ba84d8d7dbf3711ee0ccc4ccdc0e22099)

| 源路径 | Blob |
| --- | --- |
| [opt/mmoexp-guardbot/welcome-games.json](https://github.com/wulv006-dot/FS-Workbench/blob/9d65b63ba84d8d7dbf3711ee0ccc4ccdc0e22099/opt/mmoexp-guardbot/welcome-games.json) | `c092da9aa218b9719b7b238944630591c8e670b0` |
| [opt/mmoexp-guardbot/test-public-welcome.cjs](https://github.com/wulv006-dot/FS-Workbench/blob/9d65b63ba84d8d7dbf3711ee0ccc4ccdc0e22099/opt/mmoexp-guardbot/test-public-welcome.cjs) | `afb2803b1009fc7e86b63a65b039ac8ff48b36ce` |
| [opt/mmoexp-guardbot/test-welcome-navigation.cjs](https://github.com/wulv006-dot/FS-Workbench/blob/9d65b63ba84d8d7dbf3711ee0ccc4ccdc0e22099/opt/mmoexp-guardbot/test-welcome-navigation.cjs) | `e6dbe9e63e1104f4ac70ed66838bc9d4cbb03c94` |

### PR 586

[#586](https://github.com/wulv006-dot/FS-Workbench/pull/586) · 最终 head [`53ea1ba02b2b1b2dd54b99281d3a1d49e5add5e6`](https://github.com/wulv006-dot/FS-Workbench/commit/53ea1ba02b2b1b2dd54b99281d3a1d49e5add5e6)

| 源路径 | Blob |
| --- | --- |
| [docs/planning/fc-pricing-ops-20261028/DECOUPLE-DESIGN.md](https://github.com/wulv006-dot/FS-Workbench/blob/53ea1ba02b2b1b2dd54b99281d3a1d49e5add5e6/docs/planning/fc-pricing-ops-20261028/DECOUPLE-DESIGN.md) | `f1b0bea2d487af308fa83b1c000643dbecc82eca` |
| [docs/planning/fc-pricing-ops-20261028/HOTFIX-REGISTER-20261028.md](https://github.com/wulv006-dot/FS-Workbench/blob/53ea1ba02b2b1b2dd54b99281d3a1d49e5add5e6/docs/planning/fc-pricing-ops-20261028/HOTFIX-REGISTER-20261028.md) | `db2cc2714afab135e6a15362945974915c035856` |

### PR 1315

[#1315](https://github.com/wulv006-dot/FS-Workbench/pull/1315) · 最终 head [`170a7a982831451868d5e3392372ab663f7c3443`](https://github.com/wulv006-dot/FS-Workbench/commit/170a7a982831451868d5e3392372ab663f7c3443)

| 源路径 | Blob |
| --- | --- |
| [releases/ops/mlb26-stubs-pricing-20261123/README.md](https://github.com/wulv006-dot/FS-Workbench/blob/170a7a982831451868d5e3392372ab663f7c3443/releases/ops/mlb26-stubs-pricing-20261123/README.md) | `0cb2566a2546b0be836e897bd7a3e1666ab0b775` |
| [releases/ops/mlb26-stubs-pricing-20261123/test_hourly.py](https://github.com/wulv006-dot/FS-Workbench/blob/170a7a982831451868d5e3392372ab663f7c3443/releases/ops/mlb26-stubs-pricing-20261123/test_hourly.py) | `f00e91bf6d27b8a3a6fcba360ea0bb97a512fda4` |

### PR 1308

[#1308](https://github.com/wulv006-dot/FS-Workbench/pull/1308) · 最终 head [`d16d3b93feb475307e903860cbd644d80522c79f`](https://github.com/wulv006-dot/FS-Workbench/commit/d16d3b93feb475307e903860cbd644d80522c79f)

| 源路径 | Blob |
| --- | --- |
| [releases/fc-sbc/reprice-receipt-contract-20261122/README.md](https://github.com/wulv006-dot/FS-Workbench/blob/d16d3b93feb475307e903860cbd644d80522c79f/releases/fc-sbc/reprice-receipt-contract-20261122/README.md) | `f7a8cef297131548e2eef6498f3ddd63aaddf5ce` |

### PR 1180

[#1180](https://github.com/wulv006-dot/FS-Workbench/pull/1180) · 最终 head [`192ead5f9d24014891b635eb3d18c2c8c702aa47`](https://github.com/wulv006-dot/FS-Workbench/commit/192ead5f9d24014891b635eb3d18c2c8c702aa47)

| 源路径 | Blob |
| --- | --- |
| [docs/planning/fc27-matchday-hub-20261114/WEEKLY-8PCT-CLAIM-20261116.md](https://github.com/wulv006-dot/FS-Workbench/blob/192ead5f9d24014891b635eb3d18c2c8c702aa47/docs/planning/fc27-matchday-hub-20261114/WEEKLY-8PCT-CLAIM-20261116.md) | `caa7a51710fb97a4a67d7b98a628ee9194206a4d` |
| [docs/planning/fc27-matchday-hub-20261114/UNIFY-REWARD-PARTNER-QUESTIONS-20261116.md](https://github.com/wulv006-dot/FS-Workbench/blob/192ead5f9d24014891b635eb3d18c2c8c702aa47/docs/planning/fc27-matchday-hub-20261114/UNIFY-REWARD-PARTNER-QUESTIONS-20261116.md) | `ea2e548ba064a0c4a707f02d49a3e607d6de2b06` |

### PR 894

[#894](https://github.com/wulv006-dot/FS-Workbench/pull/894) · 最终 head [`7613d4859ab1fc3a36927a1828ca0b8d1ef20a6c`](https://github.com/wulv006-dot/FS-Workbench/commit/7613d4859ab1fc3a36927a1828ca0b8d1ef20a6c)

| 源路径 | Blob |
| --- | --- |
| [releases/fs-dashboard/hermes-codegraph-20261107/README.md](https://github.com/wulv006-dot/FS-Workbench/blob/7613d4859ab1fc3a36927a1828ca0b8d1ef20a6c/releases/fs-dashboard/hermes-codegraph-20261107/README.md) | `0a8430a0615378f2610d98ba010bd5b1d6c75f6d` |
