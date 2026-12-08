# 187 进程资源隔离

本目录记录 CentOS 7 / systemd 219 / cgroup v1 的发布候选。2026-12-08 03:01 UTC 通过 `Invoke-Server187.ps1` 只读核对 187 的 unit、drop-in 和容器配置。

- `nginx` 来自 `/usr/lib/systemd/system`，其余本目录涉及的主 unit 来自 `/etc/systemd/system`。发布时将对应 drop-in 加入原 unit 的 `/etc/systemd/system/<unit>.service.d/`，保留现有 drop-in。
- `auth-portal` 原有 `CPUQuota=40%` 由空值 `CPUQuota=` 清除。新 drop-in 排在 `20-registration-sqlite.conf` 之后。
- `fs-business-range` 原 2 GiB 上限来自 `50-MemoryLimit.conf`。新 `90-core-guard.conf` 排在现有数字前缀文件之后、`hermes.conf` 之前。现场 `hermes.conf` 无资源设置，继续提供原有依赖、环境和启动配置。
- `mmoexp-community` 原 fragment 的 `MemoryMax=768M` 在 219 上被忽略。候选 drop-in 以 `MemoryLimit=768M` 设置有效上限，并采用与同批外围服务一致的 30% CPU 配额。后续更新原 fragment 时清理旧键。
- `mlb-online` 现场上限 512 MiB，本次候选 256 MiB，当前 cgroup 记录峰值约 21 MiB。
- GuardBot 现场 cgroup RSS 约 270 MiB，`memory.max_usage_in_bytes` 约 397 MiB。本波次先设为 `512M` 覆盖峰值防 OOM 崩环，待 Wave 2B 补齐 `discord.js` `sweepers`/`makeCache` 后再收紧至 `160M`。

已入库的 Bot 与营销日报 unit 由各自的发布路径更新原文件。合并并批准发布后，核对现场 drop-in 顺序，用 187 的 `systemd-analyze verify` 验证合成配置，再读回 `systemctl show` 的 `DropInPaths`、`OOMScoreAdjust`、`MemoryLimit`、`CPUQuotaPerSecUSec` 和 `Nice`。P0 的 CPU 配额读回应为 `infinity`。已合并的定价调度和 Order 会话 unit 随各自发布器更新，此目录提供静态合同检查。

## Docker 容器参考值

峰值取自运行容器所属 cgroup v1 的 `memory.max_usage_in_bytes`。目标按现场峰值的 1.5 倍计算，向上取整到 MiB。发布维护窗口复读峰值和负载后再应用。

| 容器 | 现场峰值（字节） | 现场内存上限 | 候选 Docker 参数 |
| --- | ---: | ---: | --- |
| `ai-memory-trial-187` | 295,731,200 | 无 | `--memory=424m --memory-swap=424m` |
| `fs-hermes-desktop` | 3,668,090,880 | 7 GiB | `--memory=5248m --memory-swap=5248m` |

`fc27-cloud-browser` 现场仍为 3 GiB 内存上限。Batch 4 目标是无内存硬上限，在 FC 自然轮空闲窗口重建时配置 `--init --oom-score-adj=-900`。
