"""Internal FC27 coupon delivery; requires a verified MMOEXP site-member provider.

This module deliberately has no HTTP or Discord entry point. A site service
must authenticate the current member before it invokes the reward ledger.
"""

import hashlib
from http.client import HTTPConnection, HTTPException
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from match_rewards import RewardError, coupon_snapshot_fingerprint


EMAIL = re.compile(r"[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+\Z")
COUPON_FIELDS = (
    'id', 'title', 'type', 'fetch_scene', 'status', 'mode_type', 'attain', 'reduce',
    'max_reduce', 'limit_qty', 'repeat_qty', 'time_effect', 'start_time', 'end_time',
    'days', 'site_id', 'game_id', 'product_type', 'goods_id', 'scope_bindings', 'is_open',
)
COUNTS = ('success', 'not_found', 'pending_register', 'skipped_limit', 'failed')
ADAPTER_ERROR = 'Coupon adapter is unavailable'


def normalized_email(value):
    if not isinstance(value, str) or len(value) > 254 or not EMAIL.fullmatch(value.strip()):
        raise RewardError("Valid MMOEXP account email is required")
    return value.strip().lower()


def verified_email(site_member, expected_member_id):
    """Accept only an identity assertion supplied by the MMOEXP site backend."""
    if (not isinstance(site_member, dict) or
            type(site_member.get("site_id")) is not int or site_member["site_id"] != 266 or
            type(site_member.get("member_id")) is not int or
            site_member["member_id"] != expected_member_id or
            site_member.get("email_verified") is not True or
            site_member.get("account_active") is not True):
        raise RewardError("Verified MMOEXP member is required")
    try:
        return normalized_email(site_member.get("email"))
    except RewardError:
        raise RewardError("Verified MMOEXP member is required") from None


def email_fingerprint(email):
    return hashlib.sha256(email.encode("utf-8")).hexdigest()


