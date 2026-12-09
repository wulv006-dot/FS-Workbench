"""Offline discovery of tracked documents outside the two knowledge roots."""
from collections import Counter, defaultdict
from pathlib import PurePosixPath
import re
import subprocess
from typing import NamedTuple


GUIDE = 'knowledge/CATALOG-EXTERNAL.md'
TEAM = 'docs/planning/report-methods-20261102/01-团队经营报告取数与分析规范.md'
PROFILE = '10-跨游戏复制时只改对的地方'
AION_REPORT = 'opt/d4follow/AION2三源跟价交付报告.html'
K_ROOTS = ('knowledge/', 'FC知识库/')


class Route(NamedTuple):
    topic: str
    question: str
    path: str
    kind: str
    use: str
    date: str = ''
    anchor: str = ''


# Describe what the linked passage can answer. A date is a document/section date.
ROUTES = (
    Route('Aion2', 'Kinah 的报价、货源不足和占位价保护从哪里复核？', 'opt/g2gfollow/README.md',
          '既有模块方法', '核原文的 G2G 范围、实际渠道和当期配置。', '2026-10-10', '定价口径2026-10-10-定案'),
    Route('D4', '经营取数如何选订单口径、商品与平台？', TEAM,
          '跨游戏方法', '原规范含 D4 调用示例。按本次授权查真实游戏、期间和完整性。'),
    Route('PoE2', '怎样在 Admin 与 Order 选中同一款游戏？', TEAM,
          '跨游戏方法', '从 PoE2 的 profile 查起，原表的映射日期已注明。查数前核本人可见目录。', anchor=PROFILE),
    Route('NBA', 'NBA 自动化的方向、优先级当时如何决定？', 'docs/collaboration/NBA-OWNERS-DECISION.md',
          '历史决定', '可追溯当时的方向与分工。具体参数、当前优先级与运行权限须另核。', '2026-10-05'),
    Route('NBA', '怎样处理 NBA2K 已完成订单的采购成本缺口？', 'docs/planning/fs-channel-dashboard-20261021/README.md',
          '有日期的口径记录', '查当时对 SCM 履约与 Order 缺项的处理，本期成本仍须核单。', anchor='用户已确认口径'),
    Route('MLB', 'MLB26 的销售与交付怎样选择同一游戏范围？', TEAM,
          '跨游戏方法', '沿 MLB26 的 Admin 与 Order 映射分别核实。新卡上架研究、模板与执行器按原件回查。', anchor=PROFILE),
    Route('Madden', 'Madden / NFL 的销售与发货如何选择游戏身份？', TEAM,
          '跨游戏方法', '看 NFL27 的历史映射。采集周期、售价和本期表现须回各自来源。', anchor=PROFILE),
    Route('WOW', '魔兽无限的双源库存与利润保护怎样解释？', 'opt/d4follow/WOW-DUAL-STOCK.md',
          '有日期的业务约定', '原文限定普通区服，另有 Hardcore 边界。实际供货与配置按所查时点核对。', '2026-11-08'),
    Route('RS', '区间利润和利润率采用什么时间轴？', 'docs/planning/rs-business-adapter-20261024/SHIPPING-CONTRACT.md',
          '有日期的口径更正', '原文限定 RS 的 Order 发货统计。与 Admin 付款观察值分别取数。'),
    Route('其他游戏', '冒险岛怀旧服、ARC、Dark and Darker 等看板如何区分游戏与站点？',
          'docs/planning/fs-game-dashboards-20261012/README.md', '历史范围约定',
          '查七游戏建设时的身份和筛选边界。其他版本、当前接口和上线情况另核。'),
    Route('跨游戏', '怎样跨游戏复用报告并核实游戏身份？', TEAM, '跨游戏方法',
          '含 FC、D4、Aion2、PoE2、NBA、NFL、MLB、CFB、RS、WOW 等历史映射。每次从真实范围目录确认。', anchor=PROFILE),
    Route('采购与经营看板', '销售、发货、采购毛利为何要区分站点、时间与币种？', 'docs/agents/dashboards.md',
          '项目合同导航', '沿相应看板契约核游戏、订单群体、退款及成本覆盖。'),
    Route('经营目标', '目标达成比较的是单站还是全站？', 'docs/planning/management-all-sites-20261025/CONTRACT.md',
          '有日期的范围约定', '原文限定经营管理台。业务看板、游戏筛选和目标期间各自核对。'),
    Route('金额单位', '如何追溯 ES 金额单位的更正？', 'docs/decisions/ADR-ES-AMOUNT-CURRENCY-20261018.md',
          '历史决定', '逐字段核币种和命名，涉及本期金额时再查现行数据合同。'),
    Route('客户', '怎样核订单买家、复购和客户维护的统计范围？', 'docs/agents/backend-access.md',
          '项目合同导航', '先选发起人的授权通道，再按发布截止和本人可见范围查。', anchor='customer-lifecycle'),
    Route('客户', '历史 ES 身份核验区分了哪些已确认字段与待核问题？',
          'docs/planning/customer-identity-upgrade-20261105/FIELD-CONTRACT.md', '阶段核验',
          '原文标明进行中。只在对应字段与来源范围内引用。'),
    Route('渠道与增长', '如何复盘获客成本、客户价值与回本期？',
          'docs/planning/report-methods-20261102/04-获客成本与客户价值复盘方法.md', '分析方法',
          '核新客范围、归因与观察期，历史数字只用于说明方法。'),
    Route('渠道与增长', '哪些游戏列入首期 SEO 的昨日快照？', 'docs/planning/seo-daily-four-games-20261104/SPEC.md',
          '历史需求范围', '该期覆盖 FC27、D4、Aion2 和 WoW Forever。核本次来源与回传深度。'),
    Route('渠道与增长', '自然搜索返回不足时，怎样解释排名覆盖？',
          'docs/planning/seo-daily-four-games-20261104/RETURNED-DEPTH-20261105.md', '取数方法',
          '看本次实际返回结果数量和查询范围。'),
    Route('渠道与增长', '优惠码、推荐人无码和自然对照怎样区分？', 'docs/planning/fs-channel-dashboard-20261021/README.md',
          '有日期的口径记录', '原件也含实施记录。查业务归因从已确认口径段落进入。', anchor='用户已确认口径'),
    Route('数据来源', '遇到跨站点、游戏或权限差异，从哪里发现实际可用的读操作？',
          'docs/planning/fs-data-connector-20261109/DATA-METHODS.md', '取数方法',
          '结合发起人授权、操作目录和分页覆盖使用。'),
    Route('报告', '怎样把经营数据转化为判断、行动和复查条件？',
          'docs/planning/operator-report-review-20261025/REVIEW-STANDARD.md', '分析方法',
          '按报告对象和证据强度取舍。'),
    Route('FC', '不同阶段的金币写入协议、价格与读回从哪里核？', 'docs/agents/fc-pricing.md',
          '项目合同导航', '回到对应计划、修订、写入协议和原操作。', anchor='pricing-contracts'),
    Route('FC', '经营复盘需要谁跟进销售、SEO 和广告？', 'docs/agents/reporting.md',
          '项目合同导航', '按 FC 项目分工和同一期间的经营证据查。', anchor='project-review'),
    Route('FC', '如何核日、周、月及自定义经营复盘的取数范围？', 'docs/planning/fc-project-review-20261119/README.md',
          '项目取数说明', '依所选游戏、期间和证据源核读回。'),
    Route('活动', '活动页如何衔接商品、领取、结账和追踪？', '.agents/skills/fc-activity-wiring/SKILL.md',
          '业务技能', '按本次活动的商品、页面与真实授权使用。'),
    Route('活动', '万圣节活动当时确定了什么，哪些仍是本地候选？',
          'docs/planning/activity-center-v3/HALLOWEEN51-DECISIONS.md', '历史决定与候选并存',
          '分段读取已确定事项、示例与待补条件。只用于当期活动回放。', '2026-10-26'),
    Route('渠道与增长', '怎样检查自然搜索、广告和落地页转化？', '.agents/skills/fc-growth-page-audit/SKILL.md',
          '业务技能', '分别查 SEO、Ads 与页面证据。'),
    Route('定价', '怎样审查价格合同、逐档写入与核价？', '.agents/skills/fc-pricing-change-review/SKILL.md',
          '业务技能', '选择本次协议，保留原写入身份与核验要求。'),
    Route('报告', '正式 FC 报告如何画图并交代单位和基准？', '.agents/skills/fc-report-visuals/SKILL.md',
          '业务技能', '按比较对象和报告用途选图。'),
    Route('报告', 'FC 周报怎样串起付款、客户、渠道与履约证据？', '.agents/skills/fc-weekly-business-review/SKILL.md',
          '业务技能', '按可比日期核对销售变化、行动负责人及复查指标。'),
    Route('报告', 'FC 月报怎样复用现役取数和分析方法？', '.agents/skills/fc27-monthly-report/SKILL.md',
          '业务技能', '按当期窗口、客户、采购与渠道覆盖复盘。'),
)

