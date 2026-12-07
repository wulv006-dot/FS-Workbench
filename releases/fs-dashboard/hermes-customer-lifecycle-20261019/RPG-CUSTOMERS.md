# RPG 客户追踪

187 的入口为 `/dashboard/modules/arpg/customers/`。操作沿用客户维护管理员权限。数据来自 MMOEXP 主站已关账的 D4、PoE2 有效订单，按游戏维护名单、跟进、复购记录。

客户名单和发券预览共用完整筛选条件。批量发券通过原优惠券工作台选择有效定向模板、创建批次、确认发放及读取原回执。邮件名单可导出单列 CSV 或逐行 TXT，去重并排除无效地址和邮件系统已记录的拒收地址。

## 187 发布文件

| 仓库内路径（相对本目录） | 正式位置 |
| --- | --- |
| `frontend/rpg-workspace.html` | `/var/www/dashboard/modules/arpg/index.html` |
| `frontend/rpg/{index.html,page.css,page.js,coupons.js}` | `/var/www/dashboard/modules/arpg/customers/` 下同名文件 |
| `source/{rpg_customers.py,maintenance_sources.py,tracking_controller.py}` | `/opt/fs-hermes-fc/` 下同名文件 |

从 FS-Workbench 已合并到 main 的提交准备程序包，用既有发布器持锁、校验现行文件、备份并读回。共享控制器与订单读取文件同时服务于其他客户维护功能，须按当前生效版本核对依赖。运行时数据库、邮箱名单、跟进内容及优惠券回执不入仓。回退使用与该次发布对应的程序备份，保留业务记录。

在仓库根运行 `python -B -m unittest discover -s releases/fs-dashboard/hermes-customer-lifecycle-20261019/tests -p test_rpg_customers.py`。同组的原客户维护测试继续覆盖共享入口。
