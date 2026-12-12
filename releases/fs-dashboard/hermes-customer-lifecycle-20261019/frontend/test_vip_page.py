"""Browser regression for the original FS tracking entry and weekly follow-up workflow."""
from base64 import b64encode
import csv
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
from time import sleep
import sys
import subprocess
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path.cwd()
ASSETS = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
CAPTURE = Path(sys.argv[2]) if len(sys.argv) > 2 else None
ROUTE = "/dashboard/customers/"
WEB = "https://fs.invalid" + ROUTE
EMAIL_IMAGES = ('edm-7-1-mmoexp-logo-darkbg.png', 'edm-7-1-max-mascot.png')
XLSX_FIXTURE = b'mamba-workbook-file'
WEEK = "2026-11-16"
CASE_ID = "7" * 32
RETURNED_ID = "8" * 32
NOW = "2026-11-20T02:00:00Z"
EMAIL = "player-follow-up@example.invalid"
LAYOUT_LONG_TEXT = "查看上次有效购买、最近用券和原发券批次，核实客户身份与回购资格。" * 4
CONFIG = {
    "profile": "FC27", "site_id": 266, "product_types": ["Coins", "Items"],
    "min_order_usd_exclusive": "500", "max_discount_usd_exclusive": "25",
    "customer_flags": ["new", "old"], "enabled": True, "version": 1,
}
SHARED = {
    "navigation-experience.css": ("ui-system/modules/navigation-experience/navigation-experience.css", "text/css"),
    "fs-tokens.css": ("ui-system/tokens/fs-tokens.css", "text/css"),
    "fs-ui.css": ("ui-system/components/fs-ui.css", "text/css"),
    "fs-theme.js": ("ui-system/adapters/fs-theme.js", "text/javascript"),
    "nav.js": ("ui-system/modules/navigation-experience/candidate/nav.js", "text/javascript"),
    "hubnav.js": ("ui-system/modules/navigation-experience/candidate/hubnav.js", "text/javascript"),
    "hermes-nav.css": ("ui-system/adapters/hermes-nav.css", "text/css"),
}
CUSTOMERS = [
    {"case_id": CASE_ID, "email": EMAIL, "uid": 204800, "country": "United States", "owner": None,
     "guidance": {"priority": "after_sales", "reason": "上一笔付款已有售后标记，优先核实交付进度。"
                  "过去30天订单比较已归档，首轮维护需要保留订单、退款、时间、平台和站点的完整背景。"
                  "确认客户得到协助后再考虑下一步。"},
     "status": "queued", "can_update": True, "last_paid_at": "2026-11-02T02:00:00Z",
     "events": [], "outcome": {"status": "immature", "kind": "unknown"}},
    {"case_id": "9" * 32, "email": "long-customer-identifier-for-layout@example.invalid", "uid": None,
     "owner": "DY", "can_update": False, "carried_over": True,
     "guidance": {"priority": "due", "reason": "近半月暂无已付款记录，安排本周复核。"}, "status": "assigned",
     "next_review_day": "2026-11-21", "events": [],
     "outcome": {"status": "partial", "kind": "unknown"}},
    {"case_id": RETURNED_ID, "email": "returning-player@example.invalid", "uid": 104819,
     "guidance": {"priority": "review", "reason": "观察单已付款。"}, "status": "returned",
     "can_update": False, "events": [], "outcome": {"kind": "natural", "status": "immature", "paid_usd": "575.20"}},
]
CUSTOMERS.extend({
    "case_id": f"{100 + i:032x}", "email": f"fixture-player-{i}@example.invalid", "uid": 300000 + i,
    "owner": "wulv" if i < 2 else None, "can_update": True,
    "status": "contacted" if i < 2 else "queued",
    "events": [{"event": "contacted", "actor": "wulv", "at": NOW}] + (
        [{"event": "feedback", "actor": "wulv", "at": NOW}] if i == 1 else []
    ) if i < 2 else [],
    "guidance": {"priority": "due", "reason": "需复核近半月付款证据。"},
    "outcome": {"status": "immature", "kind": "unknown"},
} for i in range(24))
SUMMARY = {
    "people": len(CUSTOMERS), "new_people": len(CUSTOMERS) - 1, "carried_people": 1, "closed_people": 0,
    "contacted_people": 2, "natural_people": 1, "natural_usd": "575.20",
    "post_contact_people": 0, "post_contact_usd": "0.00", "immature_people": 1, "unknown_people": 1,
}