# These are lookup tags for original artifacts. Their contents never become a business answer.
LOOKUPS = {
    AION_REPORT: 'Aion2 三源跟价 历史交付',
    'aion2_dd373_local_collect_20261006/说明.md': 'Aion2 DD373 报价采集 历史技术资料',
    'docs/planning/fs-fc-admin-es-20261112/D4-READER-20261113.md': 'D4 共享订单接线',
    'docs/planning/halloween-checkout-recovery-20261028/D4-CART-20261028.md': 'D4 万圣节购物车 历史观察',
    'releases/rpg-console/console-v2-20261112/RELEASE.md': 'PoE2 D4 WOW Aion2 RPG 行情 参数 历史交付',
    'releases/ops/madden-browser-isolation-20261023/README.md': 'Madden NFL 采集隔离 历史交付',
    'docs/planning/mlb-admin-api-feasibility-20261012/README.md': 'MLB 新卡上架 建模 后台直连 历史可行性研究',
    '共享资源/MLB新卡上架/client/README.md': 'MLB 新卡上架 执行器',
    'opt/wowforever-bot/README.md': 'WOW 频道机器人',
    'docs/planning/fs-data-connector-20261109/DATA-SOURCES.md': 'Madden NBA MLB 只读 报价 新卡 候选操作 接线',
}

