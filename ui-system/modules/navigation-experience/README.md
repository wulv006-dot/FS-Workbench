# FS 导航维护

## 当前入口

同一份 FS 模块清单提供工作区、导航搜索与「主站活动区 → FC27 周更运营台」。静态页面用 `nav.live.js`，动态页面用 `hubnav.live.js`，两者随同一清单构建。各模块在原服务端校验访问权限。修改模块入口时，两种脚本的首屏、登录身份确认后的菜单、首页及 Nginx 注入的脚本版本均须核对。

看板完成身份确认后立即加载所选功能。首页仅核验快捷入口与该用户最近访问的入口。活动页的公共脚本和样式按内容生成版本，草稿与业务请求继续按原调用读取。

`build.cjs` 接受已核实的正式模块清单。`shell_payload.py` 从本批现场文件和仓库源码生成六个看板及活动页发布输入；`prepare-combined.py` 校验输入并生成原 UI 发布器可用的清单。正式配置、现场文件和备份留在私有发布目录。每次发布以活动版本和本批回执为准。

## 导航缓存发布

更新任一导航脚本时，将同一次构建的 hubnav.js 和 nav.js 放入受审目录，并在 187 的私有暂存区运行：

    umask 077
    python3 prepare-navigation.py prepare /opt/fs-release-stage/<批次>/candidate --scripts /opt/fs-release-stage/<批次>/reviewed-nav
    python3 prepare-navigation.py inspect /opt/fs-release-stage/<批次>/candidate
    python3 prepare-navigation.py apply /opt/fs-release-stage/<批次>/candidate <manifest SHA256> <nav-YYYYMMDDTHHMMSSZ>

仅重新发布当前脚本的引用时省略 --scripts。准备阶段根据两份候选脚本的字节生成同一版本，再从当前 Nginx 注入、看板静态入口和实际 alias 文件中同步所有版本化及无版本引用。确认清单和消费者后，沿用现役 UI 发布器的双锁、CAS、备份、回读和 Nginx 检查与重载。回退用同一暂存目录的 rollback 子命令、原 manifest SHA256 和发布 ID。

只有 /__hub/hubnav.js 与 /__hub/nav.js 使用 300 秒新鲜期与 604800 秒后台重新验证窗口，其他 /__hub/ 资源沿用 30 天。版本号随实际脚本内容生成。后续改动导航脚本时随同一发布同步引用，页面发布沿现场保留当前引用和缓存规则。下方留档命令仅描述各批实际发布。


## 2026-11-20 导航实测

第一批发布 `nav-20261119T183046Z` 读回 24 个目标。正式 Chrome 使用同一登录身份，从左侧导航点击到页面标题可见，数据看板由 4.020–5.320 秒降至 3.539–3.974 秒。周更台此前 5.086 秒，新版本首次 5.405 秒、再次 3.003 秒。首页 3.180 → 3.178 秒，RPG 工作区 1.583 → 1.942 秒。看板数据查询另行计时：11 月 17–19 日同单采购查询用时 0.559 秒。

首页、数据看板、周更台和 RPG 工作区都能从主站活动区进入同一个周更台。球类工作区能进入 FC 项目经营看板。构建测试覆盖 35 个入口、静态和动态菜单首屏、切换账号和拒绝访问。公共样式的重复校验仍占跨页耗时，本批浏览器样本中没有复现接近一分钟的等待。

后续共享静态资源由 `prepare-shared-ui-cache.py` 按实际发布文件生成。它同步 13 个活动页面及相应入口中的已核资源引用，包括 Hermes 对话与报告页。历史 Hermes 发布的 `frontend/index.html` 和 `hermes-v2-strategy-20261021/source/brain.html` 用于校验和回滚当时的精确字节。现行页面的公共资源维护在此 UI 发布入口。

## 2026-11-03 交付记录

## 结果

统一静态页面与动态页面的导航增强，支持分组互斥展开、独立收起按钮、跨页状态记忆、工具搜索、Ctrl K、72px 紧凑侧栏、手机抽屉与键盘操作。添加原生跨文档过渡，尊重减少动态效果偏好。使用原有深浅主题。保留正常链接、新标签页、前进后退与每个模块原有服务端门禁。

活动分析页面重复的 224px 左侧留白已修复。首页业务脚本重新生成工作区卡片后，会消失的活动入口和旧 Hermes 目的地址由同一导航清单校正，补齐营销入口。移除旧导航对整个业务工作区的推测性预渲染，不提前启动业务页面。

## 原问题与证据

- 分组标题只有跳转链接，没有展开/收起控件，多个分组常驻展开。
- 静态 nav.js 与动态 hubnav.js 使用不同渲染逻辑。后者在发现静态导航后直接退出。
- /__hub/ 脚本缓存30天，静态入口、独立模块和服务器注入使用不同历史版本号。
- 数据看板、数据工具、客单追踪和任务台各自抑制统一注入，需要按真实路由补齐。
- 活动分析 main 的 margin-left 为224px，同时 body 已预留导航宽度，形成双重留白。修改后 main 左边界248px、margin-left为0。
- 首页原有经营指标取数失败、G2G入口502、团队工具目录403。均保留真实错误，未通过UI修复伪造可用状态，也未恢复暂停服务。

