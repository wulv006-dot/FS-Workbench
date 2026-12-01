# MMOEXP 知识导航定向发布

本范围维护 `mmoexp.knowledge.navigation`。现有吴律 FS 会话、查数和报告路由共用一个管理者目录。首批为该路由增加导航 ID。后续批次在导航的 `source_references` 中固定需要一并核对的已授权条目及修订。更新既有修订时，保留历史目录与原任务选定的版本。报告默认只带按需读取提示。知识工具按当前任务固定版本返回完整正文。

## 固定公开来源

在开发机使用通过 CI 的合并提交。打包程序按合并提交中的 `PUBLIC_INPUTS` 清单，从 Git 导出导航、索引、引用的公开合同与取数方法，以及打包、发布和健康检查所需源码。按本次包清单核对路径和哈希。输出路径必须尚未使用。

```powershell
python -B tools/capture_mmoexp_navigation_snapshot.py --public-source-pack <本次公开源码包.zip> --commit <合并提交的40位SHA>
```

记录输出的提交、包 SHA-256 和 `manifest_sha256`。通过 187 的既有 SSH 入口上传这个公开包，LocalPaths 指向本次工作树内实际生成文件。私有阶段在 187 上建立一个新的、仅 root 可读的独立目录，例如 `/opt/fs-release-stage/mmoexp-navigation-<提交>-<本次操作ID>`，设 `umask 077`。以下命令中的变量取自本次批准清单，`STAGE` 是该绝对目录；`COMMIT`、`ZIP_SHA` 和 `PUBLIC_SHA` 取自开发机的独立读回。SSH 通道工作目录沿用项目现有约定。

```sh
cd "$STAGE"
printf '%s  %s\n' "$ZIP_SHA" source.zip | sha256sum -c -
python3 -B -m zipfile -e source.zip source
python3 -B source/tools/capture_mmoexp_navigation_snapshot.py --output "$STAGE/snapshot"
python3 -B source/tools/prepare_order_email_knowledge.py --mmoexp-navigation \
  --offline-navigation-source-sha "$PUBLIC_SHA" --commit "$COMMIT" \
  --snapshot "$STAGE/snapshot" --output "$STAGE/plan" > "$STAGE/preparation.json"
```

快照验证当前策略、各路由原目录、管理者旧正文、Git 读取器前值、原发布器所需业务消费者与活动服务。快照、暂存、发布清单和恢复账本留在 187。首次增加短提示需要精确匹配已审读取器的旧、新 SHA；后续沿用已安装读取器仅发布知识。重复的发布目录、源码/策略并发漂移、非管理者已有同 ID、正文文件哈希错误或受保护项冲突，应核对当次操作及当前来源。

## 检查、切换与恢复

从 `plan/candidate-manifest.json` 核对本次文件、目标、`unchangedRequired`、策略前值和服务动作。首版有 `navigationReaderPatch`，需要完整空闲准入围栏，并经原受控发布流程短时重启 `fs-hermes-fc.service` 与共享 `fs-business-range.service`。先确认本次获准的共享服务窗口。其后只更新正文时使用原知识发布围栏。原有活动请求及 UNKNOWN 按原操作核对。

在以下私有阶段中，先按原流程将候选清单副本置为 `approved-manifest.json`，用 `releaseReady=false` 执行 inspect。正式切换时以最终批准的清单为准，核对 `releaseReady=true` 和固定的最终 SHA，再 inspect、apply。首次发布的 CAS 顺序为本批新不可变文件、知识读取器、管理者策略。发生超时沿原 release ID 查 journal。

```sh
cd "$STAGE/plan"
python3 -B release.py inspect --manifest approved-manifest.json
python3 -B release.py apply --manifest approved-manifest.json --approved-manifest-sha "$APPROVED_SHA" --release-id "$RELEASE_ID"
```

`RELEASE_ID` 格式为 `nav-YYYYMMDDTHHMMSSZ`。服务重启时核两个服务的功能读回，再用本人真实 FS 新轮次核 ID、revision 和正文哈希。核切换前目录全部既有 ID 的内容哈希，以及飞书、原生桌面、旧报告请求和旧任务固定版本。保留工具实际回执，分别记录报告预算、主动读取与实际报告执行结果。

首次更新读取器时，两个服务各自沿用最长 60 秒的启动健康检查。等待期间保留原准入锁，每个服务只重启一次。若发布器自动回滚，沿原操作号核对账本、原文件与服务的恢复状态。修复后的版本使用新发布号，并在交付回执中关联前一次操作。

沿同一阶段、批准清单 SHA 和原备份目录回退。原发布器按账本还原策略和所有已写目标，首版同时还原原读取器并重启同一批共享服务。

```sh
python3 -B release.py rollback --manifest approved-manifest.json --approved-manifest-sha "$APPROVED_SHA" \
  --backup "/var/backups/fs-navigation-20261006/$RELEASE_ID"
```