GAME_COVERAGE = {
    TEAM: 'FC26 FC27 D4 Aion2 MapleStory PoE2 NBA2K27 NFL27 MLB26 CFB27 RS ARC Raiders Dark and Darker '
          'WoW Forever Arena Breakout Infinite CoD BO7',
    'docs/planning/seo-daily-four-games-20261104/SPEC.md': 'FC27 D4 Aion2 WoW Forever',
    'docs/planning/fs-game-dashboards-20261012/README.md': 'RS MapleStory ARC Raiders Dark and Darker '
                                                          'WoW Forever Arena Breakout Infinite CoD BO7',
}

TAGS = {
    '定价 价格': ('pricing', 'price-', 'reprice', 'fc-coins', '金币', '报价'),
    '采购 履约 成本': ('procurement', 'shipping', 'cost', 'supplier'),
    '客户 复购 维护': ('buyer', 'customer', 'cohort', 'user-analytics', 'users-'),
    '活动 商品': ('activity', 'campaign', 'carnival', 'halloween', 'lucky-loot', 'matchday'),
    'SEO 自然搜索': ('seo', 'organic search', 'gsc'),
    '广告 Ads 投放': ('ads-', 'google-ads', 'pmax', 'paid-search', '广告'),
    '渠道 归因': ('channel', 'marketing', 'traffic', 'attribution', '渠道'),
    '报告 复盘': ('report', 'review-standard', 'storytelling', 'monthly', 'weekly'),
    '发布 验收 交付': ('acceptance', 'release', 'delivery', 'readback', 'handoff'),
    '经营 看板 毛利': ('dashboard', 'management', 'profit'),
    'FC': ('fc27', 'fc26', '/fc-', '/fc/', 'hermes-fc', 'fs-fc-', 'fc-pricing'),
    'D4 Diablo 暗黑4': ('/d4-', '/diablo-', '/d4/', ' d4', 'diablo iv'),
    'PoE2 流放之路2': ('poe2', 'path of exile 2'),
    'Aion2 永恒之塔2': ('aion2', 'aion 2'),
    'NBA NBA2K 篮球': ('nba',),
    'MLB The Show 棒球': ('mlb',),
    'Madden NFL 橄榄球': ('madden', 'nfl27'),
    'WOW 魔兽 魔兽无限': ('wow', '魔兽'),
}