class CouponBridge:
    """Use the existing loopback HMAC proxy, which owns signing and credentials."""

    def _request(self, path, payload=None):
        connection = HTTPConnection('127.0.0.1', 8911, timeout=95)
        try:
            body = None if payload is None else json.dumps(
                payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            connection.request('GET' if payload is None else 'POST', path,
                               body, {'Content-Type': 'application/json'})
            with connection.getresponse() as response:
                if not 200 <= response.status < 300:
                    raise RewardError(ADAPTER_ERROR)
                raw = response.read(2_000_000)
            if len(raw) >= 2_000_000:
                raise RewardError(ADAPTER_ERROR)
            result = json.loads(raw)
            if not isinstance(result, dict) or type(result.get('code')) is bool or result.get('code') != 1:
                raise RewardError(ADAPTER_ERROR)
            return result.get('data')
        except (OSError, HTTPException, ValueError):
            raise RewardError(ADAPTER_ERROR) from None
        finally:
            connection.close()

    @staticmethod
    def _validate_id(coupon_id):
        if type(coupon_id) is not int or not 0 < coupon_id < 2**53:
            raise RewardError(ADAPTER_ERROR)

    @staticmethod
    def _recipient(email, batch_no):
        if (not isinstance(email, str) or len(email) > 254 or not EMAIL.fullmatch(email)
                or not isinstance(batch_no, str) or not re.fullmatch(r'FC27[RW]_[A-F0-9]{32}', batch_no)):
            raise RewardError(ADAPTER_ERROR)
        return email.lower()

    def detail(self, coupon_id):
        self._validate_id(coupon_id)
        data = self._request(f'/admin/market.Coupon/edit?id={coupon_id}')
        row = data.get('row') if isinstance(data, dict) else None
        if not isinstance(row, dict):
            raise RewardError(ADAPTER_ERROR)
        try:
            if (float(row['id']) != coupon_id or float(row['site_id']) not in (0, 266)
                    or type(row.get('fetch_scene')) is bool or row.get('fetch_scene') != 4
                    or type(row.get('status')) is bool or row.get('status') != 1):
                raise RewardError(ADAPTER_ERROR)
        except (KeyError, ValueError, TypeError, OverflowError):
            raise RewardError(ADAPTER_ERROR) from None
        if row.get('time_effect') == 1 and row.get('time_effect') is not True and row.get('end_time'):
            try:
                expires = datetime.fromisoformat(row['end_time'].replace(' ', 'T') + '+08:00')
            except ValueError:
                pass  # The previous adapter ignored unparseable Date.parse results.
            except (AttributeError, TypeError):
                raise RewardError(ADAPTER_ERROR) from None
            else:
                if expires < datetime.now(timezone(timedelta(hours=8))):
                    raise RewardError(ADAPTER_ERROR)
        return {key: row[key] for key in COUPON_FIELDS if key in row}

    def grant(self, coupon_id, email, batch_no):
        self._validate_id(coupon_id)
        email = self._recipient(email, batch_no)
        data = self._request('/admin/market.CouponGrant/import', {
            'site_id': 266, 'coupon_id': coupon_id, 'grant_batch_no': batch_no, 'emails': email,
        })
        return grant_result(data, email, batch_no)

    def reconcile(self, job_id, email, batch_no):
        email = self._recipient(email, batch_no)
        if not isinstance(job_id, str) or not re.fullmatch(r'[A-Za-z0-9:_-]{1,128}', job_id):
            raise RewardError(ADAPTER_ERROR)
        data = self._request('/admin/market.CouponGrant/jobStatus?' + urlencode({'job_id': job_id}))
        return grant_result(data, email, batch_no, job_id)


def grant_result(data, email, batch_no, job_id=None):
    """Interpret the same exact recipient, batch and job as Lucky Loot grantResult."""
    unknown = {'state': 'unknown', 'reason': '发券结果未确认，请核对原记录'}
    if not isinstance(data, dict) or (data.get('batch_no') and data['batch_no'] != batch_no):
        return unknown
    if job_id and str(data.get('job_id') or job_id) != job_id:
        return unknown
    if not job_id and data.get('mode') == 'async' and data.get('job_id'):
        return {'state': 'pending', 'job_id': str(data['job_id']), 'reason': '后台发券任务处理中'}
    if job_id and data.get('status') in ('running', 'pending'):
        return {'state': 'pending', 'job_id': job_id, 'reason': '后台发券任务处理中'}
    rows = data.get('rows')
    row = rows[0] if isinstance(rows, list) and len(rows) == 1 else None
    if not isinstance(row, dict) or str(row.get('email') or '').lower() != email:
        return unknown
    if any(type(data[k]) not in (int, float) or data[k] not in (0, 1)
           for k in COUNTS if k in data):
        return unknown
    if any(type(data[k]) is bool or data[k] != 1 for k in ('total', 'processed') if k in data):
        return unknown
    if sum(data.get(k) == 1 for k in COUNTS) != 1:
        return unknown
    member_coupon_id = str(row.get('member_coupon_id') or '')
    issued = re.fullmatch(r'[1-9][0-9]*', member_coupon_id)
    if data.get('success') == 1 and issued and data.get('status') != 'failed':
        return {'state': 'confirmed', 'member_coupon_id': member_coupon_id, 'reason': '优惠券已发放到账户'}
    if data.get('success') == 0 and not issued:
        if data.get('pending_register') == 1:
            return {'state': 'pending_register', 'reason': '后台已记录，等待该邮箱注册；请勿重复发送'}
        if data.get('skipped_limit') == 1:
            return {'state': 'limit', 'reason': '该邮箱已达此券领取上限'}
        if data.get('failed') == 1 or data.get('not_found') == 1:
            return {'state': 'rejected', 'reason': '后台未发放，需管理员处理'}
    return unknown


class RewardDelivery:
    def __init__(self, store, member_provider, coupon_adapter):
        self.store = store
        self.member_provider = member_provider
        self.coupon_adapter = coupon_adapter

    def _member_email(self, member_id):
        return verified_email(self.member_provider(member_id), member_id)

    @staticmethod
    def _coupon_detail(row, coupon_id):
        if (not isinstance(row, dict) or
                type(row.get("id")) not in (int, str) or str(row["id"]) != str(coupon_id) or
                int(row.get("site_id") or 0) != 266 or
                int(row.get("game_id") or 0) != 1327 or
                int(row.get("fetch_scene") or 0) != 4 or
                int(row.get("status") or 0) != 1):
            raise RewardError("FC27 coupon is unavailable")
        return coupon_snapshot_fingerprint(row)

    def deliver(self, claim_id):
        """Submit at most one Admin grant for a reserved, verified member."""
        target = self.store.grant_target(claim_id)
        if not target:
            raise RewardError("Claim not found")
        if target["status"] != "reserved":
            return self.store.grant_target(claim_id)
        if not target["enabled"]:
            raise RewardError("Offer is unavailable")
        email = self._member_email(target["site_member_id"])
        return self._deliver_email(claim_id, target, email)

    def _deliver_email(self, claim_id, target, email):
        row = self.coupon_adapter.detail(target["coupon_id"])
        fingerprint = self._coupon_detail(row, target["coupon_id"])
        dispatch = self.store.begin_grant(claim_id, fingerprint,
                                          email_fingerprint(email))
        try:
            result = self.coupon_adapter.grant(dispatch["coupon_id"],
                                               email, dispatch["batch_no"])
        except Exception:
            self.store.record_grant_result(claim_id, "unknown")
            return self.store.grant_target(claim_id)
        if not isinstance(result, dict):
            result = {}
        if result.get("state") == "confirmed" and result.get("member_coupon_id"):
            self.store.record_grant_result(claim_id, "confirmed",
                                           member_coupon_id=str(result["member_coupon_id"]))
        elif result.get("state") == "pending" and result.get("job_id"):
            self.store.record_grant_result(claim_id, "pending",
                                           job_id=str(result["job_id"]))
        else:
            self.store.record_grant_result(claim_id, "unknown")
        return self.store.grant_target(claim_id)

    def reconcile(self, claim_id):
        """Only query the original Admin job; a second grant POST is impossible here."""
        target = self.store.grant_target(claim_id)
        if not target or target["status"] != "pending" or not target["job_id"]:
            raise RewardError("No pending grant job")
        email = self._member_email(target["site_member_id"])
        if email_fingerprint(email) != target["recipient_email_hash"]:
            self.store.record_grant_result(claim_id, "unknown", job_id=target["job_id"])
            return self.store.grant_target(claim_id)
        return self._reconcile_email(claim_id, target, email)

    def _reconcile_email(self, claim_id, target, email):
        try:
            result = self.coupon_adapter.reconcile(target["job_id"], email,
                                                   target["batch_no"])
        except Exception:
            return target  # A read-only job check may safely be retried.
        if not isinstance(result, dict):
            return target
        if result.get("state") == "confirmed" and result.get("member_coupon_id"):
            self.store.record_grant_result(claim_id, "confirmed",
                                           job_id=target["job_id"],
                                           member_coupon_id=str(result["member_coupon_id"]))
        return self.store.grant_target(claim_id)


class WeeklyEmailDelivery(RewardDelivery):
    """Send a verified weekly prize to the email privately entered by its winner."""

    def __init__(self, store, coupon_adapter):
        super().__init__(store, None, coupon_adapter)

    def deliver(self, claim_id, email):
        target = self.store.grant_target(claim_id)
        if not target:
            raise RewardError("Claim not found")
        address = normalized_email(email)
        if email_fingerprint(address) != target["recipient_email_hash"]:
            raise RewardError("Reward email changed after reservation")
        if target["status"] != "reserved":
            return target
        return self._deliver_email(claim_id, target, address)

    def reconcile(self, claim_id, email):
        target = self.store.grant_target(claim_id)
        if not target or target["status"] != "pending" or not target["job_id"]:
            raise RewardError("No pending grant job")
        address = normalized_email(email)
        if email_fingerprint(address) != target["recipient_email_hash"]:
            raise RewardError("Reward email changed after reservation")
        return self._reconcile_email(claim_id, target, address)
