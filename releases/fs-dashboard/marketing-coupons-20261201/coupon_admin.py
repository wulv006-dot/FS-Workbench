"""Fixed Admin routes through the existing loopback signers. No automatic write retries."""
import json
import math
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, ProxyHandler, build_opener

TZ = timezone(timedelta(hours=8))
COUPON = '/admin/market.Coupon/'
LOG = '/admin/user.MemberCouponLog/'
GRANT = '/admin/market.CouponGrant/'
SCENES = ['', '注册', '赠送', '活动页面', '后台定向']
TYPES = ['通用', '货币', '物品', '账号', '代练', '代练包', 'CDK', '礼品卡', '充值', '陪玩']


class Rejected(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Admin:
    def __init__(self, actor):
        self.port = 8911 if actor.lower() in ('chenchao', 'dachao', '陈超') else 8912

    def request(self, path, query=None, body=None):
        url = 'http://127.0.0.1:%d%s' % (self.port, path)
        if query:
            url += '?' + urlencode(query)
        req = Request(url, data=None if body is None else json.dumps(body).encode(),
                      headers={'Content-Type': 'application/json'})
        with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=90) as res:
            raw = res.read(32 * 1024 * 1024 + 1)
        if len(raw) > 32 * 1024 * 1024:
            raise ValueError('后台数据过大，请缩小范围')
        reply = json.loads(raw)
        if reply.get('code') != 1:
            if reply.get('code') == 401:
                raise Rejected('当前 API 账号没有该操作权限')
            raise ValueError('后台未确认操作：' + str(reply.get('msg') or reply.get('code'))[:180])
        return reply.get('data') or {}

    def report(self, job):
        url='http://127.0.0.1:%d%sdownloadReport?' % (self.port,GRANT) + urlencode({'job_id':job})
        with build_opener(ProxyHandler({}),NoRedirect()).open(url,timeout=45) as response:
            raw=response.read(32*1024*1024+1)
            kind=response.headers.get_content_type()
        if len(raw)>32*1024*1024 or not raw or raw.lstrip()[:1] in (b'{',b'[',b'<'):
            raise ValueError('后台尚未提供可下载的报告')
        if raw.startswith(b'PK\x03\x04'):
            return raw,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','coupon-report.xlsx'
        if kind not in ('text/csv','text/plain','application/octet-stream','application/vnd.ms-excel'):
            raise ValueError('后台返回的报告格式未知')
        return raw,'text/csv','coupon-report.csv'

    def listing(self, path, filters=(), page=1, size=100):
        query = {'page': page, 'limit': size, 'order': 'id,desc'}
        for i, (field, operator, value) in enumerate(filters):
            prefix = 'search[%d]' % i
            query.update({prefix+'[field]':field,prefix+'[operator]':operator,prefix+'[val]':value})
            if field == 'use_time':
                query[prefix+'[render]'] = 'datetime'
        data = self.request(path, query)
        if not isinstance(data.get('list'), list) or int(data.get('total', -1)) < 0:
            raise ValueError('后台分页响应不完整')
        return data

    def templates(self):
        result = []
        seen = set()
        page = 1
        while True:
            data = self.listing(COUPON+'index', page=page)
            rows = data['list']
            total = int(data['total'])
            if page == 1:
                expected = total
            if total != expected or total > 50000:
                raise ValueError('模板列表已变化或数量过大，请重新加载')
            for row in rows:
                if row['id'] in seen:
                    raise ValueError('后台返回重复的模板分页')
                seen.add(row['id'])
                result.append(row)
            if len(result) == total:
                return result
            if not rows or len(result) > total:
                raise ValueError('后台模板分页不完整')
            page += 1


def moment(value):
    if not value:
        return ''
    if isinstance(value,(int,float)) or str(value).isdigit():
        return datetime.fromtimestamp(float(value), TZ).isoformat()
    return str(value).strip().replace(' ', 'T') + ('' if '+' in str(value) or str(value).endswith('Z') else '+08:00')


def number(value):
    if value is None or value == '':
        return None
    n = float(value)
    return n if math.isfinite(n) else None


def template(r):
    scene, category = int(r['fetch_scene']), int(r['product_type'] or 0)
    return dict(id=str(r['id']),backendId=str(r['id']),name=r['title'],businessCode=r.get('param_code') or '',
                site=(r.get('site') or {}).get('full_title') or ('全部站点' if not int(r['site_id']) else str(r['site_id'])),
                siteId=int(r['site_id']),gameId=int(r['game_id'] or 0),game=(r.get('game') or {}).get('title') or '不限',
                category=TYPES[category] if 0<=category<len(TYPES) else str(category),
                scene=SCENES[scene] if 0<scene<len(SCENES) else str(scene),type={1:'fixed',2:'percent',3:'converted'}.get(int(r['mode_type']),'unknown'),
                value=r['reduce'],minimum=r['attain'],cap=r.get('max_reduce'),currency='USD',product=str(r.get('goods_id') or '不限'),
                limit=r['limit_qty'],perUser=r['repeat_qty'],claimed=int(r['fetch_qty']),used=int(r['used_qty']),
                state='enabled' if int(r['status'])==1 else 'paused',validity='absolute' if int(r['time_effect'])==1 else 'relative',
                start=moment(r['start_time']),end=moment(r['end_time']),days=r.get('days') or 0,stack=bool(int(r['is_open'] or 0)),
                createdAt=moment(r['create_time']),updatedAt=moment(r['update_time']),url=r.get('jump_url') or '',note=r.get('brief') or '')


def redemption(r):
    order, member = r.get('order') or {}, r.get('member') or {}
    address = member.get('usname') or ''
    return dict(id=str(r['id']),couponId=str(r['coupon_id']),name=r['title'],order=r['order_no'],
                member=address or str(r.get('member_id') or ''),memberEmail=address if '@' in address and '*' not in address else '',
                memberCouponId=str(r.get('member_coupon_id') or ''),site=(r.get('site') or {}).get('full_title') or '',
                batchId=(r.get('memberCoupon') or {}).get('grant_batch_no'),paymentStatus={'0':'未支付','1':'已支付'}.get(str(r['status']),'未知'),
                amount=number(order.get('before_discount')),discount=number(r.get('discount_amount')),paidAmount=number(order.get('amount')),
                usedAt=moment(r['use_time']),repeatCount=None if r.get('repurchase_count') is None else int(r['repurchase_count']),
                repeatAmount=number(r.get('repurchase_amount')))