def tracked_documents(root):
    # Git supplies names and blob IDs only. Do not open arbitrary documents, workbooks or raw evidence.
    git = ['git', '-c', 'safe.directory=' + str(root.resolve()), 'ls-files', '--stage', '-z', '--']
    raw = subprocess.check_output([*git, ':(icase)*.md', AION_REPORT], cwd=root)
    result = {}
    for entry in raw.decode().split('\0'):
        if not entry:
            continue
        metadata, path = entry.split('\t', 1)
        if not path.startswith(K_ROOTS):
            _, blob, stage = metadata.split()
            if stage != '0':
                raise ValueError('知识资料有待解决的 Git 冲突: ' + path)
            result[path] = blob
    return result


def origin(path):
    for prefix in ('docs/agents', 'docs/planning', '.agents/skills', '.claude/skills'):
        if path.startswith(prefix + '/'):
            return prefix
    return path.split('/', 1)[0] if '/' in path else '仓库顶层'


def path_date(path):
    # Date of the nearest path component, never an effective date or last-edit time.
    for component in reversed(path.split('/')):
        dates = re.findall(r'(?<!\d)(20\d{2})-?(0[1-9]|1[0-2])-?([0-2]\d|3[01])(?!\d)', component)
        if dates:
            return '-'.join(dates[-1])
    return ''


def provenance(path, routes, references):
    if path in references:
        return '五层索引原文（逐修订查状态）'
    if routes:
        return '、'.join(dict.fromkeys(r.kind for r in routes))
    if re.search(r'/(?:archive|archives)/|(?:[/_-])(?:pre-switch|before-|historical-)', path, re.I):
        return '归档或变更前版本（历史回放）'
    if path.startswith('candidates/') or re.search(r'/(?:candidates?|drafts?)/|(?:^|[-/])(?:candidate|draft)(?:[-.\d]|$)', path, re.I):
        return '候选或草稿（仅审阅）'
    if path.startswith('.claude/skills/'):
        return '技能镜像（回查项目源）'
    if path.startswith('.agents/skills/'):
        return '项目技能配套资料'
    if path.startswith('skills/'):
        return '独立技能副本（核来源版本）'
    if path.startswith('releases/') and '/skills/' in path:
        return '发布包内的技能与示例（历史资料）'
    if path in LOOKUPS or path.startswith(('releases/', 'docs/ops/', 'ops/')):
        return '技术或发布档案（原始回查）'
    name = PurePosixPath(path).name
    if re.search(r'/(?:deploy|handoffs?|evidence|fixtures|tests)/', path, re.I) or re.search(
            r'(?:delivery|acceptance|deploy|release|source-map|handoff|handover|rollback|readback|recovery|implementation|'
            r'progress|readiness|technical|交接|验收|部署|故障|回执)', name, re.I):
        return '技术或交付档案（原始回查）'
    if path.startswith(('docs/agents/', 'docs/collaboration/', 'docs/integration/', 'docs/memory/')):
        return '项目协作与维护说明（原始回查）'
    if re.search(r'contract|baseline|field-guide|user-guide|policy|protocol|合同|口径|规范', name, re.I):
        return '合同或口径资料（适用段落待核）'
    if re.search(r'plan|spec|design|proposal|方案|模板', name, re.I):
        return '方案或设计（确认范围待核）'
    if re.search(r'decision|裁定|决定', name, re.I):
        return '决策材料（按原决定核状态）'
    return '项目原文（用途与时点待核）'


def route_map():
    grouped = defaultdict(list)
    for route in ROUTES:
        grouped[route.path].append(route)
    return grouped


def search(documents, entries, query):
    terms = query.casefold().split()
    if not terms:
        raise ValueError('请输入业务问题、游戏、状态或路径关键词')
    routes = route_map()
    refs = defaultdict(list)
    for row in entries:
        refs[row['source']['path']].append(f"{row['id']}@{row['revision']} {row['layer']}/{row['status']}")
    matches = []
    for path, blob in sorted(documents.items()):
        links = routes.get(path, [])
        kind = provenance(path, links, refs)
        questions = ' '.join(f'{r.topic} {r.question}' for r in links)
        context = ' '.join([path, kind, questions, LOOKUPS.get(path, ''), GAME_COVERAGE.get(path, ''), *refs.get(path, [])]).casefold()
        tags = [tag for tag, patterns in TAGS.items() if any(p in context for p in patterns)]
        dates = sorted({r.date or path_date(path) for r in links} - {''})
        date = '、'.join(dates) or path_date(path) or '未标日期'
        haystack = ' '.join([context, *tags, date, blob]).casefold()
        if all(term in haystack for term in terms):
            revisions = '、'.join(refs.get(path, []))
            version = f' | {revisions}' if revisions else ''
            matches.append((0 if links else 1, path, f'{kind} | {date} | {path} | Git {blob[:12]}{version}'))
    return [line for _, _, line in sorted(matches)]