## 验证范围

已逐一打开导航中38个非权限管理入口；36个返回业务页面，G2G与团队工具目录分别返回502/403。检查导航版本和重复导航元素，异步模块单独等待并复查。未执行改价、采集、参数保存、任务派发或机器人消息。

真实界面验收包括分组展开互斥、搜索匹配与空结果、72px紧凑模式与正文对齐、跨页和刷新记忆、Ctrl K从紧凑模式打开并聚焦搜索、深浅主题。390px手机抽屉已做本地验收；桌面各入口的加载瞬间横向溢出不能据此认定为稳定布局故障，抽查球类工作区和NBA稳定后无横向溢出。未做每个业务模块自身的数据正确性、所有手机正文布局或量化性能基准测试。

Node语法检查通过。UI交互验证由浏览器实际操作完成；静态检查不能代替业务验收。浏览器原生过渡能力不支持时保留普通导航。模块自身接口取数时间仍然存在，不承诺所有模块零等待。

## 活动源与发布

球类工作区的 Bundles 操作合并到 FC27 SBC 维护台。2026-12-12 这次发布使用同一提交的 build.cjs 生成脚本，prepare-navigation.py prepare 加 --scripts 和 --sports，校验两份脚本内嵌清单与现役清单只相差四个移除的入口和 SBC 文案，同批刷新球类工作区卡片、导航版本引用及 navigation.json。保留原路由、独立后台、权限和数据。校验失败需先合并现役清单的变化。静态和动态页面都在切回标签页时重新核对清单。

2026-11-05 SEO注册修复：`build.cjs <现役navigation.json>`显式使用当前清单，避免增强导航用历史内嵌清单覆盖新增项。`prepare-current.cjs <16文件捕获目录> <捕获manifest> <现役navigation.json> <新输出目录>`核固定16目标和捕获SHA，确认现役脚本与维护源逻辑一致后，仅替换两脚本的registry常量与14个消费者的导航缓存引用，保留其余字节。输入不符即停止；不覆盖他人修改。它只制作候选，发布仍使用已核SHA的现役原publisher、双锁、CAS、备份、Nginx检查和reload；不新增发布器或操作业务worker/timer。

可编辑增强源：navigation-experience.js、navigation-experience.css。build.cjs将增强代码编译到已读取线上基线hubnav.live.js和nav.live.js后。基线为本批历史输入，后续发布必须重新核对当前线上基线，不直接重放。

服务器目标：/var/www/hub/hubnav.js、nav.js、navigation-experience.css；11个静态入口仅更新版本/样式引用；主站及formal路由仅更新导航资源注入。复用现有release_ui_finish发布器、共享锁、逐文件CAS、备份与回滚。没有修改业务数据库、定价参数、权限、采集、writer或定时任务。

最终版本引用：navigation-experience-20261103-v2。

发布档案：D:\共享资源\服务器\2026-11-03_FS导航体验改造。
代码工作分支：codex/navigation-experience-20261103。

## 回滚

按发布逆序回滚，每步使用同批release_ui.py、原manifest SHA和对应备份目录。先核对线上文件没有其他人后续修改；CAS不匹配时停止，不能用整个旧目录覆盖。

1. final-v2：manifest 11399199bee4370524e8ff4df6a6669c380801810eb5980e8b647d3ecb8e0f29，备份 /var/backups/fs-navigation-20261006/nav-20261103T070300Z。
2. entry-fix：manifest 4c165a31d4968680bc8ea47586fe29461a8201c29188daab438f66f15dedb02e，备份 /var/backups/fs-navigation-20261006/nav-20261103T070200Z。
3. static-v1：manifest d71405565d8110f69a5ef4525197fd3dbe857ded9a2b72e02d75b1f88b90d4ac，备份 /var/backups/fs-navigation-20261006/nav-20261103T070100Z。
4. v1：manifest 5bafa6f6b84de10bff9f373d9828fcb0b75a85ead97f89f273ae0286d5b2a210，备份 /var/backups/fs-navigation-20261006/nav-20261103T070000Z。

对应暂存目录均位于 /opt/fs-release-stage/navigation-experience-20261103-*。回滚命令格式为 python3 release_ui.py rollback <该批备份目录> <该批manifest SHA>。回滚后由原发布器检查并reload Nginx，真实入口复验。新CSS文件可保留为无引用资产，不手工删除。

设计参考：已读取 GitHub anthropics/skills 的 frontend-design/SKILL.md，采用明确层级、响应用户动作的适量动画、可访问性和减少动态效果原则；未安装外部运行代码或引入外部CDN依赖。
