# 187 定价参数卡发布

发布 `d7b0d4d6` 的 `coins.pricing_parameters`。本目录将目标和哈希绑定到原两文件发布适配器及原连接器镜像更新器。187 的阶段目录和备份只对发布账户开放。

1. 从本发布配置的合并提交导出源码。打包本目录、同级 `connector/`、`docs/planning/fc27-weekly-console-20261109/deploy/preview-prices/release.py` 及 `releases/fs-dashboard/fc-project-review/connector_release.py`，保留仓库相对路径。用该提交的干净 checkout 在本地准备阶段目录。准备输入为 187 现役 `range_api.py`、在用镜像内的 `backend.py`、`catalog.json` 和原 `fs-data-connector.service`（命名为 `unit.before`）。四个输入均逐一核对固定 SHA。新增 reader 来自 #1532 合并提交。
2. 在本地执行 `python -B pricing_release.py prepare STAGE CAPTURE BINDING_MERGE_SHA`，保留输出的清单 SHA。把导出的源码与阶段目录传到 187 各自独立的私有目录。下列命令使用导出树中的脚本，187 解释器为 `/opt/python39/bin/python3 -B`。
3. 使用 BuildKit 构建，在执行 `build STAGE` 的命令前设置 `DOCKER_BUILDKIT=1`，随后执行 `image-check STAGE`、`inspect STAGE` 和 `inflight STAGE`。本版固定基线镜像的 `Config.Image` 原值由 BuildKit 转为空字符串；仍逐项核对完整配置、预期标签、全部父层和新增的一层，并核两份文件与原 unit 的字节。确认 P0 两个服务的 PID、启动时间、源文件 SHA；排除整点、发信高峰、其他发布及任一共享任务在途。保留这些基线与实际时间。
4. 执行 `range-apply STAGE MANIFEST_SHA nav-YYYYMMDDTHHMMSSZ`。原发布器在准入锁内重新核对在途，写原 journal，重启 `fs-business-range.service`。核验 8931、8940 仍由同一进程监听、8931 健康，通过管理员本人现有 portal 会话读取 `/dashboard/fs-home/range.json?mode=coins-pricing-parameters`。成功后执行 `image-apply STAGE`。连接器原更新器持锁再次核对在用镜像、unit 并备份。
5. 本次由吴律人工验收。用可确认主体为 `wulv` 的原授权连接器客户端执行[正式目录和查询](../../../../../fs_mcp_connector/README.md#coins-pricing-parameters)，记录目录可见性和直接调用结果，将 revision、三平台价感模式、源文件 mtime 与同一时点只读源值比对。复核 P0 的 PID、启动时间及两份源文件 SHA。普通成员的目录隐藏和直接拒绝沿用离线回归证据。无法确认连接器主体时记录缺项并由吴律操作自己的客户端。
6. 结果未知或失败时先查原 `/var/backups/fs-navigation-20261006/<release_id>/journal.json`、`/var/backups/fs-data-connector/coins-pricing-d7b0d4d671e7/receipt.json`、unit 与在用镜像。只回退已生效的阶段，先 `image-rollback STAGE`，再 `range-rollback STAGE MANIFEST_SHA RELEASE_ID`。保留原阶段目录及 `built-image`。回退以原备份、同一发布 ID 和 CAS 校验现场，原 reader 恢复、新增 reader 移入备份，连接器恢复原 unit 和镜像。复核两个原入口与 P0。

连接器切换或回退如在 `daemon-reload` 中断，按同一回执再次运行 `image-rollback`。它在原共享锁内核对前后 unit 与实际容器，先记回退意图再恢复，最后读回公共入口、旧 unit 和在用镜像。reader 回退的 journal 在共享服务重新就绪后记录完成。已完成的旧发布 ID 再次回退时直接返回 `already-rolled-back`。
