"""Editorial search terms for the offline directory. Status and revisions come from the sources."""

PRICING = '金币定价与采购履约'
CUSTOMERS = '订单、商品与客户'
REPORTS = '经营看板、渠道与报告'
OPERATIONS = '知识维护、权限与交付'

# Stable IDs may have several revisions. Classify the question once.
QUESTIONS = {
    'fc.pricing.constraints': (PRICING, '这笔金币操作适用哪一版财务和竞品约束？'),
    'fc.pricing.v3': (PRICING, 'V6.1 如何确定市场定位、分段目标和调价阶段？'),
    'fs.pricing.parameter-identity': (PRICING, '同名价格参数和成本分别用于哪一步？'),
    'fs.procurement.inputs': (PRICING, '采购成本、供应商报价和发货从哪里核？'),
    'fs.finance.procurement': (PRICING, '同单采购毛利怎样算，缺成本怎样处理？'),
    'fc.pricing.decision.three-platform-100k': (PRICING, '旧标量为何按三平台、100K 实交解释？'),
    'fc.pricing.experience.platform-discount': (PRICING, '旧标量案例怎样核平台和折扣？'),
    'fc.pricing.experience.lootbar-source-availability': (PRICING, '如何复查 Lootbar 报价源可用性？'),
    'fc.history.natural-1821': (PRICING, '早期定价的 18:21 自然轮验证了什么？'),
    'fs.data.sources': (CUSTOMERS, 'Admin、Order 与其他数据源分别回答什么？'),
    'fs.data.currency': (CUSTOMERS, '订单收入、成本和数量用什么单位？'),
    'fs.product.identity': (CUSTOMERS, '怎样确认游戏、商品、平台和查询范围？'),
    'fs.customer.identity': (CUSTOMERS, '游客、注册用户和去重买家怎样区分？'),
    'fs.customer.lifecycle': (CUSTOMERS, '怎样查复购、生命周期和客户维护名单？'),
    'fs.orders.email_export': (CUSTOMERS, '怎样筛选跨月、多游戏订单并导出邮箱？'),
    'fc.evolutions.experience.current-state-cutover': (CUSTOMERS, 'Evolutions 等商品切换时怎样核现场状态？'),
    'fs.dashboard.shipping-profit': (REPORTS, '看板按什么期间统计发货和人民币毛利？'),
    'fc.dashboard.category': (REPORTS, 'FC 看板商品分类与订单利润候选为何归档？'),
    'fc.marketing.retention-email': (CUSTOMERS, '老客邮件发什么、何时停发？'),
    'fc.marketing.attribution': (REPORTS, '折扣码、订单来源和流量归因怎样核？'),
    'fs.decision.pmax-authority-20261023': (REPORTS, 'PMax 渠道归因当时依据什么决定？'),
    'fc.reporting.business': (REPORTS, '复盘商品、客户、活动和定价要核哪些业务事实？'),
    'fc.reporting.data': (REPORTS, '周月报从哪里取数，怎样计算和比较？'),
    'fc.reporting.methods': (REPORTS, 'FC 日报、周报和月报从哪一份方法开始？'),
    'fc.reporting.report': (REPORTS, '怎样用图表呈现经营判断和行动？'),
    'fc.reporting.maintenance': (REPORTS, '报告方法怎样维护、审核和记录采用情况？'),
    'mmoexp.knowledge.navigation': (OPERATIONS, '按业务问题怎样选合同和证据？怎样核对 FC27 球员更新、补图、SBC 金币组合、Packs 与 Bundle？'),
    'fs.learning.methods': (OPERATIONS, 'Hermes 如何学习并复核业务判断？'),
    'fs.project.execution': (OPERATIONS, '任务、授权、发布和真实验收按什么约定执行？'),
    'fs.experience.archive-cycle': (OPERATIONS, '怎样复查日报归档周期的验证范围？'),
    'fs.decision.aion2-distribution-20261023': (REPORTS, 'Aion2 优惠码何时更正为分销分类？'),
    'fs.history.old-prs-20261210': (OPERATIONS, '十条旧 PR 的原始回执、退役方案与回归测试存在哪里？'),
    'fs.candidate.layering': (OPERATIONS, '原知识分层提议如何归档？'),
}

# These Git documents have no independent knowledge ID. Keep their actual role visible.
MANUAL = {
    'FC知识库/README.md': (REPORTS, 'FC 报告与知识维护有哪些人工入口？', '导航', '转到对应方法或正式条目'),
    'knowledge/README.md': (OPERATIONS, '知识读取、发布与消费从哪里开始？', '导航', '按任务和身份查索引'),
    'knowledge/GLOSSARY.md': (OPERATIONS, '现行、经验、候选分别是什么意思？', '术语', '解释目录用语'),
    'knowledge/RELEASED.json': (OPERATIONS, '首批知识发布交付了哪些范围？', '历史发布记录', '只核原发布时点和范围'),
    'knowledge/volatile-params.json': (OPERATIONS, '改哪些代码参数要同步知识原文和修订？', 'CI 配置', '核对 pr-fast 登记的参数与目标条目'),
    'knowledge/scm-procurement.md': (PRICING, '如何查落选报价、供应资格和分批发货？', '取数说明', '先核本人可见操作与采购条目'),
    'knowledge/reporting/fc-project-owner.md': (REPORTS, '经营复盘中的 SEO、广告和其他事项交给谁？', '协作说明', '核项目负责人和本次任务范围'),
    'knowledge/reporting/fc27-monthly/DELIVERY.md': (REPORTS, '各版报告方法如何交付，哪些入口曾实测？', '历史交付记录', '按记录日期和入口查验收'),
}
for skill in ('data-storytelling', 'report-html-authoring'):
    folder = f'knowledge/reporting/operator-report-core-20261025/{skill}'
    MANUAL[f'{folder}/SKILL.md'] = (REPORTS, f'{skill} 的报告方法如何撰写和审核？', '技能方法稿', '实际加载另核技能版本')
    MANUAL[f'{folder}/references/operator-report-core-20261025.md'] = (
        REPORTS, f'{skill} 有哪些报告判断和审核例解？', '方法参考', '结合适用范围查阅')

# Only topical labels from already redacted record.json files. Never export memory prose.
MEMORY_QUESTIONS = {
    'native:d2ec18ec': '联网任务的授权范围',
    'native:41537c81': 'FC 与 FS 故障修复授权记录',
    'native:bf793f0a': '报告中的经营判断、比较与因果',
    'native:4e79b302': '个人记忆整理的审核记录',
    'native:3ef295ad': '故障修复与发布顺序',
    'native:a2aafba7': '长期记忆整理与历史导航',
    'native:c5ec37b0': '会话接入目标与已验能力',
    'native:91299862': '权威入口与候选审核',
    'native:3c5570d3': '协作职责与授权边界',
    'native:d4410279': '报告取数与采购毛利口径',
}

SKILL_SUBJECTS = {
    'skill:bd71eee2': '按负责人和事件核对租约',
    'skill:79bb2e18': '业务裁定与候选审核',
    'skill:7dcd51bc': '排查准备循环和重试停滞',
    'skill:2cf9cca7': '用量、缓存与费用对账',
    'skill:5bc64ec8': '派单线程接管回执',
    'skill:016c11fa': '入口、采样、告警与恢复核验',
    'skill:ead91ec9': '分页游标、错误映射与原请求',
    'skill:48811a76': '事件租约、日报交付与消息读回',
    'skill:c260ae42': '原消息身份与长期裁定',
}