def install(page, *, admin=True, bulk=False, weekly=True, late_phase=False, health=False, retention=False):
    items = json.loads(json.dumps(CUSTOMERS))
    state = {"events": [], "receipt": {}, "queries": [], "deny_week": False, "errors": [],
             "viewer": "wulv", "bulk_requests": [], "phase_posts": [], "bad_bulk_read": False, "first_bulk_unknown": True, "deny_config": False}
    if bulk:
        items = [
            dict(case_id=f"{i + 1000:032x}", email=f"bulk-{i}@example.invalid", uid=f"{i + 2000}",
                 country="United States", status="queued", guidance={"priority": "due", "reason": "测试复核"},
                 can_update=True, can_bulk_claim=i < 103, events=[], outcome={"kind": "unknown"})
            for i in range(107)
        ]
        items[0].update(email=' =SUM(1,2)', uid='0000000123', country='United "States", test',
                        days_since_last_paid=0, last_paid_at="2026-11-20T02:15:00Z",
                        windows={"month":{"salesUsd":"31.25"}, "firstHalf":{"salesUsd":"31.25"},
                                 "secondHalf":{"salesUsd":"0.00"}})
        items[0]["guidance"].update(reason='第一行含"引号",逗号\n第二行', purchase_days=0, median_gap_days=4.5)
        items[1]["uid"] = "12345678901234567"
        items[2]["uid"] = None
        items[-1].update(status="returned", outcome={"kind": "natural"})

    def route(request):
        url = urlparse(request.request.url)
        name = url.path.rsplit("/", 1)[-1]
        if url.path == ROUTE:
            return request.fulfill(body=(ASSETS / "index.html").read_bytes(), content_type="text/html")
        if url.path == ROUTE + 'reconcile/':
            return request.fulfill(body=(ASSETS / 'reconcile.html').read_bytes(), content_type='text/html')
        if url.path.startswith(ROUTE) and name == "phase.js" and late_phase:
            # Delay the script response while preserving the browser's ordered defer execution.
            sleep(0.6)
            return request.fulfill(body=(ASSETS / name).read_bytes(), content_type="text/javascript")
        if url.path.startswith(ROUTE) and name in ("page.js", "page.css", "phase.js"):
            return request.fulfill(body=(ASSETS / name).read_bytes(),
                                   content_type="text/javascript" if name.endswith(".js") else "text/css")
        if name in SHARED:
            source, content_type = SHARED[name]
            return request.fulfill(body=(ROOT / source).read_bytes(), content_type=content_type)
        if not url.path.endswith("/advisor.json"):
            return request.fulfill(status=404)
        if not admin:
            return request.fulfill(status=403, json={"error": "admin_required"})
        if request.request.method == "POST":
            body = request.request.post_data_json
            assert body["kind"] == "hermes_customer_tracking"
            assert request.request.headers["x-fs-advisor-action"] == "submit"
            def campaign_task(result, *, pending=False, error=None):
                tasks = state.setdefault('campaign_tasks', {})
                task_id = str(len(tasks) + 1)
                tasks[task_id] = dict(result=result, pending=pending, error=error)
                return request.fulfill(status=202, json=dict(task_id=task_id))
            if body['action'] == 'phase_zone':
                summary = dict(ready=3, pending=2, manual=1, week=WEEK,
                               whatsapp_today=dict(count=21, limit=20), dispatch=dict(issued=1),
                               contacts=dict(whatsapp=2, email=1, other=0))
                return campaign_task(summary | state.get('zone_summary', {}))
            if body['action'] == 'phase_customer_search':
                return campaign_task(dict(items=[], total=0))
            if body['action'] == 'phase_mid_simulate':
                limit = body.get('daily_limit', 120)
                return campaign_task(dict(days=[dict(day='2026-11-19', status='unobserved'),
                    dict(day='2026-11-20', mail_available=True, current_daily_limit=20,
                         simulated_daily_limit=limit, remaining=limit-30, rows=[
                        dict(band='200-499', stage='lost', in_stage=30, order_eligible=28, unique_email=25,
                             after_guards=20, enrollment=20, control=3, treatment=17, subscribed=16,
                             unsubscribed=0, missing=8, unknown=1)])]))
            if body['action'] == 'phase_mid_effects':
                day, period = body['as_of'] or '2026-11-19', body['period']
                return campaign_task(dict(as_of=day, period=period, orders_through=NOW,
                    contacted=dict(enrolled=60, returned=5, orders=6, paid_usd='125.50', gross_usd='30.00', missing_cost_orders=2),
                    groups=[dict(enrolled=80, returned=10, window_unavailable=0),
                            dict(enrolled=20, returned=2, window_unavailable=0)],
                    difference=dict(repurchase_rate_difference=.025, gross_usd_per_member_difference=None), items=[
                    dict(band='200-499', arm='treatment', enrolled=80, delivered=75, repurchase_rate=.12,
                         gross_usd_per_member=None, paid_coupon_orders=8, missing_cost_orders=2, cost_coverage=.8),
                    dict(band='200-499', arm='control', enrolled=20, delivered=0, repurchase_rate=.1,
                         gross_usd_per_member='2.00', paid_coupon_orders=0, missing_cost_orders=0, cost_coverage=1)],
                    differences=[dict(band='200-499', repurchase_rate_difference=.02,
                                      gross_usd_per_member_difference=None, realized_gross_usd_difference=None)]))
            if body['action'] == 'phase_campaign_preview':
                assert body['filters'] == {'country': 'GB', 'engaged': True}
                if state.pop('fail_campaign_preview', False):
                    return campaign_task(None, error='campaign_email_ledger_unavailable')
                return campaign_task(dict(count=14, fingerprint='fixture', as_of=NOW,
                    excluded=dict(blacklisted=2, recent_auto_email=3, frequency_30d=1), engagement='近 90 天 FS 互动或 FC27 付款'),
                    pending=True)
            if body['action'] == 'phase_campaign_prepare':
                assert body['fingerprint'] == 'fixture' and body['planned_at'] == '2026-12-20T18:00+08:00'
                state['campaign'] = dict(tag='CAMP-20261220-winter-sale', name=body['name'],
                    planned_at=body['planned_at'], actual_at=None, count=14, state='attention', accepted=11,
                    final_count=11, manual=2, excluded=0, unresolved=1, issue='campaign_event_unknown')
                return campaign_task(dict(tag=state['campaign']['tag'], state='queued'))
            if body['action'] == 'phase_campaign_export':
                assert body['tag'] == state['campaign']['tag']
                state['campaign'].update(final_count=12, manual=1, excluded=1)
                if body.get('format') == 'xlsx':
                    return request.fulfill(json=dict(filename=body['tag']+'-mamba.xlsx', count=1,
                        xlsx=b64encode(XLSX_FIXTURE).decode('ascii'), filtered_count=1))
                return request.fulfill(json=dict(filtered_count=1,
                    items=[dict(email='campaign-fixture@example.invalid', tags=[body['tag']])]))
            if body['action'] == 'phase_campaign_void':
                assert body['tag'] == state['campaign']['tag'] and state['campaign']['actual_at'] is None
                state['campaign']['state'] = 'void'
                return request.fulfill(json=dict(tag=body['tag'], state='void'))
            if body['action'] == 'phase_campaign_retry':
                assert body['tag'] == state['campaign']['tag'] and state['campaign']['actual_at']
                state['campaign'].update(state='ready', accepted=12, final_count=13, unresolved=0, issue=None)
                return request.fulfill(json=dict(tag=body['tag'], state='queued'))
            if body['action'] == 'phase_campaign_sent':
                assert body['mamba_id'] == 'fixture-campaign'
                assert (body['sent_count'], body['coupon_id'], body['coupon_batch']) == (12, '812', None)
                assert body['receipts'] == {'delivered': 11, 'clicked': 0}
                state['campaign'].update(actual_at=body['actual_at'], mamba_id=body['mamba_id'],
                                         sent_count=12, coupon_id='812', receipts=body['receipts'])
                return request.fulfill(json=dict(tag=body['tag'], actual_at=body['actual_at']))
            if body['action'] == 'phase_campaign_review':
                assert body['tag'] == state['campaign']['tag']
                if 'campaign_effects' in state:
                    return campaign_task(state['campaign_effects'])
                return campaign_task(dict(state='ready', start=NOW, end='2026-11-27T02:00:00Z',
                    orders=5, amount_usd='500.23', coupon_orders=2, unknown_amount_orders=0, unknown_coupon_orders=0,
                    utm_orders=None, utm_scope='FS 订单投影没有 utm_campaign 字段', coupon_scope='campaign_coupon',
                    pending_members=state['campaign']['unresolved'], post_send_suppressed=1))
            if body['action'] == 'phase_email_simulate':
                html = ''.join(f'<img src="https://www.mmoexp.com/events/assets/{name}" alt="{name}">'
                               for name in EMAIL_IMAGES)
                return campaign_task(dict(available=True, counts=dict(issued=1),
                    previews=dict(issued=dict(subject='Coupon preview', html=html, text='Coupon preview'))))
            if body['action'] == 'phase_reminder_preview':
                assert body['kind_name'] in ('register', 'expiry')
                return campaign_task(dict(available=True, counts=dict(candidates=2, frequency_72h=1),
                                          preview=None), pending=True)
            if body['action'] == 'phase_email_config':
                assert body['expected_revision'] == state['coupon']['revision']
                state['phase_posts'].append(body)
                state['coupon'] = dict(enabled=body['enabled'], revision=body['expected_revision'] + 1,
                                       daily_limit=body['daily_limit'], reason=body['reason'], actor='admin')
                return request.fulfill(json=state['coupon'])
            if body['action'] == 'phase_reminder_config':
                state['phase_posts'].append(body)
                kind = body['kind_name']
                previous = state['reminders'][kind]
                assert body['expected_revision'] == previous['revision']
                state['reminders'][kind] = dict(enabled=body['enabled'], revision=previous['revision'] + 1)
                return request.fulfill(json=state['reminders'][kind])
            if body['action'] == 'phase_mamba_blacklist_import':
                state['blacklist_csv'] = body['csv']
                header = body['csv'].splitlines()[0].split(',')
                if '邮箱' not in [cell.strip() for cell in header]:
                    return request.fulfill(status=400, json=dict(error='mamba_blacklist_email_header'))
                return request.fulfill(json=dict(added=2, skipped=0))
            if body['action'] == 'phase_dispatched':
                assert set(body) == {'kind', 'action', 'day'} and not url.query
                day = body['day']
                state.setdefault('dispatch_days', []).append(day)
                if state.get('deny_dispatch'):
                    return request.fulfill(status=403, json={'error': 'admin_required'})
                rows = []
                if day == '2026-11-20':
                    rows.append(dict(id='today-entry', email='today@example.invalid', state='issued',
                                     dispatch_at=day + ' 00:00:00+08:00', tier='ultra', coupon_title='固定期券',
                                     coupon=dict(mode_type=1, reduce=5, time_effect=1, end_time='2026-11-30 23:59:00'),
                                     batch='batch-today'))
                if day == '2026-11-19':
                    rows.append(dict(id='prior-entry', email='=dispatch@example.invalid', state='pending_register',
                                     dispatch_at=day + ' 23:59:59+08:00', tier='high', coupon_title='=SUM(1,2)',
                                     coupon=dict(mode_type=2, reduce=88, max_reduce=50, time_effect=2, days=7),
                                     batch='batch-previous', job_id='job-previous'))
                return request.fulfill(json=dict(day=day, items=rows))
            if body['action'] == 'phase_decision_receipt':
                assert body['viewer'] == state['viewer']
                state['phase_readback'] = body['request_id']
                original = next(post for post in state['phase_posts'] if post['request_id'] == body['request_id'])
                return request.fulfill(json=dict(status='available', receipt=dict(changed=original['ids'], skipped=0)))
            if body['action'] == 'phase_manual_grant':
                state['manual_grant'] = body
                return request.fulfill(json=dict(status='available', state='issued', batch='FCSM_' + 'A'*32))
            if body['action'] in ('phase_recommendations', 'phase_outreach_export', 'phase_outreach_list'):
                assert set(body) - {'email_auto_filter'} == {'kind', 'action', 'limit'} and not url.query
                state.setdefault('recommendation_queries', []).append(body)
                rules = [dict(rule_id='new-lost', customer_type='new', used=3, limit=50,
                              coupon=dict(mode_type=2, reduce='88', max_reduce='50', days=7, time_effect=2))]
                def sample(ident, email, tier, stage, source='recommendation'):
                    spend = '2150.00' if tier == 'ultra' else '825.00'
                    age, phase = (68, '长期流失') if stage == 'long_lost' else (33, '流失')
                    return dict(id=ident, email=email, tier=tier, stage=stage, customer_type='new', rank=1,
                                score=87.5, reason=f'累计 ${float(spend):,.0f}，6 个购买日，{phase}第 {age} 天',
                                amount_usd=spend, purchase_days=6, days_since_last_paid=age,
                                last_paid_at=NOW, state='ready', source=source, owner='wulv',
                                last_contact_date=None, rule_id='new-lost', coupon=rules[0]['coupon'])
                candidates = [
                    sample('rec-1', EMAIL, 'ultra', 'lost'),
                    sample('rec-2', 'remove-candidate@example.invalid', 'ultra', 'lost'),
                    sample('rec-3', 'long-lost@example.invalid', 'high', 'long_lost'),
                ] if state.get('four_tiers') else []
                if body['action'] in ('phase_outreach_export', 'phase_outreach_list'):
                    exported = [dict(sample(None, ' =SUM(1,2)', 'high', 'lost', 'stock'),
                                     customer_id='outreach-sample', phone='+442079460958', phone_status='verified',
                                     country='GB', local_time='2026-11-20T02:00+00:00', channel='whatsapp',
                                     strategy_zh='示例策略', subject='', body='Example outreach text.', coupon_status='confirmed')]
                    if state.get('layout_fixtures'):
                        exported[0].update(strategy_zh=LAYOUT_LONG_TEXT, last_contact_date='2026-11-17')
                    if retention:
                        statuses = [('sent_unopened', 'unopened_48h'), ('sent', None),
                                    ('clicked', None), ('opened', None), ('not_sent', None),
                                    ('sent', None), ('bounced', None), ('opened', None)]
                        exported = [dict(exported[0], email=f'retention-fixture-{i}@example.invalid',
                                         customer_id=f'retention-{i}', email_auto=dict(status=status,
                                         sent_at=None if status in ('not_sent', 'unsubscribed') else NOW,
                                         priority_reason=reason)) for i, (status, reason) in enumerate(statuses)]
                        exported[1].update(phone='', phone_status='no_consent', channel='unavailable',
                                           subject='', body='', wait_for_coupon=True)
                        selected = body.get('email_auto_filter')
                        if selected == 'whatsapp_72h':
                            exported = [dict(exported[i], email_auto=dict(status='sent', sent_at=NOW, priority_reason='whatsapp_72h'),
                                             expires_at=NOW, manual_eligible=False) for i in (0, 2, 5)]
                        if selected == 'priority':
                            exported = [row for row in exported if row['email_auto']['priority_reason']]
                        if selected == 'clicked':
                            exported = [row for row in exported if row['email_auto']['status'] == 'clicked']
                    available = not state.get('outreach_receipts_missing')
                    if body.get('email_auto_filter') and not available:
                        exported = []
                    return campaign_task(dict(week=WEEK, items=exported, email_auto_available=available))
                done = {ident for post in state['phase_posts'] if post['action'] == 'phase_decide' for ident in post['ids']}
                decisions = []
                if candidates and not any(post['action'] == 'phase_review_decide' for post in state['phase_posts']):
                    decisions = [dict(sample('rec-4', 'review@example.invalid', 'ultra', 'long_lost', 'decision'),
                                      state='needs_decision', result=dict(reasons=['exceptions'], digest='a'*64),
                                      order_keys=['admin:266:FC27000001'])]
                bands = []
                for tier in ('ultra', 'high'):
                    for stage in ('lost', 'long_lost'):
                        rows = [row for row in candidates if (row['tier'], row['stage']) == (tier, stage)
                                and row['id'] not in done]
                        bands.append(dict(tier=tier, stage=stage, pool_count=42 if candidates else 0,
                                          ready_count=len(rows), decision_count=int(bool(decisions) and
                                          (tier, stage) == ('ultra', 'long_lost')), rules=rules, items=rows))
                return campaign_task(dict(bands=bands, decisions=decisions, decision_count=len(decisions),
                    whatsapp_today=dict(count=21, limit=20),
                                                 viewer=state['viewer'],
                                                 ready_count=sum(band['ready_count'] for band in bands)))
            if body['action'] in ('phase_decide', 'phase_result', 'phase_review_decide'):
                state['phase_posts'].append(body)
                if body['action'] == 'phase_decide':
                    assert body['viewer'] == state['viewer']
                    assert isinstance(body['ids'], list) and 1 <= len(body['ids']) <= 100
                    if state.pop('lost_phase_receipt', False):
                        return request.fulfill(status=503, json=dict(error='tracking_unavailable'))
                    return request.fulfill(json=dict(changed=body['ids'], skipped=0))
                return request.fulfill(json=dict(changed=True))
            if body["action"] == "vip_bulk_claim":
                state["bulk_requests"].append(body)
                assert body["week"] == WEEK and body["scope"] == "global_preferred"
                assert len(body["request_id"]) == 32 and len(body["case_ids"]) <= 100
                assert len(set(body["case_ids"])) == len(body["case_ids"])
                found = {item["case_id"]: item for item in items}
                assert all(found[case_id]["can_bulk_claim"] for case_id in body["case_ids"])
                results = []
                for case_id in body["case_ids"]:
                    target = found[case_id]
                    skipped = case_id == items[0]["case_id"]
                    target.update(status="assigned", owner="DY" if skipped else state["viewer"], can_bulk_claim=False)
                    results.append({"case_id": case_id, "status": "skipped" if skipped else "claimed",
                                    "reason_code": "assigned_to_other" if skipped else "claimed"})
                claimed = sum(row["status"] == "claimed" for row in results)
                receipt = {"status": "recorded", "action": body["action"], "request_id": body["request_id"],
                           "week": WEEK, "scope": body["scope"], "claimed": claimed,
                           "skipped": len(results) - claimed, "items": results}
                state["receipt"][body["request_id"]] = {"status": "available", "action": body["action"], "result": receipt}
                if len(state["bulk_requests"]) == 1 and state["first_bulk_unknown"]:
                    return request.fulfill(status=503, json={"error": "uncertain"})
                return request.fulfill(json=receipt)
            assert body["action"] == "vip_feedback"
            assert body["case_id"] == CASE_ID and len(body["request_id"]) == 32
            state["events"].append(body)
            item = items[0]
            event = {**body, "actor": "wulv", "at": NOW}
            item["events"].append(event)
            new_state = {"claim": "assigned", "contacted": "contacted", "close": "closed"}.get(body["event"], item["status"])
            item.update(owner="wulv", status=new_state)
            state["receipt"][body["request_id"]] = {"status": "available", "action": body["action"], "result": {"status": "recorded", "case_id": CASE_ID, "event": body["event"], "request_id": body["request_id"]}}
            if body["event"] == "claim":
                return request.fulfill(status=503, json={"error": "uncertain"})
            return request.fulfill(json=state["receipt"][body["request_id"]]["result"])
        query = parse_qs(url.query)
        view = query["view"][0]
        state["queries"].append((view, query))
        if view == "config":
            if state["deny_config"]:
                return request.fulfill(status=403, json={"error": "admin_required"})
            value = CONFIG
        elif view == 'phase_groups':
            ids = {ident for post in state['phase_posts'] if post['action'] == 'phase_decide' for ident in post['ids']}
            offset = int(query.get('offset', ['0'])[0])
            group = query.get('tier') == ['high'] and query.get('stage') == ['lost'] and query.get('customer_type') == ['old']
            group_items = [dict(customer_id=f'group-{index}', email=f'group-{index}@example.invalid',
                          tier='high', stage='lost', customer_type='old', amount_usd='501')
                     for index in range(offset, min(21, offset + 20))] if group else []
            value = dict(status='ready', items=group_items, offset=offset, page_size=20, total=21 if group else 0,
                         last_run=dict(day='2026-11-23', config_version=1),
                         groups=[dict(tier='ultra', stage='silent', customer_type='new', count=12),
                                 dict(tier='ultra', stage='recent', customer_type='old', count=6),
                                 dict(tier='high', stage='lost', customer_type='old', count=21)],
                         queue_counts=dict(ready=3-len(ids), reviewing=2, confirmed=1, issued=4))
        elif view == 'phase_email_config':
            anomaly = state.get('health_anomaly', False)
            value = dict(enabled=health and not anomaly, daily_limit=20, revision=0,
                         reason='circuit_bounce' if anomaly else None, actor='mamba-circuit' if anomaly else 'admin',
                         alerts_configured=health,
                         alerts_status='failed' if anomaly else 'configured' if health else 'unconfigured')
            value.update(state.get('coupon', {}))
            value['reminders'] = state.setdefault('reminders', {
                kind: dict(enabled=False, revision=0) for kind in ('register', 'expiry')})
            value['mid'] = dict(enabled=False, revision=0)
        elif view == 'phase_email_records':
            metrics = dict(accepted=20, delivery=16, open=8, click=2,
                           bounce=3 if state.get('health_anomaly') else 1, spam_complaint=0)
            value = dict(available=True, counts=metrics, recent=metrics,
                         suppression_counts=dict(fs_unsubscribe=2, mamba_unsubscribe=3, complaint=1, bounce=4),
                         callback_daily=[dict(day='2026-11-20', counts=dict(accepted=1, ignored=2, blocked=3, rejected=4))])
            value['reminders'] = {kind: dict(available=True, recent=dict(accepted=1, click=1), failures=[])
                                  for kind in ('register', 'expiry')}
        elif view == 'phase_mamba_sync':
            value = dict(enabled=health, revision=0, last_success_at=NOW if health else None,
                         health='anomaly' if state.get('health_anomaly') else 'ready' if health else 'pending', runs=[
                dict(week='2026-11-09', end='2026-11-15', mode='dry_run', state='ready',
                     updated_at=NOW, counts=dict(new=3, update=2, skip=1, written=0))
            ])
        elif view == 'phase_campaigns':
            value = dict(items=[state['campaign']] if 'campaign' in state else [])
        elif view in ('phase_campaign_task', 'phase_read_task'):
            task = state['campaign_tasks'][query['task_id'][0]]
            if view == 'phase_campaign_task':
                state['campaign_polls'] = state.get('campaign_polls', 0) + 1
            if task.pop('pending', False):
                value = dict(state='pending')
            elif task['error']:
                value = dict(state='failed', error=task['error'])
            else:
                value = dict(state='ready', result=task['result'])
        elif view == 'phase_contact_effect':
            assert query.get('tier') != ['mid']
            value = dict(days=int(query.get('days', ['14'])[0]), items=[], weeks=[],
                         summary=dict(mature=0, observing=1, missing=0, coupon_missing=0, unknown_amount_orders=0,
                                      baseline=dict(method='non_random', eligible=0, rate=None)))
            if retention:
                def sample(channel, mature, returned, rate, paid):
                    return dict(channel=channel, tier='high', mature=mature, measured=mature, returned=returned, return_rate=rate,
                                observing=5, missing=0, coupon_eligible=mature, coupon_used=returned // 2,
                                coupon_rate=(returned // 2) / mature, coupon_paid=returned // 2, coupon_missing=0,
                                paid_usd=paid, unknown_amount_orders=0,
                                baseline=dict(method='non_random', eligible=100, rate=.15, returned=15))
                channels = [sample('whatsapp', 40, 14, .35, '4680.00'), sample('email_auto', 50, 13, .26, '5120.00'),
                            sample('email', 20, 4, .20, '1240.00'), sample('email_history', 33, 1, 1/33, '97.10')]
                focused = next((row for row in channels if row['channel'] == query.get('channel', [''])[0]), None)
                value.update(overall=dict(people=235, returned=43, orders=62, paid_usd='7820.00', gross_usd='1510.00'),
                             summary=focused or sample('', 110, 31, 31/110, '11040.00'), channels=channels,
                             weeks=[dict(focused or channels[0], week=WEEK)], items=[focused] if focused else channels,
                             observation_date='2026-11-19', orders_through=NOW, updated_at=NOW, email_auto_whatsapp_followup=8,
                             reach={'email_auto': dict(people=63, coupon_people=50, reminder_people=18),
                                    'email_history': dict(people=33)})
                value['mature_view'] = dict(summary=value['summary'], channels=channels, items=value['items'], weeks=value['weeks'])
        elif view == 'phase_email_funnel':
            weekly = query.get('period') == ['week']
            mid_only = query.get('tier') == ['mid']
            counts = dict(accepted=26, delivered=25, opened=14, clicked=8, coupon_paid=5, pending_register=5, registered=2)
            if not weekly:
                counts = dict(accepted=52, delivered=50, opened=29, clicked=16, coupon_paid=11, pending_register=11, registered=5)
                assert 'channel' not in query
            mid_counts = dict(accepted=12, delivered=11) if weekly else dict(accepted=20, delivered=19)
            if mid_only:
                counts = dict(**mid_counts, opened=10, clicked=6, coupon_paid=0, pending_register=3, registered=1)
            value = dict(status='ready', channel='email_auto', days=int(query['days'][0]), counts=counts,
                         observing=9, coupon_paid_missing=0, coupon_paid_through=NOW, email_auto_whatsapp_followup=8,
                         accepted_people=23 if weekly else 47, mid_counts=mid_counts,
                         coupon_paid_excluded_mid=mid_counts['accepted'])
            value['by_mode'] = {mode: dict(counts=counts, coupon_paid_missing=0,
                                          coupon_paid_excluded_mid=mid_counts['accepted']) for mode in
                                ('maintenance_coupon', 'maintenance_reminder_register', 'maintenance_reminder_expiry')}
            if state.get('email_receipts_missing'):
                counts.update(accepted=counts['accepted'] - mid_counts['accepted'],
                              delivered=counts['delivered'] - mid_counts['delivered'])
                value.update(status='partial', email_receipts_missing=True, email_receipts_as_of=NOW,
                             mid_counts=None, coupon_paid_excluded_mid=0)
            if weekly:
                value['week'] = WEEK
        elif view == 'phase_customer':
            value = dict(customer=dict(customer_id='outreach-sample', email=EMAIL, amount_usd='750'), viewer=state['viewer'],
                         timeline=[], contacts=[], case=dict(status='unlinked'), matching_cases=[],
                         manual_coupons=[dict(id=1539, title='Example coupon', template_revision='a'*64,
                                             coupon=dict(mode_type=2, reduce='85', max_reduce='80', time_effect=2, days=7))])
        elif view == 'phase_rules':
            value = dict(items=[
                dict(id='rule-A', version=2, enabled=True, tier='ultra', stage='silent',
                     customer_type='new', alert=True, owner='fixture-operator', coupon_id=123,
                     template=dict(mode_type='2', reduce='88', max_reduce='50.00', time_effect='2', days='7')),
                dict(id='rule-B', version=2, enabled=True, tier='high', stage='lost', coupon_id=124),
                dict(id='rule-C', version=2, enabled=True, tier='ultra', stage='long_lost', coupon_id=125),
                dict(id='rule-D', version=1, enabled=True, tier='high', stage='silent', alert=True, owner='wulv'),
            ], dispatch_enabled=False)
        elif view == 'phase_config':
            value = dict(version=1, stages=[14, 30, 60], tiers=dict(high=500, ultra=1000))
        elif view == 'phase_review':
            row = dict(id='review-entry', email=EMAIL, rule_id='rule-A', state='reviewing',
                       identity_status='pending_identity', identity_reason='uid_case_conflict',
                       identity_checked_at='2026-11-24T02:35:00+00:00')
            if state.get('phase_needs_decision'):
                row.update(id='needs-decision-entry', state='needs_decision',
                           result=dict(digest='a'*64, reason='exceptions', reasons=['exceptions']),
                           review=dict(decision='needs_decision', reasons=['exceptions']))
                state['phase_review_resolved'] = any(post['action'] == 'phase_review_decide'
                                                     for post in state['phase_posts'])
            value = dict(items=[] if state.get('phase_review_resolved') else [row])
        elif view == 'phase_delivery':
            row = dict(id='fixture-entry', email=EMAIL, rule_id='rule-A', state='confirmed',
                       identity_status='pending_identity', identity_reason='email_conflict')
            if state.get('layout_fixtures'):
                row.update(display=dict(reasons=[LAYOUT_LONG_TEXT], review_day='2026-11-24'),
                           review=dict(manual_coupon_notice=LAYOUT_LONG_TEXT))
            value = dict(items=[row])
        elif view == 'phase_ready':
            if state.get('phase_ready_unavailable'):
                return request.fulfill(status=503, json={'error': 'ready_unavailable'})
            rows = [dict(id=ident, email=email, state='ready', rule_id=rule, rule_version=version, tier=tier, stage=stage,
                         amount_usd=total, unknown_amount_orders=0, ready_at='2026-11-24T02:00:00+00:00',
                         review=dict(decision='pass', manual_coupon_notice='人工券：仅核对已使用记录；另有 1 条用券记录无法归属客户'),
                         coupon=dict(mode_type=2, reduce=reduce, max_reduce=cap, time_effect=2, days=days))
                    for ident, email, rule, version, tier, stage, total, reduce, cap, days in [
                        ('fixture-entry', EMAIL, 'rule-A', 1, 'ultra', 'silent', '1200.00', '89', '50', 7),
                        ('other-entry', 'second@example.invalid', 'rule-B', 2, 'high', 'lost', '800.00', '92', '30.25', 14),
                        ('next-page-entry', 'next-page@example.invalid', 'rule-C', 1, 'ultra', 'silent', None, '90', '50', 7)]]
            removed = {ident for post in state['phase_posts'] if post['action'] == 'phase_decide' for ident in post['ids']}
            rest = [row for row in rows if row['id'] not in removed]
            offset = int(query.get('offset', ['0'])[0])
            value = dict(items=rest[offset:offset+2], next_offset=offset+2 if len(rest) > offset+2 else None,
                         viewer=state['viewer'])
        elif view == 'phase_manual':
            row = dict(id='fixture-entry', email=EMAIL, rule_id='rule-A', state='unknown', batch='FCSM_'+'A'*32,
                       job_id='original-job', result=dict(identity_conflicts=['grant_batch_no']))
            value = dict(items=[] if any(post['action']=='phase_result' for post in state['phase_posts']) else [row])
        elif view == "vip_week":
            if state["deny_week"]:
                return request.fulfill(status=403, json={"error": "admin_required"})
            week = query["week"][0]
            scope = query["scope"][0]
            assert scope in {"uk_us", "global_preferred"}
            data = items
            summary = SUMMARY
            if scope == "global_preferred":
                data = [dict(item, cycle={"status": "due", "review_day": "2026-11-19"},
                             checks_before_contact=["known_problem_orders"],
                             guidance=dict(item["guidance"], band="P1",
                                           headline="先核实售后，再安排复核",
                                           evidence=["末次付款距今23天", "上一单有售后标记"],
                                           detail="长背景只在展开后显示",
                                           question="上次交付目前解决了吗？")) if item["case_id"] == CASE_ID
                        else dict(item, can_update=False,
                                  cycle={"status": "unknown" if index == 1 else "due" if index in (3, 4) else "normal",
                                         "review_day": None},
                                  guidance=dict(item["guidance"], band="P2" if index in (3, 4) else "watch"))
                        for index, item in enumerate(items)]
                summary = dict(SUMMARY, due_people=3, normal_cycle_people=23, unknown_cycle_people=1, p1_people=1, p2_people=2)
            if bulk:
                data = [dict(item, cycle={"status": "due" if i < 103 else "normal",
                                          "review_day": "2026-11-19"},
                             guidance=dict(item["guidance"], band="P1" if i < 103 else "watch"))
                        for i, item in enumerate(items)]
                summary = dict(SUMMARY, people=len(data))
            value = {"status": "ready", "week": WEEK, "scope": scope, "viewer": state["viewer"],
                     "items": data, "summary": summary, "as_of": NOW} if week == WEEK else {
                "status": "pending", "week": week, "scope": scope, "viewer": state["viewer"], "items": [], "summary": None,
            }
        elif view == "request":
            value = state["receipt"].get(query["request_id"][0], {"status": "unknown"})
            if state["bad_bulk_read"] and value.get("action") == "vip_bulk_claim":
                value = dict(value, result=dict(value["result"], request_id="d" * 32))
        else:
            value = {"status": "available", "items": []}
        return request.fulfill(json=value)

    page.on("pageerror", lambda error: state["errors"].append(str(error)))
    page.route("**/*", route)
    page.clock.install(time=datetime(2026, 11, 20, 2, tzinfo=timezone.utc))
    page.goto(WEB)
    if admin and not late_phase:
        # Stage maintenance is the default tab; the weekly-list checks open their tab explicitly.
        expect(page.get_by_role('tab', name='总览')).to_have_attribute('aria-selected', 'true')
        expect(page.locator('#phase-panel')).to_be_visible()
        if weekly:
            page.get_by_role('tab', name='客户查询').click()
            page.get_by_text('历史周名单（只读）', exact=True).click()
    return state


def check_desktop(browser):
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    state = install(page)
    card = page.locator(f'[data-case-id="{CASE_ID}"]')
    expect(card.get_by_text(EMAIL)).to_be_visible()
    expect(card.get_by_text("UID 204800")).to_be_visible()
    expect(card.get_by_text("售后优先")).to_be_visible()
    expect(card.get_by_text("优先核对售后进展")).to_be_visible()
    expect(card.get_by_text("过去30天订单比较", exact=False)).to_be_hidden()
    expect(page.get_by_text("UID 未取得")).to_be_visible()
    expect(page.get_by_role("button", name="英美单笔 ≥ $300")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#vip-performance meter")).to_have_count(3)
    expect(page.get_by_text("已回购与已结案（1）")).to_be_visible()
    expect(page.get_by_text("returning-player@example.invalid")).to_be_hidden()
    expect(page.get_by_role("heading", name="筛选条件")).to_be_hidden()
    expect(page.locator("#vip-list-count")).to_have_text("优先待跟进 25 人 · 本周名单 27 人")
    visible_rows = page.locator("#vip-list > ol > li")
    expect(visible_rows).to_have_count(8)
    if CAPTURE:
        page.screenshot(path=CAPTURE / "vip-maintenance-desktop.png")
    page.get_by_role("button", name="显示更多", exact=False).click()
    expect(visible_rows).to_have_count(16)
    expect(visible_rows.nth(8)).to_be_focused()
    filters = page.get_by_label("跟进状态")
    filters.select_option("needs_feedback")
    expect(visible_rows).to_have_count(1)
    expect(visible_rows.first).to_contain_text("fixture-player-0@example.invalid")
    filters.select_option("mine")
    expect(visible_rows).to_have_count(2)
    filters.select_option("queued")
    expect(visible_rows).to_have_count(8)
    search = page.get_by_label("搜索客户")
    search.fill("300023")
    expect(visible_rows).to_have_count(1)
    expect(visible_rows.first).to_contain_text("fixture-player-23@example.invalid")
    search.fill("returning-player")
    expect(page.get_by_text("没有符合当前搜索和筛选的客户。")).to_be_visible()
    filters.select_option("all")
    expect(page.get_by_text("returning-player@example.invalid")).to_be_visible()
    search.clear()
    page.get_by_role("button", name="上一周").click()
    expect(page.get_by_text("本周名单尚在准备。")).to_be_visible()
    expect(page.locator("#vip-performance")).to_be_hidden()
    page.get_by_role("button", name="下一周").click()
    expect(card.get_by_role("button", name="领取跟进")).to_have_count(0)
    receipt = 'a' * 32
    state['receipt'][receipt] = dict(status='available', action='vip_feedback',
        result=dict(case_id=CASE_ID, event='contacted'))
    page.get_by_label('原请求 ID').fill(receipt)
    page.get_by_role('button', name='查询原回执').click()
    expect(page.locator('#vip-receipt-status')).to_contain_text('联系已登记')
    page.get_by_role("button", name="全国家优选").click()
    expect(page.get_by_role("button", name="全国家优选")).to_have_attribute("aria-pressed", "true")
    expect(card.get_by_text("P1", exact=True)).to_be_visible()
    expect(card.get_by_text("末次付款距今23天", exact=False)).to_be_visible()
    expect(card.get_by_text("联系前需核对 1 项")).to_be_visible()
    expect(card.get_by_text("建议复核 2026-11-19")).to_be_visible()
    expect(card.get_by_text("长背景只在展开后显示")).to_be_hidden()
    card.get_by_text("背景与建议问法", exact=True).click()
    expect(card.get_by_text("长背景只在展开后显示")).to_be_visible()
    expect(card.get_by_text("核对已有问题订单")).to_be_visible()
    expect(card.get_by_text("上次交付目前解决了吗？")).to_be_visible()
    expect(page.locator("#vip-cycle-overview")).to_contain_text("到期复核 3 人 · 正常周期 23 人 · 周期待核 1 人 · P1 1 人 · P2 2 人")
    cycle = page.get_by_label("复核周期")
    cycle.select_option("due")
    expect(visible_rows).to_have_count(3)
    expect(visible_rows.nth(1).get_by_text("P2", exact=True)).to_be_visible()
    cycle.select_option("unknown")
    expect(visible_rows).to_have_count(1)
    expect(visible_rows.first).to_contain_text("周期待核")
    expect(visible_rows.first).to_contain_text("下次复核 2026-11-21")
    cycle.select_option("all")
    if CAPTURE:
        page.screenshot(path=CAPTURE / "vip-maintenance-global-desktop.png")
    assert not state["events"]
    expect(card.get_by_role("button", name="记录联系")).to_have_count(0)
    page.locator("#legacy-tools summary").click()
    expect(page.locator("#pool-reports")).to_contain_text("尚无全局追踪报告")
    page.get_by_role('tab', name='规则与设置').click()
    page.get_by_role('button', name='候选筛选条件').click()
    expect(page.get_by_role("heading", name="筛选条件")).to_be_visible()
    page.get_by_role('tab', name='客户查询').click()
    state["deny_week"] = True
    page.locator("#vip-week-form").get_by_role("button", name="查看").click()
    expect(page.locator("#app")).to_be_hidden()
    assert page.get_by_text(EMAIL, exact=True).count() == 0
    assert not state["errors"], state["errors"]


def check_narrow_and_denied(browser):
    page = browser.new_page(viewport={"width": 390, "height": 844}, color_scheme="dark", is_mobile=True, has_touch=True)
    state = install(page)
    expect(page.locator("#vip-list").get_by_text(EMAIL)).to_be_visible()
    page.locator("#theme").select_option("dark")
    expect(page.locator("html")).to_have_attribute("data-fs-theme", "dark")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    expect(page.locator("#vip-list > ol > li")).to_have_count(8)
    page.get_by_role("button", name="全国家优选").click()
    expect(page.get_by_label("复核周期")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    expect(page.locator("#vip-list-count")).to_be_visible()
    link = page.get_by_role("link", name="查看周维护效果")
    expect(link).to_be_visible()
    if CAPTURE:
        page.screenshot(path=CAPTURE / "vip-maintenance-global-mobile.png")
    link.click()
    expect(page.locator("#vip-performance")).to_be_in_viewport()
    if CAPTURE:
        page.screenshot(path=CAPTURE / "vip-maintenance-global-mobile-effect.png")
    assert not state["errors"], state["errors"]
    page = browser.new_page()
    denied = install(page, admin=False)
    expect(page.get_by_text("当前账号没有智体客单追踪权限。", exact=False)).to_be_visible()
    assert page.get_by_text(EMAIL, exact=True).count() == 0
    assert not denied["queries"] and not denied["events"] and not denied["errors"]


def check_history_download(browser):
    page = browser.new_page(accept_downloads=True)
    state = install(page)
    page.get_by_role('button', name='全国家优选').click()
    expect(page.locator('#vip-tools')).to_be_visible()
    page.get_by_label('全选当前筛选').check()
    with page.expect_download() as received:
        page.get_by_role('button', name='导出所选 CSV').click()
    assert WEEK in received.value.suggested_filename
    assert Path(received.value.path()).read_bytes().startswith(b'\xef\xbb\xbf')
    expect(page.get_by_role('button', name='领取给我')).to_have_count(0)
    assert not state['bulk_requests'] and not state['errors']
    page.close()


def check_customer_zone_tabs(browser):
    page = browser.new_page(viewport=dict(width=390, height=844))
    state = install(page, weekly=False)
    tabs = page.get_by_role('tablist', name='客户维护功能').get_by_role('tab')
    expect(tabs).to_have_count(8)
    expect(page.locator('#zone-contact')).to_have_text('2')
    tabs.first.focus()
    page.keyboard.press('ArrowRight')
    expect(tabs.nth(1)).to_be_focused()
    expect(tabs.first).to_have_attribute('aria-selected', 'true')
    page.keyboard.press('Enter')
    expect(tabs.nth(1)).to_have_attribute('aria-selected', 'true')
    page.get_by_role('button', name='今日待联系', exact=False).click()
    expect(tabs.nth(2)).to_have_attribute('aria-selected', 'true')
    expect(page.get_by_role('checkbox', name='英美单笔 ≥ $300', exact=True)).not_to_be_checked()
    expect(page.get_by_role('checkbox', name='全国家优选', exact=True)).not_to_be_checked()
    page.get_by_role('button', name='待人工核对', exact=False).first.click()
    expect(tabs.nth(1)).to_have_attribute('aria-selected', 'true')
    expect(page.get_by_role('button', name='待人工核对', exact=True)).to_have_attribute('aria-pressed', 'true')
    tabs.nth(3).click()
    expect(page.get_by_role('heading', name='券到账通知').locator('..').get_by_text('未启用', exact=True)).to_be_visible()
    page.get_by_role('button', name='生成模拟结果').click()
    page.locator('.zone-email-preview > summary').click()
    expect(page.locator('iframe[title="已到账邮件预览"]')).to_have_attribute('sandbox', '')
    frame = page.frame_locator('iframe[title="已到账邮件预览"]')
    for name in EMAIL_IMAGES:
        image = frame.get_by_alt_text(name)
        expect(image).to_have_attribute('src', '/events/assets/' + name)
    tabs.nth(4).click()
    expect(page.get_by_role('heading', name='活动群发')).to_be_visible()
    tabs.nth(5).click()
    expect(page.locator('#phase-content')).to_contain_text('观察中')
    expect(page.locator('#phase-content')).to_contain_text('非随机')
    page.get_by_label('联系后窗口').select_option('30')
    page.get_by_role('button', name='查询', exact=True).click()
    expect(page.locator('#phase-content')).to_contain_text('30 天')
    for theme in ('light', 'dark'):
        page.locator('#theme').select_option(theme)
        for tab in tabs.all():
            tab.click()
            assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
    page.get_by_role('button', name='Mamba 每周同步').click()
    expect(page.get_by_text('仅模拟，写入未启用')).to_be_visible()
    expect(page.get_by_role('checkbox', name='启用每周同步')).not_to_be_checked()
    expect(page.get_by_role('cell', name='dry-run')).to_be_visible()
    assert not state['errors'], state['errors']
    page.close()


def check_multihue(browser):
    tabs = {'overview': '总览', 'grants': '发券中心', 'outreach': '人工触达', 'email': '自动邮件',
            'campaigns': '活动群发', 'effects': '效果追踪', 'customers': '客户查询', 'settings': '规则与设置'}
    for width in (1366, 390):
        page = browser.new_page(viewport=dict(width=width, height=900 if width == 1366 else 844))
        state = install(page, weekly=False, health=True, retention=True)
        for theme in ('light', 'dark'):
            page.locator('#theme').select_option(theme)
            for key, title in tabs.items():
                page.get_by_role('tab', name=title, exact=True).click()
                panel = page.locator('#zone-' + key)
                expect(panel).to_be_visible()
                if key == 'overview':
                    bars = panel.locator('.zone-mail-funnel-compact .zone-mail-bar-horizontal')
                    expect(bars).to_have_count(5)
                    expected = (['rgb(59, 91, 219)', 'rgb(4, 120, 87)', 'rgb(3, 105, 161)',
                                 'rgb(180, 83, 9)', 'rgb(109, 40, 217)'] if theme == 'light' else
                                ['rgb(129, 140, 248)', 'rgb(52, 211, 153)', 'rgb(56, 189, 248)',
                                 'rgb(251, 191, 36)', 'rgb(167, 139, 250)'])
                    assert bars.evaluate_all('(bars) => bars.map(b => getComputedStyle(b).fill)') == expected
                    expect(page.locator('button:has(#zone-contact)')).to_have_attribute('data-tone', 'danger')
                    expect(page.locator('button:has(#zone-ready)')).to_have_attribute('data-tone', 'amber')
                expect(page.locator('#phase-status')).not_to_have_text('正在读取…')
                assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth'), (width, theme, key)
                if CAPTURE:
                    page.evaluate('window.scrollTo(0, 0)')
                    page.screenshot(path=CAPTURE / f'zone-{key}-{theme}-{width}.png', full_page=True, animations='disabled')
        state['zone_summary'] = dict(ready=0, manual=0, pending=0, whatsapp_today=dict(count=0, limit=20))
        page.get_by_role('tab', name='发券中心').click()
        expect(page.locator('#zone-ready')).to_have_text('0')
        for number in ('ready', 'manual', 'contact'):
            expect(page.locator(f'button:has(#zone-{number})')).to_have_attribute('data-tone', 'neutral')
        assert not state['errors'], state['errors']
        page.close()


def check_phase_default_view(browser):
    page = browser.new_page(viewport={'width': 1440, 'height': 900})
    state = install(page, late_phase=True)
    # The default stage view must open even when its script response is slow.
    expect(page.locator('#phase-panel')).to_be_visible()
    expect(page.locator('#phase-overview')).to_contain_text('客户分层与对应动作')
    expect(page.locator('#vip-week-panel')).to_be_hidden()
    # A denied refresh clears the stage view; the next successful refresh reloads it.
    state['deny_config'] = True
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator('#app')).to_be_hidden()
    expect(page.locator('#phase-overview')).to_be_empty()
    state['deny_config'] = False
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator('#phase-overview')).to_contain_text('客户分层与对应动作')
    assert not state['errors'], state['errors']
    page.close()


def check_customer_table_layout(browser):
    page = browser.new_page(viewport=dict(width=1366, height=768))
    state = install(page, weekly=False)
    state['layout_fixtures'] = True
    page.get_by_role('tab', name='人工触达').click()
    page.get_by_role('button', name='查看人工触达名单').click()
    outreach = page.get_by_role('region', name='人工触达名单', exact=True).last
    row = outreach.get_by_role('row').nth(1)
    actions = [row.get_by_role('link', name='打开 WhatsApp'),
               row.get_by_role('button', name='记录已联系'), row.get_by_role('button', name='发券', exact=True)]
    positions = [action.bounding_box() for action in actions]
    assert len({round(box['y']) for box in positions}) == 1, 'Outreach actions should stay on one line'
    assert len({action.locator('xpath=ancestor::td').evaluate('(cell) => cell.cellIndex')
                for action in actions}) == 1
    expect(row.get_by_role('rowheader')).not_to_contain_text('记录已联系')
    expect(row.get_by_role('button', name='复制号码')).to_have_text('')
    row.get_by_role('button', name='查看文案').click()
    expect(row.get_by_text('Example outreach text.', exact=True)).to_be_visible()
    row.get_by_role('button', name='收起文案').click()
    expect(row.get_by_text('Example outreach text.', exact=True)).to_be_hidden()
    strategy = row.get_by_text('展开全文', exact=True)
    strategy.click()
    expect(row.get_by_text('收起全文', exact=True)).to_be_visible()
    strategy = row.get_by_text('收起全文', exact=True)
    strategy.click()
    for width in (1920, 1366, 390):
        page.set_viewport_size(dict(width=width, height=768))
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
        assert outreach.get_by_role('cell', name='已到账').evaluate(
            """cell => getComputedStyle(cell).whiteSpace === 'nowrap'""")
        if width == 1920:
            assert page.locator('main').bounding_box()['width'] >= 1440
        if width == 390:
            assert outreach.evaluate('grid => grid.scrollWidth <= grid.clientWidth')
    page.get_by_role('tab', name='发券中心').click()
    page.get_by_role('button', name='发券记录', exact=True).click()
    expect(page.get_by_role('columnheader', name='原批次')).to_have_count(0)
    expect(page.get_by_role('columnheader', name='最早重审日')).to_be_visible()
    expect(page.get_by_role('cell', name='2026-11-24')).to_be_visible()
    decision = page.get_by_role('row').nth(1).get_by_role('cell').nth(2)
    evidence = page.get_by_role('row').nth(1).get_by_role('cell').nth(4)
    for cell in (decision, evidence):
        preview = cell.get_by_text('展开全文', exact=True)
        collapsed = cell.bounding_box()['height']
        preview.click()
        assert cell.bounding_box()['height'] > collapsed
        cell.get_by_text('收起全文', exact=True).click()
    page.get_by_role('button', name='待人工核对', exact=True).click()
    listing = page.locator('#phase-content')
    expect(listing.get_by_text('原任务 original-job')).to_be_hidden()
    listing.get_by_text('原任务与批次', exact=True).click()
    expect(listing.get_by_text('原任务 original-job')).to_be_visible()
    expect(listing.get_by_role('button', name='查验原任务')).to_be_visible()
    assert not state['phase_posts'] and not state['errors']
    page.close()


def check_phase(browser):
    page = browser.new_page(viewport={'width': 1440, 'height': 900})
    state = install(page, weekly=False)
    page.clock.set_fixed_time(datetime.fromisoformat('2026-11-25T01:30:00+00:00'))
    expect(page.locator('#phase-overview')).to_contain_text('观察日 2026-11-23')
    expect(page.locator('#phase-overview')).to_contain_text('客户分层与对应动作')
    matrix = page.get_by_role('region', name='客户分层与对应动作')
    offer = matrix.locator('.phase-offer[title="券 #123"]')
    expect(offer).to_contain_text('12% OFF')
    expect(offer).to_contain_text('最多减 $50，7 天有效')
    expect(matrix.locator('.phase-offer[title="券 #124"]')).to_contain_text('最多减 $30.25，14 天有效')
    expect(matrix.locator('.phase-offer[title="券 #125"]')).to_contain_text('条款读取失败')
    expect(matrix.locator('.phase-chip', has_text='分配 wulv').first).to_be_visible()
    expect(matrix.locator('.phase-chip-alert').first).to_have_text('预警')
    assert not matrix.evaluate("el => /\u00b7/.test([...el.querySelectorAll('.phase-cell')].map(c => c.innerText).join(' '))")

    state['phase_ready_unavailable'] = True
    page.locator('#phase-refresh').click()
    expect(matrix.locator('.phase-offer-missing')).to_have_count(2)
    expect(matrix.locator('.phase-offer[title="券 #123"]')).to_contain_text('12% OFF')
    assert not state['phase_posts']
    state['phase_ready_unavailable'] = False
    page.get_by_role('tab', name='客户查询').click()
    expect(page.locator('#vip-week-panel')).to_be_hidden()
    expect(page.locator('#phase-content')).to_contain_text('待跟进名单')
    page.get_by_role('button', name='高、流失、老客，查看 21 人名单').click()
    expect(page.locator('#phase-content')).to_contain_text('共 21 人，第 1 / 2 页')
    pager = page.get_by_role('navigation', name='客户名单分页')
    pager.get_by_role('button', name='第 2 页', exact=True).filter(has_text='2').click()
    expect(page.locator('#phase-content')).to_contain_text('第 2 / 2 页')
    expect(page.get_by_role('button', name='group-20@example.invalid')).to_be_visible()
    expect(pager.locator('[aria-current="page"]')).to_be_focused()
    assert [query['offset'][0] for view, query in state['queries'] if view == 'phase_groups'
            and query.get('tier') == ['high']] == ['0', '20']
    page.get_by_role('button', name='返回待跟进名单').click()
    expect(page.locator('#phase-content')).to_contain_text('待跟进名单')
    page.get_by_role('tab', name='发券中心').click()
    page.get_by_role('button', name='程序复核与处理记录').click()
    review = page.locator('#phase-content')
    expect(review).to_contain_text('案件归属待核：UID 关联到另一未结案件')
    checked = review.locator('time')
    expect(checked).to_have_attribute('datetime', '2026-11-24T02:35:00+00:00')
    expect(checked).to_contain_text('10:35:00')
    state['phase_review_resolved'] = True
    page.get_by_role('tab', name='客户查询').click()
    page.get_by_role('tab', name='发券中心').click()
    page.get_by_role('button', name='程序复核与处理记录').click()
    expect(review).to_contain_text('暂无条目')
    page.get_by_role('button', name='待发区', exact=True).click()
    ready = page.locator('#phase-content')
    expect(ready).to_contain_text('另有 1 条用券记录无法归属客户')
    expect(ready).to_contain_text('11% OFF')
    expect(ready).to_contain_text('最多减 $50.00')
    expect(ready).to_contain_text('7 天')
    expect(ready).to_contain_text('剩 48 小时 30 分')
    expect(ready).to_contain_text('$1,200.00')
    expect(ready).to_contain_text('next-page@example.invalid')
    for theme, width, tag in [('light', 1440, 'light'), ('dark', 1440, 'dark'), ('light', 390, '390')]:
        page.set_viewport_size(dict(width=width, height=900))
        page.locator('#theme').select_option(theme)
        expect(page.locator('html')).to_have_attribute('data-fs-theme', theme)
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
        if width == 390:
            table = ready.get_by_role('region', name='待发区客户名单')
            table.focus()
            page.keyboard.press('ArrowRight')
            assert table.evaluate("node => new Promise(resolve => setTimeout(() => resolve(node.scrollLeft > 0), 200))")
            table.evaluate('(node) => { node.scrollLeft = 0; node.blur(); }')
            page.evaluate('scrollTo(0, 0)')
        if CAPTURE:
            page.screenshot(path=str(CAPTURE / f'care-{tag}.png'), full_page=True, animations='disabled')
    page.get_by_label('待发价值档').select_option('ultra')
    expect(ready).not_to_contain_text('second@example.invalid')
    page.get_by_role('checkbox', name='全选当前筛选').check()
    expect(ready.get_by_role('checkbox', name='选择 ' + EMAIL)).to_be_checked()
    expect(ready.get_by_role('checkbox', name='选择 next-page@example.invalid')).to_be_checked()
    page.get_by_role('button', name='确认所选').click()
    expect(ready).to_contain_text('当前筛选暂无条目')
    assert state['phase_posts'][0]['action'] == 'phase_decide'
    assert state['phase_posts'][0]['ids'] == ['fixture-entry', 'next-page-entry']
    page.get_by_label('待发价值档').select_option('high')
    page.get_by_role('checkbox', name='选择 second@example.invalid').check()
    page.get_by_role('button', name='剔除所选').click()
    dialog = page.get_by_role('dialog', name='剔除所选待发条目？')
    expect(dialog).to_be_visible()
    expect(dialog.get_by_role('button', name='取消')).to_be_focused()
    dialog.get_by_role('button', name='取消').click()
    assert len(state['phase_posts']) == 1
    page.get_by_role('button', name='剔除所选').click()
    dialog.get_by_role('button', name='确认剔除').click()
    expect(ready).to_contain_text('暂无条目')
    assert state['phase_posts'][1]['ids'] == ['other-entry']
    assert state['phase_posts'][1]['decision'] == 'removed'
    page.get_by_role('tab', name='发券中心').click()
    page.get_by_role('button', name='发券记录', exact=True).click()
    expect(page.get_by_role('cell', name='已确认 身份待核')).to_be_visible()
    expect(page.locator('#phase-content')).to_contain_text('身份待核：邮箱与其他客户冲突')
    page.get_by_role('tab', name='客户查询').click()
    page.get_by_text('历史周名单（只读）', exact=True).click()
    expect(page.locator('#vip-week-panel')).to_be_visible()
    page.goto('https://fs.invalid/dashboard/customers/reconcile/')
    expect(page.get_by_role('heading', name='待人工核对')).to_be_visible()
    expect(page.locator('#phase-content')).to_contain_text('FCSM_' + 'A'*32)
    expect(page.locator('#phase-content')).to_contain_text('回执身份冲突（grant_batch_no）')
    page.get_by_label('核对依据').fill('Admin 原批次已确认')
    page.get_by_role('button', name='登记结果').click()
    expect(page.locator('#phase-content')).to_contain_text('暂无条目')
    assert state['phase_posts'][-1]['action'] == 'phase_result'
    assert state['phase_posts'][-1]['batch'] == 'FCSM_' + 'A'*32
    assert not state['errors']


def check_review_decisions(browser):
    for label, decision in [('放行', 'ready'), ('剔除', 'removed')]:
        page = browser.new_page(viewport=dict(width=390, height=900))
        state = install(page)
        state['phase_needs_decision'] = True
        page.goto(WEB)
        page.get_by_role('tab', name='发券中心').click()
        page.get_by_role('button', name='程序复核与处理记录').click()
        panel = page.locator('#phase-content')
        expect(panel).to_contain_text('需你判断')
        expect(panel).to_contain_text('售后、退款或问题单')
        submit = panel.get_by_role('button', name=label, exact=True)
        submit.click()
        assert not state['phase_posts']
        panel.get_by_label('处理理由').fill('已核对订单')
        submit.click()
        expect(panel).to_contain_text('暂无条目')
        posted, = state['phase_posts']
        assert posted['decision'] == decision
        assert posted['review_digest'] == 'a'*64
        assert posted['reason'] == '已核对订单' and len(posted['request_id']) == 32
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
        assert not state['errors']
        page.close()


def check_four_tiers(browser):
    page = browser.new_page(viewport=dict(width=1440, height=900), accept_downloads=True)
    state = install(page, weekly=False)
    state['four_tiers'] = True
    page.get_by_role('tab', name='发券中心').click()
    rec = page.locator('#phase-recommendations')
    expect(rec.get_by_role('link', name='今天待你确认 3 人 需你判断 1 人')).to_be_visible()
    expect(rec.locator('article.phase-rec-card')).to_have_count(4)
    expect(rec.get_by_role('link', name='Order 复核订单与日志 ↗')).to_have_attribute(
        'href', 'https://order.p2pah.cn/order/admin_order/index.html?status=all&sn=FC27000001')
    for theme, width, tag in [('light', 1440, 'light'), ('dark', 1440, 'dark'), ('light', 390, '390')]:
        page.set_viewport_size(dict(width=width, height=900))
        page.locator('#theme').select_option(theme)
        expect(page.locator('html')).to_have_attribute('data-fs-theme', theme)
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
        if CAPTURE:
            page.evaluate('scrollTo(0, 0)')
            page.screenshot(path=str(CAPTURE / f'four-tiers-{tag}.png'), full_page=True, animations='disabled')
    rec.get_by_label('每档显示').select_option('10')
    expect(rec.get_by_role('button', name='确认本档 2 人')).to_be_visible()
    assert state['recommendation_queries'][-1]['limit'] == 10
    rec.get_by_role('button', name='确认本档 2 人').click()
    page.get_by_role('dialog', name='确认发券名单').get_by_role('button', name='取消').click()
    assert not state['phase_posts']
    rec.get_by_role('button', name='剔除 remove-candidate@example.invalid').click()
    page.get_by_role('button', name='确认剔除').click()
    expect(rec.get_by_role('button', name='一键确认四档 2 人')).to_be_visible()
    rec.get_by_role('button', name='一键确认四档 2 人').click()
    dialog = page.get_by_role('dialog', name='确认发券名单')
    expect(dialog).to_contain_text('超高价值 × 流失，1 人')
    expect(dialog).to_contain_text('高价值 × 长期流失，1 人')
    expect(dialog).to_contain_text('12% OFF，最多减 $50.00，7 天有效')
    expect(dialog.get_by_role('button', name='取消')).to_be_focused()
    state['lost_phase_receipt'] = True
    dialog.get_by_role('button', name='确认名单').click()
    recover = page.get_by_role('button', name='核对并补交上次请求')
    expect(recover).to_be_visible()
    state['viewer'] = 'other-admin'
    page.reload()
    page.get_by_role('tab', name='发券中心').click()
    expect(rec.get_by_role('button', name='一键确认四档 0 人')).to_be_disabled()
    expect(recover).to_be_hidden()
    assert not state.get('phase_readback')
    state['viewer'] = 'wulv'
    page.get_by_role('tab', name='发券中心').click()
    expect(recover).to_be_visible()
    recover.click()
    expect(recover).to_be_hidden()
    expect(rec.get_by_role('button', name='一键确认四档 0 人')).to_be_disabled()
    assert [request['ids'] for request in state['phase_posts']] == [['rec-2'], ['rec-1', 'rec-3']]
    assert all(len(request['request_id']) == 32 for request in state['phase_posts'])
    assert state['phase_readback'] == state['phase_posts'][-1]['request_id']
    rec.get_by_label('处理理由').fill('已核对原单')
    rec.get_by_role('button', name='放行').click()
    expect(rec.get_by_text('暂无需要人工判断的条目。')).to_be_visible()
    assert state['phase_posts'][-1]['review_digest'] == 'a'*64
    page.get_by_role('tab', name='人工触达').click()
    page.get_by_label('每档取回').select_option('20')
    page.get_by_role('button', name='查看人工触达名单').click()
    outreach = page.get_by_role('region', name='人工触达名单', exact=True).first
    expect(outreach.get_by_role('button', name='复制号码')).to_be_visible()
    expect(outreach.get_by_role('button', name='复制文案')).to_be_visible()
    expect(outreach.get_by_role('cell', name='已到账')).to_be_visible()
    expect(page.locator('#phase-whatsapp-today')).to_contain_text('21 / 20，已超过每日联系上限')
    page.evaluate("""() => {
      Object.defineProperty(navigator, 'clipboard', {value: {writeText: async text => { window.copiedText = text; }}});
    }""")
    outreach.get_by_role('button', name='复制号码').click()
    expect(page.locator('#phase-outreach-status')).to_have_text('已复制号码。')
    assert page.evaluate('window.copiedText') == '+442079460958'
    outreach.get_by_role('button', name='复制文案').click()
    expect(page.locator('#phase-outreach-status')).to_have_text('已复制文案。')
    assert page.evaluate('window.copiedText') == 'Example outreach text.'
    expect(outreach.get_by_role('link', name='打开 WhatsApp')).to_have_attribute(
        'href', 'https://wa.me/442079460958?text=Example%20outreach%20text.')
    outreach.get_by_role('button', name='发券', exact=True).click()
    detail = page.locator('#phase-outreach-detail')
    detail.get_by_role('button', name='发券', exact=True).click()
    dialog = page.get_by_role('dialog', name='确认手动发券')
    expect(dialog).to_contain_text('Example coupon')
    dialog.get_by_role('button', name='取消').click()
    assert 'manual_grant' not in state
    detail.get_by_role('button', name='发券', exact=True).click()
    dialog.get_by_role('button', name='确认发券').click()
    expect(detail.get_by_text('已发放 · FCSM_' + 'A'*32)).to_be_visible()
    assert state['manual_grant']['coupon_id'] == 1539
    with page.expect_download() as downloaded:
        page.get_by_role('button', name='导出 CSV', exact=True).click()
    csv_bytes = Path(downloaded.value.path()).read_bytes()
    assert csv_bytes.startswith(b'\xef\xbb\xbf')
    exported, = list(csv.DictReader(io.StringIO(csv_bytes.decode('utf-8-sig'))))
    assert len(exported) == 25 and exported['邮箱'] == "' =SUM(1,2)" and exported['来源'] == '存量重点'
    assert exported['手机号（E.164 或待核）'] == "'+442079460958"
    assert exported['号码状态'] == '已核' and exported['国家'] == 'GB'
    assert exported['客户当地时间'] == '2026-11-20 02:00+00:00'
    assert exported['推荐渠道'] == 'WhatsApp' and exported['召回策略'] == '示例策略'
    assert exported['文案'] == 'Example outreach text.' and exported['券状态'] == '已到账'
    assert state['recommendation_queries'][-1]['limit'] == 20
    assert not state['errors'], state['errors']
    page.close()


def check_daily_dispatch(browser):
    page = browser.new_page(viewport=dict(width=1440, height=900), timezone_id='America/Los_Angeles',
                            accept_downloads=True)
    state = install(page, weekly=False)
    page.get_by_role('tab', name='发券中心').click()
    page.get_by_role('button', name='发券记录', exact=True).click()
    page.get_by_role('button', name='已派发名单', exact=True).click()
    section = page.get_by_role('region', name='已派发客户名单', exact=True)
    day = section.get_by_label('派发日期（北京时间）')
    preview = section.get_by_role('button', name='查看名单')
    download = section.get_by_role('button', name='导出当天已派发名单 CSV')
    feedback = section.get_by_role('status')
    expect(day).to_have_value('2026-11-20')
    expect(day).to_have_attribute('max', '2026-11-20')
    preview.click()
    expect(feedback).to_contain_text('2026-11-20 共 1 条')
    expect(section.get_by_text('today@example.invalid', exact=True)).to_be_visible()
    expect(section.get_by_text('已发放，已登记', exact=True)).to_be_visible()
    validity = section.get_by_text('有效期至 2026/11/30 23:59（北京时间）', exact=True)
    expect(validity).to_be_visible()
    expect(validity).to_have_css('white-space', 'nowrap')
    expect(section.get_by_role('columnheader', name='原批次')).to_have_count(0)
    expect(section.get_by_text('原批次 batch-today', exact=True)).to_be_hidden()
    section.get_by_text('派发详情', exact=True).click()
    expect(section.get_by_text('原批次 batch-today', exact=True)).to_be_visible()
    expect(section.get_by_text('账本条目 today-entry', exact=True)).to_be_visible()

    day.fill('2026-11-19')
    expect(section.get_by_text('today@example.invalid', exact=True)).to_have_count(0)
    with page.expect_download() as file:
        download.click()
    assert file.value.suggested_filename == 'FC27-已派发-2026-11-19.csv'
    raw = Path(file.value.path()).read_bytes()
    assert raw.startswith(b'\xef\xbb\xbf')
    row, = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
    assert row == {'邮箱': "'=dispatch@example.invalid", '派发时间（北京时间）': '2026-11-19 23:59:59+08:00',
                   '价值档': '高', '优惠券': "'=SUM(1,2)", '优惠': '12% OFF，最多减 $50.00', '有效期': '7 天有效',
                   '派发状态': '已派送', '登记状态': '待登记', '原批次': 'batch-previous', '原任务号': 'job-previous',
                   '账本条目': 'prior-entry'}
    expect(section.get_by_text('已派送，待登记', exact=True)).to_be_visible()
    for theme, width in [('light', 1440), ('dark', 1440), ('light', 390)]:
        page.set_viewport_size(dict(width=width, height=900))
        page.locator('#theme').select_option(theme)
        expect(page.locator('html')).to_have_attribute('data-fs-theme', theme)
        expect(download).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')

    day.fill('2026-11-18')
    preview.click()
    expect(feedback).to_have_text('2026-11-18 暂无已派发记录。')
    day.fill('2026-11-21')
    preview.click()
    assert state['dispatch_days'] == ['2026-11-20', '2026-11-19', '2026-11-18']
    day.fill('2026-11-19')
    state['deny_dispatch'] = True
    download.click()
    expect(feedback).to_contain_text('暂时无法读取')
    expect(download).to_be_enabled()
    assert not state['phase_posts'] and not state['errors'], state['errors']
    page.close()


def check_maintenance_health(browser):
    page = browser.new_page(viewport=dict(width=1920, height=900))
    state = install(page, weekly=False, health=True)
    health = page.get_by_role('list', name='自动维护健康状态')
    expect(health).to_contain_text('正常')
    expect(health.get_by_text('已配置', exact=True)).to_be_visible()
    expect(health).to_contain_text('退信率 5%')
    expect(health).to_contain_text('投诉率 0%')
    assert len({round(item.bounding_box()['y']) for item in health.get_by_role('listitem').all()}) == 1
    if CAPTURE:
        health.screenshot(path=CAPTURE / 'maintenance-health-light.png')
    state['health_anomaly'] = True
    page.get_by_role('button', name='刷新', exact=True).click()
    expect(health).to_contain_text('熔断')
    expect(health).to_contain_text('同步异常')
    expect(health).to_contain_text('最近一次发送失败')
    for theme, width in [('dark', 1366), ('light', 390), ('dark', 390)]:
        page.set_viewport_size(dict(width=width, height=900))
        page.locator('#theme').select_option(theme)
        expect(page.locator('html')).to_have_attribute('data-fs-theme', theme)
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
        if CAPTURE:
            health.screenshot(path=CAPTURE / f'maintenance-health-{theme}-{width}.png')
    health.get_by_role('button', name='查看同步历史').click()
    expect(page.get_by_role('heading', name='同步历史')).to_be_visible()
    page.get_by_text('待导入 CSV 怎么处理？', exact=True).click()
    expect(page.get_by_text('移除 CSV 目标标签中没有的原受管标签', exact=False)).to_be_visible()
    expect(page.get_by_text('关闭「设置为订阅」', exact=False)).to_be_visible()
    page.locator('#zone-tab-overview').click()
    health.get_by_role('button', name='查看邮件回执').click()
    receipts = page.get_by_role('region', name='发送回执')
    expect(receipts.get_by_role('row', name='点击 2（10%） 2（10%）')).to_be_visible()
    sources = page.get_by_role('region', name='拉黑名单来源')
    expect(sources.get_by_role('row', name='Mamba 退订 3')).to_be_visible()
    for table in (receipts, sources):
        assert table.evaluate('(table) => table.scrollWidth === table.clientWidth')
    assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
    if CAPTURE:
        page.set_viewport_size(dict(width=390, height=1200))
        page.locator('#zone-email-receipts').screenshot(path=CAPTURE / 'maintenance-receipts-dark-390.png')
    assert not state['phase_posts'] and not state['errors'], state['errors']
    page.close()


def check_retention_email(browser):
    for width, height in ((1920, 1080), (1366, 900), (390, 844)):
        for theme in ('light', 'dark'):
            page = browser.new_page(viewport=dict(width=width, height=height), color_scheme=theme)
            state = install(page, weekly=False, health=True, retention=True)
            page.locator('#theme').select_option(theme)
            expect(page.locator('html')).to_have_attribute('data-fs-theme', theme)

            def capture(panel, name):
                expect(panel).to_be_visible()
                assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth'), (name, width, theme)
                if CAPTURE:
                    page.evaluate('window.scrollTo({top: 0, behavior: "instant"})')
                    page.screenshot(path=CAPTURE / f'retention-{name}-{width}-{theme}.png', full_page=True)

            overview = page.get_by_role('tabpanel', name='总览')
            week = overview.get_by_role('region', name='自动邮件本周漏斗')
            expect(week.get_by_text('26 封', exact=True)).to_be_visible()
            expect(week.get_by_text('含中档 12 封。中档用券付款另见实验追踪。', exact=True)).to_be_visible()
            channel_summary = overview.get_by_role('heading', name='本周联系用了哪些渠道？').locator('..')
            expect(channel_summary.get_by_text('23', exact=True)).to_be_visible()
            assert len(week.locator('[data-step]').all()) == 5
            capture(overview, 'overview')
            channel_summary.get_by_role('button', name='今日 WhatsApp 跟进').click()
            outreach = page.get_by_role('tabpanel', name='人工触达')
            expect(outreach.get_by_role('button', name='今日 WhatsApp 跟进', exact=True)).to_have_attribute('aria-pressed', 'true')
            expect(outreach.get_by_text('共 3 人。', exact=True)).to_be_visible()
            outreach.get_by_role('button', name='全部待联系', exact=True).click()
            expect(outreach.get_by_text('共 8 人。', exact=True)).to_be_visible()

            page.get_by_role('tab', name='效果追踪').click()
            effects = page.get_by_role('tabpanel', name='效果追踪')
            expect(effects.get_by_role('button', name='全部渠道', exact=True)).to_have_attribute('aria-pressed', 'true')
            expect(effects.get_by_text('累计维护 235 人', exact=True).first).to_be_visible()
            expect(effects.get_by_role('heading', name='分渠道横比')).to_be_visible()
            expect(effects.get_by_role('heading', name='人工邮件（未接入系统记录）')).to_be_visible()
            expect(effects.get_by_text('原审批发券时间起算，补发邮件只按实际受理回执计数', exact=False)).to_be_visible()
            detail = effects.get_by_role('region', name='自动邮件转化漏斗')
            expect(detail).to_have_count(0)
            effects.get_by_role('group', name='聚焦渠道').get_by_role('button', name='自动邮件', exact=True).click()
            expect(effects.get_by_text('自动邮件累计受理 63 人', exact=False)).to_be_visible()
            expect(effects.get_by_text('联系后已覆盖 50 人', exact=False)).to_be_visible()
            effects.get_by_label('统计方式').select_option('mature')
            expect(detail.get_by_text('52 封', exact=True)).to_be_visible()
            expect(detail.get_by_text('含中档 20 封。中档用券付款另见实验追踪。', exact=True)).to_be_visible()
            assert [row.get_attribute('data-step') for row in detail.locator('[data-step]').all()] == [
                'accepted', 'delivered', 'opened', 'clicked', 'coupon_paid']
            expect(detail.get_by_text('待注册 → 已注册', exact=True)).to_be_visible()
            expect(detail.get_by_text('邮件后补打', exact=True)).to_be_visible()
            expect(detail.get_by_text('8', exact=True)).to_be_visible()
            effects.get_by_text('这块怎么读？', exact=True).click()
            expect(effects.get_by_text('各渠道从本渠道在末购周期内首次联系起算。', exact=False)).to_be_visible()
            expect(effects.get_by_text('首次联系后用券付款（人数）', exact=True)).to_have_count(4)
            expect(detail.get_by_text('按每封邮件关联的原券批次统计', exact=False)).to_be_visible()
            modes = detail.get_by_role('region', name='分邮件类型的转化')
            expect(modes.get_by_role('rowheader', name='券到期提醒')).to_be_visible()
            assert modes.evaluate('table => table.scrollWidth <= table.clientWidth'), (width, theme)
            expect(effects.get_by_text('当前邮件漏斗有 11 张券付款，自动邮件渠道卡有 6 位客户用券付款。', exact=True)).to_be_visible()
            capture(effects, 'effects')
            tier = effects.get_by_label('价值档')
            tier.select_option('mid')
            effects.get_by_role('button', name='查询', exact=True).click()
            expect(detail.get_by_text('20 封', exact=True)).to_be_visible()
            expect(detail.locator('[data-step="coupon_paid"]').get_by_text('未纳入', exact=True)).to_be_visible()
            expect(effects.get_by_text('累计维护 235 人', exact=True).first).to_be_visible()
            expect(effects.get_by_role('heading', name='分渠道横比')).to_have_count(0)
            capture(effects, 'effects-mid')
            effects.get_by_role('button', name='全部渠道', exact=True).click()
            expect(tier).to_have_value('')
            expect(effects.get_by_text('累计维护 235 人', exact=True).first).to_be_visible()
            expect(effects.get_by_role('heading', name='分渠道横比')).to_be_visible()
            expect(effects.get_by_role('heading', name='人工邮件（未接入系统记录）')).to_be_visible()
            expect(effects.get_by_text('原审批发券时间起算，补发邮件只按实际受理回执计数', exact=False)).to_be_visible()
            effects.get_by_role('group', name='聚焦渠道').get_by_role('button', name='自动邮件', exact=True).click()

            page.get_by_role('tab', name='人工触达').click()
            outreach = page.get_by_role('tabpanel', name='人工触达')
            table = outreach.get_by_role('region', name='人工触达名单', exact=True).last
            for status in ('未发', '已发未开', '已打开', '已点击', '原券通知已发', '邮件退信'):
                expect(table.get_by_text(status, exact=True).first).to_be_visible()
            expect(table.locator(f'time[datetime="{NOW}"]')).to_have_count(7)
            assert table.evaluate('grid => grid.scrollWidth <= grid.clientWidth'), (width, theme)
            capture(outreach, 'outreach')

            outreach.get_by_role('button', name='今日 WhatsApp 跟进', exact=True).click()
            expect(table.get_by_text('发券邮件满 72 小时未下单', exact=True)).to_have_count(3)
            expect(table.get_by_role('button', name='发券', exact=True)).to_have_count(0)
            expect(table.get_by_role('rowheader')).to_have_count(3)
            assert state['recommendation_queries'][-1]['email_auto_filter'] == 'whatsapp_72h'
            with page.expect_download() as exported:
                outreach.get_by_role('button', name='导出 CSV').click()
            rows = list(csv.DictReader(io.StringIO(Path(exported.value.path()).read_bytes().decode('utf-8-sig'))))
            by_email = {row['邮箱']: row for row in rows}
            assert len(by_email) == 3
            whatsapp = by_email['retention-fixture-5@example.invalid']
            assert all(row['原券预计到期（北京时间）'] for row in rows)
            assert (whatsapp['推荐渠道'], whatsapp['邮件标题'], whatsapp['文案']) == ('WhatsApp', '', 'Example outreach text.')
            if (width, theme) == (390, 'dark'):
                capture(outreach, 'priority')
                state['outreach_receipts_missing'] = True
                downloads = []
                page.on('download', lambda download: downloads.append(download))
                outreach.get_by_role('button', name='导出 CSV').click()
                expect(outreach.get_by_text('暂时无法读取自动邮件状态，请稍后重试。', exact=True)).to_be_visible()
                assert not downloads
                state['outreach_receipts_missing'] = False
            outreach.get_by_role('button', name='邮件已点击', exact=True).click()
            expect(table.get_by_text('已点击', exact=True)).to_be_visible()
            expect(table.get_by_role('rowheader')).to_have_count(1)
            assert state['recommendation_queries'][-1]['email_auto_filter'] == 'clicked'
            state['email_receipts_missing'] = True
            page.get_by_role('tab', name='效果追踪').click()
            expect(detail.get_by_text('中档邮件回执待核', exact=False)).to_be_visible()
            expect(detail.get_by_text('32 封', exact=True)).to_be_visible()
            assert not state['phase_posts'] and not state['errors'], state['errors']
            page.close()


def check_circuit_recovery(browser):
    page = browser.new_page(viewport=dict(width=390, height=880))
    state = install(page, weekly=False, health=True)
    state['reminders'] = {kind: dict(enabled=False, actor='mamba-circuit', reason='circuit_bounce', revision=4)
                          for kind in ('register', 'expiry')}
    page.get_by_role('button', name='刷新', exact=True).click()
    health = page.get_by_role('list', name='自动维护健康状态')
    expect(health).to_contain_text('待注册提醒、券到期提醒')
    page.get_by_role('tab', name='自动邮件').click()
    pending = page.locator('#zone-email-settings').get_by_text('熔断待恢复', exact=False)
    expect(pending).to_have_text('熔断待恢复：待注册提醒、券到期提醒')
    card = page.get_by_role('region', name='待注册提醒', exact=True)
    card.get_by_role('checkbox').check()
    save = card.get_by_role('button', name='保存设置')
    page.once('dialog', lambda dialog: dialog.dismiss())
    save.click()
    assert not state['phase_posts']
    def confirm(dialog):
        assert '待注册提醒' in dialog.message
        dialog.accept()
    page.once('dialog', confirm)
    save.click()
    expect(pending).to_have_text('熔断待恢复：券到期提醒')
    assert state['reminders']['register'] == dict(enabled=True, revision=5)
    assert state['reminders']['expiry']['revision'] == 4
    state['reminders']['expiry']['actor'] = 'admin'
    state['coupon'] = dict(enabled=False, actor='mamba-circuit', reason='circuit_bounce', revision=9, daily_limit=27)
    page.get_by_role('tab', name='总览').click()
    page.get_by_role('tab', name='自动邮件').click()
    expect(pending).to_have_text('熔断待恢复：券到账通知')
    coupon = page.get_by_label('启用自动发送', exact=True)
    coupon.check()
    page.once('dialog', lambda dialog: dialog.accept() if '券到账通知' in dialog.message else dialog.dismiss())
    coupon.locator('xpath=ancestor::form').get_by_role('button', name='保存设置').click()
    expect(pending).to_have_count(0)
    expect(coupon).to_be_checked()
    assert state['coupon']['revision'] == 10 and state['coupon']['daily_limit'] == 27
    assert len(state['phase_posts']) == 2 and not state['errors']
    page.close()


def check_reminders(browser):
    for width, theme in ((1366, 'light'), (1366, 'dark'), (390, 'light'), (390, 'dark')):
        page = browser.new_page(viewport=dict(width=width, height=880), color_scheme=theme)
        state = install(page, weekly=False, health=True, retention=True)
        page.locator('#theme').select_option(theme)
        expect(page.locator('html')).to_have_attribute('data-fs-theme', theme)
        page.get_by_role('tab', name='自动邮件').click()
        register = page.get_by_role('region', name='待注册提醒', exact=True)
        expiry = page.get_by_role('region', name='券到期提醒', exact=True)
        for card, name in ((register, '待注册提醒'), (expiry, '券到期提醒')):
            expect(card.get_by_role('checkbox', name='启用' + name)).not_to_be_checked()
            expect(card.get_by_role('heading', name='近 7 天发送回执')).to_be_visible()
            card.get_by_role('button', name='模拟预览').click()
            expect(card.get_by_role('status')).to_contain_text('正在计算候选人数')
            expect(card.get_by_role('status')).to_contain_text('候选 2 人')
            expect(card.get_by_text('72 小时频率上限')).to_be_visible()
            for table in card.locator('.phase-table').all():
                assert table.evaluate('table => table.scrollWidth <= table.clientWidth'), (name, width, theme)
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth'), (width, theme)
        if CAPTURE:
            page.evaluate('window.scrollTo({top: 0, behavior: "instant"})')
            page.screenshot(path=CAPTURE / f'reminders-{width}-{theme}.png', full_page=True)
        register.get_by_role('checkbox').check()
        register.get_by_role('button', name='保存设置').click()
        expect(register.get_by_text('已启用', exact=True)).to_be_visible()
        expect(expiry.get_by_role('checkbox')).not_to_be_checked()
        assert state['reminders']['register'] == dict(enabled=True, revision=1)
        page.close()


def check_blacklist_encoding(browser):
    page = browser.new_page(viewport=dict(width=1366, height=880))
    state = install(page, weekly=False)
    page.get_by_role('tab', name='规则与设置').click()
    page.get_by_role('button', name='Mamba 每周同步').click()
    csv = ('黑名单编号, 邮箱, 手机号, 加入时间, 来源, 状态\r\n'
           '1,one@example.invalid,,2026-12-05,后台,黑名单\r\n'
           '2,two@example.invalid,,2026-12-05,后台,黑名单\r\n')
    page.get_by_label('黑名单 CSV').set_input_files(
        dict(name='blacklist.csv', mimeType='text/csv', buffer=csv.encode('gb18030')))
    page.get_by_role('button', name='加入 FS 拉黑名单').click()
    expect(page.get_by_text('已新增 2 人，跳过 0 行。', exact=True)).to_be_visible()
    assert state['blacklist_csv'] == csv
    page.close()


def check_campaigns(browser):
    for width, theme in ((1366, 'light'), (1366, 'dark'), (390, 'light'), (390, 'dark')):
        page = browser.new_page(viewport=dict(width=width, height=880), color_scheme=theme)
        state = install(page)
        page.locator('#theme').select_option(theme)
        expect(page.locator('html')).to_have_attribute('data-fs-theme', theme)
        page.get_by_role('tab', name='活动群发').click()
        panel = page.get_by_role('tabpanel', name='活动群发')
        expect(panel.get_by_role('heading', name='活动名单')).to_be_visible()
        expect(panel.get_by_role('button', name='准备导入名单')).to_be_hidden()
        expect(panel.get_by_label('仅含近 90 天有互动的人')).to_be_checked()
        panel.get_by_text('展开更多筛选', exact=False).click()
        panel.get_by_label('最近一单国家或地区代码').fill('gb')
        if (width, theme) == (1366, 'light'):
            state['fail_campaign_preview'] = True
            panel.get_by_role('button', name='预览人数', exact=True).click()
            expect(page.locator('#phase-status')).to_contain_text('邮件回执暂时不可用')
            expect(panel.get_by_role('button', name='预览人数', exact=True)).to_be_enabled()
        panel.get_by_role('button', name='预览人数', exact=True).click()
        expect(page.locator('#phase-status')).to_have_text('正在计算候选人数…')
        expect(panel.get_by_text('候选人数 14 人')).to_be_visible()
        assert state['campaign_polls'] >= 2
        expect(panel.get_by_text('近 90 天打开/点击', exact=False)).to_be_visible()
        expect(panel.get_by_text('在拉黑名单 2 人')).to_be_visible()
        expect(panel.get_by_text('近 7 天已收自动邮件 3 人')).to_be_visible()
        expect(panel.get_by_text('30 天频率上限 1 人')).to_be_visible()
        method = panel.get_by_label('导入方式').bounding_box()
        submit = panel.get_by_role('button', name='准备导入名单').bounding_box()
        assert (method['x'] + method['width'] <= submit['x']
                or method['y'] + method['height'] <= submit['y']), (width, theme)
        if CAPTURE:
            page.evaluate('window.scrollTo({top: 0, behavior: "instant"})')
            page.screenshot(path=CAPTURE / f'campaign-preview-{width}-{theme}.png', full_page=True)
        panel.get_by_label('活动名称').fill('Winter Sale')
        panel.get_by_label('标签后缀').fill('winter-sale')
        panel.get_by_label('计划发送').fill('2026-12-20T18:00')
        panel.get_by_role('button', name='准备导入名单').click()
        expect(panel.get_by_text('Winter Sale', exact=True)).to_be_visible()
        expect(panel.get_by_role('button', name='继续核对与导入')).to_be_visible()
        expect(panel.get_by_role('button', name='下载 Mamba 导入表（xlsx）')).to_be_visible()
        panel.get_by_role('button', name='+ 新建活动').click()
        panel.get_by_text('Mamba 导入步骤', exact=True).click()
        expect(panel.get_by_text('关闭「导入后同步生成用户分组」', exact=False)).to_be_visible()
        expect(panel.get_by_text('会被建成「未订阅」', exact=False)).to_be_visible()
        panel.get_by_role('button', name='收起新建').click()
        with page.expect_download() as mamba:
            panel.get_by_role('button', name='下载 Mamba 导入表（xlsx）').click()
        assert mamba.value.suggested_filename == 'CAMP-20261220-winter-sale-mamba.xlsx'
        assert Path(mamba.value.path()).read_bytes() == XLSX_FIXTURE
        expect(page.locator('#phase-status')).to_contain_text('本次过滤 1 人')
        with page.expect_download() as exported:
            panel.get_by_role('button', name='下载待导入 CSV').click()
        csv_rows = list(csv.DictReader(io.StringIO(Path(exported.value.path()).read_bytes().decode('utf-8-sig'))))
        assert csv_rows == [{'Email': 'campaign-fixture@example.invalid', 'Tags': 'CAMP-20261220-winter-sale'}]
        expect(panel.get_by_text('已导入或导出 12 人', exact=False)).to_be_visible()
        expect(page.locator('#phase-status')).to_contain_text('本次过滤 1 人')
        panel.get_by_label('实际发送').fill('2026-12-20T18:00')
        panel.get_by_label('Mamba 活动 ID').fill('fixture-campaign')
        panel.get_by_label('实发人数').fill('12')
        panel.get_by_label('活动券 ID').fill('812')
        panel.get_by_text('回填 Mamba 活动回执（选填）', exact=True).click()
        panel.get_by_label('送达（选填）').fill('11')
        panel.get_by_label('点击（选填）').fill('0')
        panel.get_by_role('button', name='回填发送结果').click()
        expect(panel.get_by_text('实发 12 人', exact=False).first).to_be_visible()
        expect(panel.locator('.camp-cell', has_text='打开').get_by_text('未取得', exact=True)).to_be_visible()
        panel.get_by_role('button', name='复盘此活动').click()
        expect(panel.get_by_text('$500.23')).to_be_visible()
        expect(panel.get_by_text('使用活动券的订单')).to_be_visible()
        expect(panel.get_by_text('1 人待核，未计入复盘。')).to_be_visible()
        expect(panel.get_by_text('发送后拉黑 1 人', exact=False)).to_be_visible()
        panel.get_by_role('button', name='只读核对原请求').click()
        expect(panel.get_by_text('已导入或导出 13 人', exact=False)).to_be_visible()
        panel.get_by_role('button', name='复盘此活动').click()
        expect(panel.get_by_text('$500.23')).to_be_visible()
        expect(panel.get_by_text('1 人待核，未计入复盘。')).to_have_count(0)
        expect(panel.get_by_text('FS 订单投影没有 utm_campaign 字段', exact=False)).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth'), (width, theme)
        assert not state['errors'], state['errors']
        if CAPTURE:
            page.evaluate('window.scrollTo({top: 0, behavior: "instant"})')
            page.screenshot(path=CAPTURE / f'campaign-results-{width}-{theme}.png', full_page=True)
        page.close()


def check_campaign_effects(browser):
    for width, theme in ((1366, 'light'), (1366, 'dark'), (390, 'light')):
        page = browser.new_page(viewport=dict(width=width, height=880), color_scheme=theme)
        state = install(page)
        tag = 'CAMP-20261211-price-drop'
        state['campaign'] = dict(tag=tag, name='Price drop', planned_at=NOW, actual_at=NOW, count=120,
                                 state='ready', sent_count=119, final_count=120, accepted=0, manual=120, excluded=0)
        state['campaign_effects'] = dict(tag=tag, state='ready', start=NOW, as_of=NOW, listed_recipients=120,
            pending_members=0, mamba=dict(sent=119, as_of=NOW,
            events=dict(clicked=dict(count=12, rate=12/119)), links={'/Fc-27/Coins.html': dict(count=9, rate=9/119)}),
            windows=[dict(days=7, state='ready', end=NOW, outcomes=dict(orders=14, buyers=12, amount_usd='500.23',
                          gross_cny='600.00', coins_k='3000'),
                          ga4=dict(state='ready', from_date='2026-11-20', through_date='2026-11-27',
                                   sessions=10, purchases=2, revenue_usd='21.30')),
                     dict(days=14, state='observing', end=NOW, ga4=dict(state='observing'))])
        page.locator('#theme').select_option(theme)
        page.get_by_role('tab', name='活动群发').click()
        panel = page.get_by_role('tabpanel', name='活动群发')
        panel.get_by_role('button', name='复盘此活动').click()
        expect(panel.get_by_role('heading', name='实发后 7 天复盘')).to_be_visible()
        expect(panel.get_by_text('点击人数', exact=True)).to_be_visible()
        expect(panel.get_by_text('点击率 10.08%', exact=True)).to_be_visible()
        expect(panel.get_by_text('/Fc-27/Coins.html', exact=True)).to_be_visible()
        expect(panel.get_by_text('¥600.00', exact=True)).to_be_visible()
        expect(panel.get_by_text('GA4 购买收入', exact=True)).to_be_visible()
        panel.get_by_text('这块怎么读？', exact=True).click()
        expect(panel.get_by_text('mamba 或 mambasend', exact=False)).to_be_visible()
        panel.get_by_role('button', name='14 天窗口', exact=True).click()
        expect(panel.get_by_role('heading', name='实发后 14 天复盘')).to_be_visible()
        expect(panel.get_by_text('该窗口尚未结束。', exact=True)).to_be_visible()
        state['campaign_effects']['windows'][0]['ga4'].update(
            state='no_rows', sessions=0, purchases=0, revenue_usd='0.00')
        panel.get_by_role('button', name='复盘此活动').click()
        expect(panel.get_by_text('GA4 无数据。该窗口无匹配活动标签的报表行。', exact=True)).to_be_visible()
        for name, value in (('GA4 会话', '0'), ('GA4 购买', '0'), ('GA4 购买收入', '$0.00')):
            card = panel.locator('.phase-kpi').filter(has=page.get_by_text(name, exact=True))
            expect(card.locator('strong')).to_have_text(value)
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth'), (width, theme)
        assert not state['errors'], state['errors']
        if CAPTURE:
            page.screenshot(path=CAPTURE / f'campaign-effects-{width}-{theme}.png', full_page=True)
        page.close()


def check_mid_retention(browser):
    for width, theme in ((1920, 'light'), (1366, 'dark'), (390, 'light')):
        page = browser.new_page(viewport=dict(width=width, height=900), color_scheme=theme)
        state = install(page, weekly=False)
        page.get_by_role('tab', name='自动邮件').click()
        expect(page.get_by_label('自动邮件上海自然日总上限')).to_have_attribute('max', '300')
        expect(page.get_by_label('启用 mid 自动发券和邮件')).not_to_be_checked()
        limit = page.get_by_label('拟上线日上限')
        expect(limit).to_have_value('120', timeout=1500)
        limit.fill('220')
        page.get_by_role('button', name='记录今日模拟').click()
        expect(page.get_by_text('现行总上限 20 封，模拟总上限 220 封。')).to_be_visible()
        expect(page.get_by_text('模拟 mid 邮件剩余 190 封。')).to_be_visible()
        expect(page.get_by_text('预计入组按客户跨日去重', exact=False)).to_be_visible()
        expect(page.get_by_text('2026-11-19 尚未模拟')).to_be_visible()
        page.get_by_role('tab', name='效果追踪').click()
        page.get_by_role('button', name='mid 随机试验').click()
        expect(page.get_by_text('回购率比对照组多 2.00 个百分点', exact=False)).to_be_visible()
        expect(page.get_by_text('回购率比对照组多 2.50 个百分点', exact=False)).to_be_visible()
        expect(page.get_by_text('样本还少，仅供参考', exact=False)).to_have_count(2)
        expect(page.get_by_text('$125.50', exact=True)).to_be_visible()
        page.get_by_label('观察窗口').select_option('mature')
        page.get_by_role('button', name='更新结果').click()
        expect(page.get_by_label('观察窗口')).to_have_value('mature')
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth'), (width, theme)
        assert not state['errors'], state['errors']
        if CAPTURE:
            page.screenshot(path=CAPTURE / f'mid-retention-{width}-{theme}.png', full_page=True)
        page.close()


def check_campaign_void(browser):
    page = browser.new_page(viewport=dict(width=390, height=844), color_scheme='dark')
    state = install(page)
    state['campaign'] = dict(tag='CAMP-20261220-fixture', name='Unsent campaign', planned_at=NOW,
                             actual_at=None, count=1, state='ready', accepted=0, manual=1, final_count=1, excluded=0)
    page.get_by_role('tab', name='活动群发').click()
    void = page.get_by_role('button', name='作废未发活动')
    page.once('dialog', lambda dialog: dialog.dismiss())
    void.click()
    expect(void).to_be_visible()
    assert state['campaign']['state'] == 'ready'
    page.once('dialog', lambda dialog: dialog.accept())
    void.click()
    expect(page.get_by_text('已作废', exact=True).first).to_be_visible()
    expect(page.get_by_role('button', name='下载待导入 CSV')).to_have_count(0)
    page.close()


if __name__ == "__main__":
    subprocess.run(['node', str(ROOT / 'ui-system/modules/navigation-experience/build.cjs')], check=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get('FS_BROWSER_EXECUTABLE'))
        check_customer_table_layout(browser)
        check_desktop(browser)
        check_narrow_and_denied(browser)
        check_history_download(browser)
        check_customer_zone_tabs(browser)
        check_multihue(browser)
        check_phase_default_view(browser)
        check_phase(browser)
        check_review_decisions(browser)
        check_four_tiers(browser)
        check_daily_dispatch(browser)
        check_maintenance_health(browser)
        check_retention_email(browser)
        check_reminders(browser)
        check_circuit_recovery(browser)
        check_blacklist_encoding(browser)
        check_campaigns(browser)
        check_campaign_effects(browser)
        check_campaign_void(browser)
        check_mid_retention(browser)
        browser.close()
    print("VIP tracking browser checks passed")
