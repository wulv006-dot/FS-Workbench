# FC27 Players现行维护入口

2026-11-10新Coins合同：PS、Xbox、PC各自使用真实平台的Coins美元基价与八日优惠；自动财务基准为购买并实际交付100K，无5K赠送。版本`fc27_dual20_d9_d2_platform_100k_v4`、平台范围`fc27_three_platform_v1`。1000K及以上的额外赠送记作让利，不扩大硬线档位；历史已发生的105K交付、成本和原回执保留当时事实。

球员市场金币数量与美元售价是两层数据：PS/Xbox互通市场数量可作有来源的共同市场参考，不能把PS美元rate、平均优惠、毛利或执行确认复制给Xbox。每个平台的实际商品需按自己的aid（PS21587、Xbox21585、PC21589）、Coins美元rate、数量/加成及本商品折扣核算；缺Xbox美元价不得PS补位。Coins平均优惠只用于对应平台Coins财务核算，不给球员商品重复加折扣。

Players维护走`player_web/existing_action_service.py`→`球员维护工具/admin_adapter.py:AdminAdapter.sync_prices`，按原模型/商品ID调用Admin原`recalcFc27Price`并前后读取实际产品。未核完整公式的结果仅称`completed_readback/formula_verified=false`，不能当成三平台公式已验。2026-11-10只读现场配置release为`2026.11.07-cloud.21`，服务当时inactive，未为验收唤醒；该时点不是长期停用决定。真实容器、bind覆盖与后续版本须在各次发布时核对，不能整包覆盖当前源。

Coins自然跟随入口是[当前player_sync_job.py](../releases/fc-coins/fc-pricing-v3-20261026/source/player_sync_job.py)。新回执要求上述v4及平台契约、严格PS/XBOX/PC金额、原operation/原SHA和Order/Admin确认；旧原操作只按原console/pc历史路径解释，不升格为新执行。原category POST一次、未决原ID对账、既有权限和共享价格锁保持，不恢复已退役抽样或创建额外业务操作。

代码、测试、CI、部署及自然轮分别见[三平台计划](../docs/planning/fc-three-platform-20261110/PLAN.md)。新scope本地实现不表示后台黑盒重算公式已验证；当前仍需原合法只读结果及下一原自然任务补证。Players自身cloud21发布沿[原窄publisher](../releases/fc-players/single-card-normal-20261107/README.md)，本次不因Coins改造唤醒或重发已有球员任务。

## 球员模型图片

新卡录入、已有模型自动取图、动态更新均优先使用 FUT.GG 成品图。取图或解码失败，优先使用已核对模型的原卡图刷新评分、位置和六项属性。没有可用原图时，从 8001 的只读单卡接口按 FUTBIN ID 核对 EA 身份，用同卡肖像和卡底合成，缺卡底时使用本地底板。素材只在内存中处理，不保存签名链接。缺肖像或属性时不生成占位图，已有模型保留原图，动态更新该卡暂不写回。

新卡只读计划不上传。开启图片写入且未指定附件时，确认后先取图并上传，新增模型时一起提交附件 ID 并读回。素材不足照常录入并列出待补图的 FUTBIN ID。已上传附件在原任务内复用，上传结果未知时暂停该卡，禁止自动重发。仅打标签或推荐不会触发补图。

在已有模型页选中球员后点击「为已选模型自动取图」。行内「取这张图」会将选择替换为当前模型并直接生成预览。模型的 FUTBIN ID 必须在后台快照和球员库中分别唯一。球员库的 `playerid` 和 `resource_id` 对应 FUT.GG 的 Player ID 和 Item ID。优先取 2027 的完整卡图，失败时自动尝试同卡合成，缺失、有歧义或已配图的模型在预览中逐条显示。覆盖已有图片须显式勾选。也可选文件名为 FUTBIN ID 的 PNG / WebP 文件夹，两种来源共用相同的压缩、预览和人工确认上传流程。

自动取图先直连 `www.fut.gg`、`game-assets.fut.gg`。直连遇到 403、Cloudflare challenge 或网络错误时，先走出口代理（`FUTGG_PROXY=http://用户:密码@主机:端口`）：代理每次请求换出口 IP，页面和图片分别最多重试 10 次，命中的通道记为 `FUTGG_PROXY_OK`。代理未配置或重试耗尽后，默认由 `r.jina.ai` 读取公开球员页文本，再由 `images.weserv.nl` 取对应的透明 PNG。直连及中继请求共用串行队列，间隔至少一秒（代理通道 0.2 秒）。直连与中继的 403、challenge 和 429 触发各自通道一分钟冷却，直连 429 当次停止；代理通道不冷却，直接换线重试。预览逐模型显示取图结果。设置 `FUTGG_RELAY_ENABLED=0` 可关闭中继，只保留直连和代理。

发布沿用 Players 当前镜像的 `requirements.lock`，在实际应用 Python 中验证 Pillow 能读写 PNG 和 WebP。输出默认是 PNG，宽度最高 440 像素，目标 60 KB，硬上限 100 KB。PNG 会按需使用透明调色板和较小尺寸。新版本文件和依赖校验随 `source_manifest.json`。

