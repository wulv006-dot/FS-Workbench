"""Catalog declarations for the optional GameSCM procurement reads."""

PERMISSION = '/api/fc27/cloud/monitor'
LIMITS = {'timeout_seconds': 25, 'response_bytes': 4194304, 'request_bytes': 16384}
DAY = {'type': 'string', 'pattern': '[0-9]{4}-[0-9]{2}-[0-9]{2}'}
OPS = {
    'scm.comparisons': ('按比价单创建日分页查询 MMOEXP FC27 Coins 中标及落选报价；空页也需按 next_page 续读。',
                        {'start': DAY, 'end': DAY, 'page': {'type': 'integer', 'minimum': 1, 'maximum': 100000}}),
    'scm.candidates': ('按比价 ID 查询候选资格、原因、报价币种与中标状态。',
                       {'id': {'type': 'integer', 'minimum': 1}}),
    'scm.shipments': ('按采购单号查询发货与调整批次、实际数量、金额、币种和终批状态；含跨周批次。',
                      {'purchase_order_no': {'type': 'string', 'pattern': 'PO[0-9]{1,40}'}}),
}


def operations():
    for name, (description, properties) in OPS.items():
        yield {'name': name, 'module': 'scm-procurement', 'adapter': 'scm',
               'path': PERMISSION, 'method': 'GET', 'permission_path': PERMISSION,
               'input_schema': {'type': 'object', 'properties': properties, 'required': list(properties),
                                'additionalProperties': False},
               'description': description, 'limits': LIMITS, 'fixed': {}, 'path_parameters': [],
               'provenance': {'source': 'fs_mcp_connector/scm.py', 'upstream': 'GameSCM buyer OpenAPI',
                              'scope': 'mmoexp / FC 27 Coins', 'timezone': 'Asia/Shanghai',
                              'mapping_status': 'upstream_week_reconciled_FS_production_not_verified'}}


def register(document):
    document['operations'].extend(operations())
    document['data_methods']['guides'].append({
        'id': 'fc27_scm_procurement',
        'operations': ['scm.comparisons', 'scm.candidates', 'scm.shipments'],
        'sources': ['scm_procurement'],
        'guidance': '按北京时间比价创建日取 comparisons（含首尾、最多31天）。用 id 查 candidates，'
                    '按 eligible、is_awarded 和币种判断同场选标；遍历 purchase_order_nos 查 shipments。'
                    'FS 展示数组沿 next_offset 读完，再沿 next_page 读业务页，空页也续读。'
                    '发货按 ship_time，补以前创建、本期发货的采购单。实际成本和来单、人工接手时间回 Order 核实。'
    })