def counts(documents, entries):
    references = {r['source']['path'] for r in entries}
    routes = route_map()
    by_kind = Counter(provenance(p, routes.get(p, []), references) for p in documents)
    return Counter(origin(p) for p in documents), by_kind


def guide(documents, link, current_hash):
    missing = (set(route_map()) | set(LOOKUPS) | set(GAME_COVERAGE)) - documents.keys()
    if missing:
        raise ValueError('根外入口缺少 Git 原件: ' + ', '.join(sorted(missing)))
    versions = {path: current_hash(path)[:12] for path in route_map()}
    lines = ['# 各游戏与共用业务资料', '', link('返回 MMOEXP 知识总目录', 'knowledge/CATALOG.md'),
             '', '按游戏或业务问题选原文。末列标出原文或路径所载日期及原文 SHA-256 前 12 位（LF），未标日期的保留内容版本。'
             '五层条目的层级、状态和适用段落沿用总目录。实际查询、写入与发布沿本次身份和授权。',
             '', '## 按游戏查', '', '| 游戏 | 业务问题 | 资料性质与使用范围 | 原文 |', '| --- | --- | --- | --- |']
    for route in ROUTES:
        if route.topic == '跨游戏':
            lines.extend(['', '## 共用方法、FC 与项目技能', '', '| 主题 | 业务问题 | 资料性质与使用范围 | 原文 |',
                          '| --- | --- | --- | --- |'])
        date = route.date or path_date(route.path)
        ref = link(f'{date or "原文"} · {versions[route.path]}', route.path, route.anchor)
        lines.append(f'| {route.topic} | {route.question} | {route.kind}。{route.use} | {ref} |')
    lines.extend(['', '## 按原件回查', '',
                  '在仓库运行 `python tools/knowledge_directory.py --find "PoE2"`。可换成 `Madden 采集`、'
                  '`MLB 上架`、`候选 定价` 或 `docs/planning/rs-business-adapter`。多个词同时匹配。'
                  '先显示五层索引、无独立 ID 资料和审核历史。末组根外原件列出资料性质、资料或路径日期、仓库路径和 Git 暂存区对象版本。',
                  '', 'Aion2 三源跟价报告、D4 订单接线、RPG 控制台、Madden 采集隔离、MLB 本机执行器和 WOW '
                  '频道机器人可按游戏和名称回查原记录。技术说明与交付回执只说明对应实现或过去的验证。',
                  '', '## 盘点边界', '',
                  '首批交付提交 `642d8d68` 的两个知识根已有 180 个源文件，另有两册生成目录。'
                  '本批枚举该基线下两个知识根之外的全部 1,039 份 Git 在册 Markdown，以及单列的 1 份 Aion2 历史交付 HTML，'
                  '合计 **1,040 份原件**。其中 `docs/agents/` 有 12 份，`docs/planning/` 有 580 份。'
                  '两个知识根内的 180 个源文件单独计数。首批五层索引额外引用的 9 份根外原文，已计入这里的 1,040 份。',
                  '', '运行 `python tools/knowledge_directory.py --inventory` 可查看本工作树按目录、资料性质计算的实时分母。'
                  '新入 Git 的根外 Markdown 自动可查，只有明确登记的业务入口进入上表。其他原件可按路径、资料性质或已有主题词查询。',
                  '', '`.agents/skills/` 为项目技能入口，`.claude/skills/` 镜像、'
                  '`candidates/` 候选、`releases/` 冻结交付分别计数。程序、数据映射、UI、测试材料和 MLB 工作簿沿模块、'
                  '模板或交付清单查看。例如 PoE2 计算沿 `opt/d4follow/poe2_align.py`，NBA 写入沿 '
                  '`opt/nba-reprice/backend/write_contract.py`，MLB 导入与模板沿 `mlb_admin_import_20261012/` 和 '
                  '`共享资源/MLB新卡上架/`。私有审批、实时订单、凭据、外部知识系统和生产会话回执保留在各自受限入口。'])
    return '\n'.join(lines) + '\n'