2026-12-11 的生产单卡验证中，WebP 的一次 POST 未给出可用附件回执，模型 icon 读回未变。PNG 经附件 ID、图片字节和商城页面读回验证。`MODEL_IMAGE_OUTPUT_FORMAT=webp` 仅在后续获准的单卡验证通过后启用。验证时选已明确授权覆盖、可读回旧附件 ID 且有公开商品页的模型。保留新附件和绑定须在授权范围内。需回滚时，经授权把同一模型的 `icon` 恢复为记录的旧附件 ID，重新核对模型和商品页。未知上传结果沿原执行 ID 对账。

## 动态球员更新（`updates.html`）

在工作台顶栏平级新增第三个一级标签「球员更新」（`/tools/fc27-players/updates.html`），按用户维护的跟踪版本名单（默认首批 `Thunderstruck`，可在页面内增删）比对 8001 球员数据站与后台已上架模型：

- **身份校验**：必须 FUTBIN ID 唯一命中且模型 `Version` 与数据站一致；缺 FUTBIN ID、重复 ID 或版本不匹配时只记录冲突不写入。
- **模型保存**：在共享写价锁内重读 Admin 当前模型，按后台“仅保存模型”的完整表单提交已审核的属性、标题与图标，核对价格、系数、折扣、推荐、标签、上下架和属性读回。球员库 PS、PC 行情变化不影响审核。
- **动态更新取图**：配置采集代理后，动态更新从第一个请求就使用该代理；代理每次请求换出口 IP，页面和图片各自跨出口重试最多 10 次，单个出口被站点拒绝或限流只算一次失败，不会跳过其余球员。运行环境提供 Scrapling 时优先用它的 HTTP Fetcher（curl_cffi 引擎）访问，失败再回退标准库通道，`FUTGG_SCRAPLING_ENABLED=0` 可关闭。两条 HTTP 通道都耗尽时，若镜像内有 Chrome，再起一次真实浏览器（Scrapling StealthyFetcher，自动处理站点验证页）取同一张卡，单轮最多 6 次浏览器启动，`FUTGG_SCRAPLING_STEALTH=0` 可关闭；代理本身不可达（`FUTGG_PROXY_UNAVAILABLE`）时不起浏览器，后续卡改用同卡素材合成。浏览器通道需要可写的 `HOME` 和至少 256MB 的 `/tmp`。仅在代理不可达或直连冷却时暂停本轮成品图请求，合图仍继续。已上传的完整卡图仍可复用。每次模型提交保留全部原生属性，并读回核对版本、球员类型及属性。
- **本地历史资料**：每日定时任务清理超过 14 天的旧快照、候选明细、已结束的历史任务、过期计划和临时图片。保留当前快照、未决任务和引用的素材。动态卡图绑定成功并读回后删除本次本地暂存文件。可用 `python -m player_web.cli clean-player-history --dry-run` 预查。
- **自动与手动**：支持每日北京时间 `03:00` 自动直接写回并更新卡图（CLI `python -m player_web.cli run-dynamic-updates` 或 `DYNAMIC_UPDATE_SCHEDULER_ENABLED=true` 进程内调度，均受 `DYNAMIC_UPDATES_WRITE_ENABLED` 与 `STOP_WRITES` 守卫），以及手动「立即检查变更（只读）→ 勾选确认 → 执行更新」，每轮留存回执并支持 CSV 导出。
- **手动审核**：有待更新项的差异清单从检查完成起保留 24 小时。同一账号刷新或重新打开页面时可继续审核，页面显示北京时间截止。后台写入前核对球员库和实际模型，变化超出已审核范围的项目跳过并记录原因。
- **售价同步联动**：页首只读展示 Coins 侧「同步球员售价」策略状态（可选 `COINS_PLAYER_SYNC_POLICY_PATH`），并附直达 `/dashboard/fc27-coins.html` 入口，不跨模块写入金币改价链路。

## 镜像发布与固定基座

发布镜像按「固定基座 + 一次 `COPY`」构建，不再 `FROM` 上一版镜像。逐版叠加历史层会在约 176 层时触发 Docker 的 `max depth exceeded`，187 上保留的基座是 `fc27-player-tool-base:2026.12.12-s1`：它由 cloud.40 的完整文件系统扁平化（2 层）后，再把 `scrapling-libs` 复制进 `/opt/scrapling-libs` 并写入镜像 `PYTHONPATH`。发布目录里的 `Dockerfile` 只写：

```dockerfile
FROM fc27-player-tool-base:2026.12.12-s1
USER root
WORKDIR /app
COPY . /app/
```

每版固定 11 层，后续发布不会再长高。基座需要新增系统包或 Python 依赖时，另建新基座标签（把当时镜像 `docker export | docker import` 扁平化，再用一层 `COPY` 加依赖），并把发布 `Dockerfile` 的 `FROM` 指过去，不在发布层里叠加。Scrapling 依赖已随基座进镜像，容器不再 bind mount `scrapling-libs`，也不必再传 `--env PYTHONPATH`。
