# 187 进程资源隔离

本目录记录 CentOS 7 / systemd 219 / cgroup v1 的发布候选。2026-12-08 03:01 UTC 通过 `Invoke-Server187.ps1` 只读核对 187 的 unit、drop-in 和容器配置。

- `nginx` 来自 `/usr/lib/systemd/system`，其余本目录涉及的主 unit 来自 `/etc/systemd/system`。发布时将对应 drop-in 加入原 unit 的 `/etc/systemd/system/<unit>.service.d/`，保留现有 drop-in。
- `auth-portal` 原有 `CPUQuota=40%` 由空值 `CPUQuota=` 清除。新 drop-in 排在 `20-registration-sqlite.conf` 之后。
- `fs-business-range` 原 2 GiB 上限来自 `50-MemoryLimit.conf`。新 `90-core-guard.conf` 排在现有数字前缀文件之后、`hermes.conf` 之前。现场 `hermes.conf` 无资源设置，继续提供原有依赖、环境和启动配置。
- `mmoexp-community` 原 fragment 的 `MemoryMax=768M` 在 219 上被忽略。候选 drop-in 以 `MemoryLimit=768M` 设置有效上限，并采用与同批外围服务一致的 30% CPU 配额。后续更新原 fragment 时清理旧键。
- `mlb-online` 现场上限 512 MiB，本次候选 256 MiB，当前 cgroup 记录峰值约 21 MiB。
- GuardBot 变更前现场 cgroup RSS 约 270 MiB，`memory.max_usage_in_bytes` 约 397 MiB。Wave 2B 增加缓存上限及清理策略，沿用 `512M` 上限，待生产负载验证后再评估收紧。

已入库的 Bot 与营销日报 unit 由各自的发布路径更新原文件。合并并批准发布后，核对现场 drop-in 顺序，用 187 的 `systemd-analyze verify` 验证合成配置，再读回 `systemctl show` 的 `DropInPaths`、`OOMScoreAdjust`、`MemoryLimit`、`CPUQuotaPerSecUSec` 和 `Nice`。P0 的 CPU 配额读回应为 `infinity`。已合并的定价调度和 Order 会话 unit 随各自发布器更新，此目录提供静态合同检查。

## 压缩交换区和日志候选

`zram-2g.service` 使用 `/usr/local/sbin/fs-zram-setup.sh` 管理 `/dev/zram0`。启动需在列出的 P0 unit 和浏览器容器运行时读回其 cgroup 的 `memory.swappiness=0`。拒绝写入、cgroup 未挂载或设备已被其他服务占用时，脚本会退出。停止时先换回 zram 页面，再清空设备并恢复启动前的系统 swappiness。

cgroup v1 的 `memory.swappiness=0` 只约束 cgroup 内存回收。全局内存压力仍可能触发换页，服务重建 cgroup 后也须重新核对属性。该 unit 保留手动启动，187 的内核行为与 P0 零换页要求需要单独验收。

`journald-300m.conf` 对应 `/etc/systemd/journald.conf.d/90-fs-300m.conf`，持久化日志上限 300 MiB，最长保留 14 天。

## Docker 容器参考值

峰值取自运行容器所属 cgroup v1 的 `memory.max_usage_in_bytes`。目标按现场峰值的 1.5 倍计算，向上取整到 MiB。发布维护窗口复读峰值和负载后再应用。

| 容器 | 现场峰值（字节） | 现场内存上限 | 候选 Docker 参数 |
| --- | ---: | ---: | --- |
| `ai-memory-trial-187` | 295,731,200 | 无 | `--memory=424m --memory-swap=424m` |
| `fs-hermes-desktop` | 3,668,090,880 | 7 GiB | `--memory=5248m --memory-swap=5248m` |

`fc27-cloud-browser` 现场仍为 3 GiB 内存上限。Batch 4 目标是无内存硬上限，在 FC 自然轮空闲窗口重建时配置 `--init --oom-score-adj=-900`。

## 发布文件与日志保留

- 187 清理永久排除 `/var/lib/fc27-cloud/`，包括 executions、requests、v3 及其下的审计、授权、原操作和锁。03:47 任务不管理 Docker 镜像。手动清理须从现役启动脚本、定时任务和 Dockerfile 的 FROM 逐级核对依赖，保留按需启动及 `--rm` 的镜像。禁止仅按容器引用数或可回收状态删镜像。
- FC 必保 `fc27-cloud-session:1`（执行、原单对账、恢复、预览、球员同步、清缓存）、其基座 `fc27-cloud-auth:1`、`fc27-cloud-browser:2`、`fc27-cloud-cost:1`。核销前运行以下只读函数，向 `check_fc_images` 传入候选标签或 ID。核销后不带参数复核四个受保护的 ID。缺失依赖或命中保护时停止该批清理。其他自建候选须先离机导出并核对原 ID、层哈希和归档校验值。

```sh
check_fc_images() (
    set -eu
    protected=$(docker image inspect -f '{{.Id}}' fc27-cloud-session:1 fc27-cloud-auth:1 fc27-cloud-browser:2 fc27-cloud-cost:1) || exit 1
    printf '%s\n' "$protected"
    for candidate do
        id=$(docker image inspect -f '{{.Id}}' -- "$candidate") || exit 1
        if printf '%s\n' "$protected" | grep -Fxq "$id"; then
            echo "FC protected image $candidate $id" >&2
            exit 1
        fi
    done
)
```

- 营销日报在既有采集锁内完成 current 切换后，保留当前导出和最近两版。页面程序变更前后的导出额外保留 7 天。仅处理已知结构，weekly 软链的目标不随导出删除。
- 在 187 把 `release_retention.py` 装入 `/usr/local/sbin`，将同目录的 `fs-release-retention.service` 和 `.timer` 安装到 `/etc/systemd/system`。只启动 timer。每天 03:47 低优先级使用导航发布锁。命令 `/opt/python39/bin/python3 -B /usr/local/sbin/release_retention.py` 默认预览，`--group stage|monitor|backup|d4` 分批选择，`--apply` 才执行。
- 导航和 FS 暂存根据已应用的发布日志、清单与候选文件哈希核销。监控暂存要求成功回执与源码哈希。只清超过 7 天的可核对程序和静态资源。导航的两套回退目录按目标路径保留至少两个有完整文件的历史版本，任一目标还需要时保留整批。保留日志、清单、回滚工具、配置、未核销材料和业务数据。正式静态目录及监控 outbox 不在范围内。
- 将 `d4follow.logrotate` 装为 `/etc/logrotate.d/d4follow`。按日压缩留 30 天，负载采样等写入方每次重新打开文件。独立任务日志由上述 timer 在完成后满一天压缩，按原写入时间满 30 天清理。保留异常、未结束、含待复核标记的任务和其他游戏的状态文件。
- `retention_config.py docker|users 原配置路径 新候选路径` 只生成候选。Docker 默认 json-file 日志 10m × 3，保留原有其他选项。执行 `dockerd --validate --config-file 候选路径` 后再替换。下次 Docker 正常启动后供新建容器使用，不为此重启。用户分析沿用原保护日期，启用已有的两份校验恢复点规则。仅在按需整库备份成功后评估，依旧要求当日已校验、保留点足够且计划未漂移。日常 recipe 不新增整库备份。
