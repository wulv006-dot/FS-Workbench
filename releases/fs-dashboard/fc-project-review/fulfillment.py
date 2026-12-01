"""Measure a bounded, stratified sample from historical Order FC27 Coins records."""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
import re
from statistics import median
from time import monotonic
from urllib.parse import urlencode
import sys

sys.path.insert(0, "/opt/fs-order-session")

LIST = "/order/admin_order/index.html"
DETAIL = re.compile(r"^/order/admin_order/look/id/[0-9]{1,12}[.]html$")
CN = timezone(timedelta(hours=8))
HEADERS = ["", "ID", "来源/ 商户订单号", "游戏/ 服务器", "产品", "角色名", "金额", "总量/已交量",
           "状态历时", "提单时间", "管理员/绑定下家/分组", "状态"]
def list_page(reader, filters, fields, n, deadline):
    from order_http import field_value, table_rows

    path = LIST + "?" + urlencode(dict(filters, **fields, page=n))
    root = reader._read_order_page(path, "order_list_session_unavailable", min(8, deadline - monotonic()))
    selected = {}
    echoed = {}
    for form in root.find("form"):
        for control in form.find("select"):
            key = control.attrs.get("name")
            if key in filters:
                value = field_value(control)
                selected[key] = ",".join(value) if isinstance(value, list) else value
        for control in form.find("input"):
            key = control.attrs.get("name")
            if key in fields:
                echoed[key] = field_value(control)
    if selected != filters or echoed != fields:
        raise ValueError("order_list_scope_unverified")
    table = next((table for table in root.find("table")
                  if [h.text().strip() for h in table.find("th")][1:2] == ["ID"]), None)
    if table is None or next(table.find("tbody"), None) is None:
        raise ValueError("order_list_table_missing")
    headers, records, explicit_empty = table_rows(table)
    if not records and not explicit_empty and next(next(table.find("tbody")).find("tr"), None) is not None:
        raise ValueError("order_list_empty_unverified")
    if list(headers[:-1]) != HEADERS or headers[-1] not in ("操作", "Actions"):
        raise ValueError("order_list_scope_unverified")
    rows = []
    for cells in records:
        source = cells[2].text(" ")
        platform = re.fullmatch(r"FC\s*27\s*▶\s*(PS|XBOX|PC)", cells[3].text().strip(), re.I)
        quantity = re.fullmatch(r"\s*([\d,.]+)\s*/\s*([\d,.]+)\s*", cells[7].text())
        order_id = cells[1].text().strip()
        target = next((match[0] for link in cells[12].find("a")
                       if (match := re.search(r"/order/admin_order/look/id/\d+[.]html",
                                              link.attrs.get("href") or link.attrs.get("onclick") or ""))), None)
        rows.append({"id": order_id, "merchant": source, "main": "www.mmoexp.com" in source.split(),
                     "platform": platform[1].upper() if platform else None, "quantity": quantity.groups() if quantity else None,
                     "status": cells[11].text().strip(), "detail": target})
    pages = [int(label) for pager in root.find(css="pagination") for link in pager.find("a")
             if (label := link.text().strip()).isascii() and label.isdigit()]
    last = max([n, *pages])
    return {"rows": rows, "lastPageSeen": last, "hasNext": last > n}


def detail_page(reader, row, deadline):
    root = reader._read_order_page(row["detail"], "order_detail_unavailable", min(8, deadline - monotonic()))
    logs = next((t for t in root.find("table") if [h.text().strip() for h in t.find("th")]
                 == ["日志ID", "生成时间", "操作人", "订单状态", "内容"]), None)
    if logs is None or not logs.closed:
        raise ValueError("order_detail_log_missing")
    events = []
    for log in logs.find("tr", "log-item"):
        cells = log.direct("td")
        if len(cells) != 5:
            raise ValueError("invalid_log_event")
        status = re.search(r"(?:^|\s)order-status-(\d+)(?:\s|$)", cells[3].attrs.get("class", ""))
        events.append({"id": cells[0].text().strip(), "time": cells[1].text().strip(), "status": status[1] if status else None})
    goods = []
    for table in root.find("table", "look-goods-table"):
        if not table.closed:
            raise ValueError("order_detail_goods_truncated")
        for item in table.find("tr"):
            if "data-pid" not in item.attrs:
                continue
            labels = [cell.text().strip() for cell in item.direct("td")]
            labels.extend(node.attrs["title"].strip() for node in item.find() if node.attrs.get("title"))
            base = next((m[1] for label in labels if (m := re.match(r"^([\d,]+)\s*K\s*(?:coins?\b|金币)", label, re.I))), None)
            goods.append(dict({key: item.attrs.get("data-" + key) for key in ("pid", "gid", "cid", "unit", "qty", "used")}, base=base))
    data = next((match[1] for script in root.find("script")
                 if (match := re.search(r"^\s*var\s+orderDeliveryData\s*=\s*(\{[^\n]*\});\s*$", script.text(), re.M))), None)
    records = json.loads(data) if data else {}
    if isinstance(records, list):
        records = dict(enumerate(records))
    if not isinstance(records, dict) or any(not isinstance(d, dict) for d in records.values()):
        raise ValueError("invalid_delivery_records")
    shipments = [dict({k: d.get(k) for k in ("id", "pid", "qty", "timestamp", "status")}, gift=d.get("give"))
                 for d in list(records.values())[:100]]
    return {"goods": goods, "events": events[:100], "eventCount": len(events),
            "deliveries": shipments, "deliveryCount": len(records)}


def number(value):
    try:
        result = Decimal(str(value).replace(",", ""))
    except InvalidOperation:
        return None
    return result if result.is_finite() and result >= 0 else None


def log_time(value):
    for format_ in ("%Y-%m-%d %H:%M:%S", "%y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, format_).replace(tzinfo=CN)
        except (ValueError, TypeError):
            continue
    return None


def evidence(detail, row, start, end):
    goods = detail["goods"]
    if not goods or any((g["gid"], g["cid"], g["unit"]) != ("1322", "1", "K") for g in goods):
        return "unverified_coins", None
    amounts = {g["pid"]: (number(g.get("base")), number(g.get("qty")), number(g.get("used"))) for g in goods}
    if (len(amounts) != len(goods) or any(base is None or qty is None or used is None or not 0 < base <= qty
                                          for base, qty, used in amounts.values())):
        return "unverified_purchased_quantity", None
    purchased = sum(value[0] for value in amounts.values())
    band = "atLeast1000" if purchased >= 1000 else "under1000"
    sample = {"platform": row["platform"], "band": band, "status": "unknown", "minutes": None}
    events = detail["events"]
    if not events or detail["eventCount"] != len(events):
        return "incomplete_log", sample
    sequenced = [(log_time(log.get("time")), str(log.get("id") or ""), log.get("status")) for log in events]
    if any(stamp is None or not log_id.isdigit() or status is None for stamp, log_id, status in sequenced):
        return "invalid_log_event", sample
    ordered = sorted(sequenced, key=lambda log: (log[0], int(log[1])))
    if ordered[0][2] != "1":
        return "unverified_queue_entry", sample
    opened = ordered[0][0]
    if not start <= opened.date() <= end:
        return "queue_entry_outside_requested_period", None
    sample["opened_date"] = opened.date().isoformat()
    first_issue = next((log[0] for log in ordered if log[2] == "6"), None)
    issue = first_issue is not None
    if issue != row["had_issue"]:
        return "issue_flag_log_conflict", sample
    sample["status"] = "problem" if issue else "smooth"
    if ordered[-1][2] != "3" or any(qty != used for _, qty, used in amounts.values()):
        return "unverified_completion", sample
    if not detail["deliveries"] or detail["deliveryCount"] != len(detail["deliveries"]):
        return "incomplete_deliveries", sample
    seen = set()
    delivered = defaultdict(Decimal)
    timestamps = []
    for shipment in detail["deliveries"]:
        pid, ident = str(shipment["pid"]), str(shipment["id"])
        qty, gift = number(shipment["qty"]), number(shipment["gift"])
        if (str(shipment["status"]) not in ("0", "1") or not ident.isdigit() or ident in seen
                or pid not in amounts or qty is None or gift is None):
            return "unverified_delivery_record", sample
        seen.add(ident)
        delivered[pid] += qty + gift
        try:
            timestamps.append(datetime.fromtimestamp(int(shipment["timestamp"]), CN))
        except (ValueError, OverflowError, OSError, TypeError):
            return "invalid_delivery_time", sample
    if any(delivered[pid] != qty for pid, (_, qty, _) in amounts.items()):
        return "delivery_quantity_not_reconciled", sample
    final_shipment = max(timestamps)
    if min(timestamps) < opened or final_shipment > ordered[-1][0] + timedelta(minutes=1):
        return "delivery_timeline_conflict", sample
    sample["minutes"] = (final_shipment - opened).total_seconds() / 60
    sample["first_shipment_minutes"] = (min(timestamps) - opened).total_seconds() / 60
    sample["completed_status_minutes"] = (ordered[-1][0] - opened).total_seconds() / 60
    if first_issue is not None and first_issue <= final_shipment:
        sample["problem_minutes"] = (final_shipment - first_issue).total_seconds() / 60
    return "timed", sample


def sample_days(start, end):
    count = (end - start).days
    return sorted({start, start + timedelta(days=count // 2), end})


def candidate_rows(page, day, issue, deadline):
    possible = {}
    clean_filters = {"gid[]": "1322", "status": "3", "cid": "1", "had_issue": str(int(issue)),
                     "source[]": "www.mmoexp.com"}
    fields = {"start": day.isoformat() + " 00:00", "end": (day + timedelta(days=1)).isoformat() + " 00:00"}
    proof = {"date": day.isoformat(), "hadIssue": issue, "pagesRead": 0, "lastPageSeen": None,
             "eligibleRowsListed": 0, "hasMore": None, "status": "available"}
    for n in (1, 2):
        if monotonic() >= deadline:
            proof["status"] = "read_budget"
            break
        raw = list_page(page, clean_filters, fields, n, deadline)
        proof.update(pagesRead=proof["pagesRead"] + 1, lastPageSeen=raw["lastPageSeen"], hasMore=raw["hasNext"])
        for row in raw["rows"]:
            if (not row["main"] or row["status"] != "已完成" or not row.get("platform")
                    or not re.fullmatch(r"\d{1,12}", row["id"]) or not DETAIL.fullmatch(row.get("detail") or "")
                    or row["detail"] != "/order/admin_order/look/id/" + row["id"] + ".html"):
                raise ValueError("order_list_row_scope_unverified")
            qty = number((row.get("quantity") or [None])[0])
            if qty:
                possible[row["id"]] = dict(row, had_issue=issue, day=day.isoformat(), quantity_hint=qty)
        if not raw["hasNext"]:
            break
    proof["eligibleRowsListed"] = len(possible)
    return possible, proof


def select_sample(candidates, start):
    groups = defaultdict(list)
    for order in candidates.values():
        hint = order["quantity_hint"] >= 1000
        groups[(order["platform"], hint, order["had_issue"])].append(order)
    result = []
    for group in sorted(groups):
        rows = groups[group]
        # Stable within each platform/size/problem group, spread the two slots over distinct dates when possible.
        rows.sort(key=lambda row: hashlib.sha256((start.isoformat() + "/" + row["id"]).encode()).hexdigest())
        result.append(rows[0])
        if len(rows) > 1:
            result.append(next((row for row in rows[1:] if row["day"] != rows[0]["day"]), rows[1]))
    return result


def time_summary(timed):
    if not timed:
        return {"orders": 0, "meanMinutes": None, "medianMinutes": None, "p90Minutes": None}
    ordered = sorted(timed)
    return {"orders": len(ordered), "meanMinutes": round(sum(ordered) / len(ordered), 2),
            "medianMinutes": round(median(ordered), 2),
            "p90Minutes": round(ordered[math.ceil(len(ordered) * 0.9) - 1], 2)}


def duration_summary(rows):
    totals = time_summary([row["minutes"] for row in rows if row["minutes"] is not None])
    timed = totals.pop("orders")
    problems = time_summary([row["problem_minutes"] for row in rows if row.get("problem_minutes") is not None])
    return {"orders": len(rows), "timedOrders": timed, **totals,
            "firstShipmentMinutes": time_summary([r["first_shipment_minutes"] for r in rows if "first_shipment_minutes" in r]),
            "completedStatusMinutes": time_summary([r["completed_status_minutes"] for r in rows if "completed_status_minutes" in r]),
            "problemToCompleteMinutes": problems if problems["orders"] else None}


def summarize(samples, *, by_day=False):
    groups = defaultdict(list)
    for item in samples:
        if by_day and not item.get("opened_date"):
            continue
        key = (item["platform"], item["band"], item["status"])
        groups[(item["opened_date"], *key) if by_day else key].append(item)
    rows = []
    for key, members in sorted(groups.items()):
        platform, band, status = key[-3:]
        rows.append({"game": "FC27", "platform": platform, "category": "Coins", "quantityBand": band,
                     "deliveryStatus": status, **({"date": key[0]} if by_day else {}), **duration_summary(members)})
    return rows


def daily_totals(samples):
    groups = defaultdict(list)
    for row in samples:
        if row.get("opened_date"):
            groups[row["opened_date"]].append(row)
    return [{"date": day, **duration_summary(rows)} for day, rows in sorted(groups.items())]


def collect(start, end, *, reader=None, deadline=None):
    from order_http import OrderHTTP
    page = reader if reader is not None else OrderHTTP()
    deadline = deadline if deadline is not None else monotonic() + 105
    candidates = {}
    proofs = []
    samples = []
    outcomes = Counter()
    selected = []
    for day in sample_days(start, end):
        for issue in (False, True):
            try:
                listed, proof = candidate_rows(page, day, issue, deadline)
            except (ValueError, OSError, RuntimeError) as exc:
                reason = str(exc) if isinstance(exc, ValueError) else "order_shared_read_failed"
                proofs.append({"date": day.isoformat(), "hadIssue": issue, "status": reason})
                if reason == "order_list_session_unavailable":
                    break
                continue
            candidates.update(listed)
            proofs.append(proof)
    selected = select_sample(candidates, start)
    for row in selected:
        if monotonic() >= deadline:
            outcomes["read_budget"] += 1
            continue
        try:
            detail = detail_page(page, row, deadline)
            outcome, sample = evidence(detail, row, start, end)
            outcomes[outcome] += 1
            if sample is not None:
                samples.append(sample)
        except (ValueError, TypeError, KeyError, OSError, RuntimeError):
            outcomes["order_detail_read_failed"] += 1

    return {
        "start": start.isoformat(), "end": end.isoformat(), "status": "partial" if samples else "unavailable",
        "asOf": datetime.now(CN).isoformat(),
        "source": "Order · FC 27 / www.mmoexp.com / Game Coins / 已完成 / 曾为问题单 / 订单明细",
        "definition": "P50 为可计时已完成订单分层样本的中位数，P90 为该样本按时长排序的第 90 百分位。按入队日期归集，时长单位为分钟。",
        "reason": "已完成订单分层样本。按 Order 付款日读取候选，再要求首条入队日志处于本期。末次实际发货以发货记录时间和逐项数量对齐；样本配额不代表问题率。",
        "coverage": {"candidates": len(candidates), "selected": len(selected), "retained": len(samples),
                     "timed": outcomes["timed"], "payments": proofs, "outcomes": dict(outcomes),
                     "timeZone": "Asia/Shanghai", "selection": "每期最多三日，各读曾问题及非曾问题前两页，按平台和数量等额选最多两笔"},
        "rows": summarize(samples), "daily": summarize(samples, by_day=True), "dailyTotals": daily_totals(samples),
    }



ACTIVE = {"新订单", "交易中", "再次发货", "已暂停", "问题单"}
QUEUE_FILTERS = {"all": ACTIVE, "3": {"已完成"}, "5": {"已取消"}}


def queue_partition(page, fields, order_status, issue, deadline):
    filters = {"gid[]": "1322", "status": order_status, "cid": "1",
               "had_issue": str(int(issue)), "source[]": "www.mmoexp.com"}
    rows = []
    n, last_page = 0, 1
    status = "complete"
    while n < last_page:
        if monotonic() >= deadline:
            status = "read_budget"
            break
        n += 1
        raw = list_page(page, filters, fields, n, deadline)
        if any(not row["main"] or row["status"] not in QUEUE_FILTERS[order_status] or not row.get("platform")
               or not re.fullmatch(r"\d{1,12}", row["id"]) for row in raw["rows"]):
            raise ValueError("order_queue_row_scope_unverified")
        last_page = raw["lastPageSeen"]
        rows.extend(dict(row, had_issue=issue) for row in raw["rows"])
        if raw["hasNext"] and not raw["rows"]:
            raise ValueError("order_queue_unexpected_empty_page")
    proof = {"stateFilter": order_status, "hadIssueFilter": issue, "pages": n,
             "lastPageSeen": last_page, "ordersRead": len(rows), "status": status}
    return rows, proof


def queue_summary(rows, purchases, complete):
    order_groups = defaultdict(list)
    source_ids = set()
    conflicts = 0
    for row in rows:
        if row["id"] in source_ids:
            conflicts += 1
            continue
        source_ids.add(row["id"])
        text = row["merchant"].replace("www.mmoexp.com", "")
        tokens = set(re.findall(r"[A-Za-z0-9_-]{3,100}", text))
        matches = tokens & purchases.keys()
        merchant = next(iter(matches)) if len(matches) == 1 else next(iter(tokens)) if len(tokens) == 1 else None
        order_groups[("merchant", merchant) if merchant else ("order", row["id"])].append(row)
    groups = defaultdict(Counter)
    one_merchant = sum(key[0] == "merchant" for key in order_groups)
    for key, parts in order_groups.items():
        platforms = {row["platform"] for row in parts}
        platform = next(iter(platforms)) if len(platforms) == 1 else "unknown"
        purchase = purchases.get(key[1]) if key[0] == "merchant" else None
        tier = ("atLeast1000" if float(purchase["purchase_k"]) >= 1000 else "under1000") if purchase and (
            purchase["platform"].upper() == platform) else "unknown"
        state = ("completed" if all(row["status"] == "已完成" for row in parts)
                 else "open" if any(row["status"] in ACTIVE for row in parts) else "canceled")
        issue = "problem" if any(row["had_issue"] for row in parts) else "smooth"
        groups[(platform, tier, issue)][state] += 1

    def summary(counts):
        orders = sum(counts.values())
        return {"orders": orders, "completed": counts["completed"], "open": counts["open"],
                "canceled": counts["canceled"], "completionRate": counts["completed"] / orders
                if complete and not conflicts and orders else None}

    aggregated = [{"game": "FC27", "platform": platform, "quantityBand": band, "deliveryStatus": issue, **summary(counts)}
                  for (platform, band, issue), counts in sorted(groups.items())]
    total = sum(groups.values(), Counter())
    orders_of_known_size = sum(row["orders"] for row in aggregated if row["quantityBand"] != "unknown")
    return {"rows": aggregated, "totals": summary(total), "coverage": {
        "uniqueNativeOrderIds": len(source_ids), "merchantOrdersResolved": one_merchant,
        "quantityLinked": orders_of_known_size, "duplicateNativeRows": conflicts}}


def collect_queue(start, end, purchases, publication, *, reader=None, deadline=None):
    from order_http import OrderHTTP
    page = reader if reader is not None else OrderHTTP()
    fields = {"start": start.isoformat() + " 00:00", "end": end.isoformat() + " 23:59:59"}
    proofs, rows = [], []
    deadline = deadline if deadline is not None else monotonic() + 100
    for state in QUEUE_FILTERS:
        for issue in (False, True):
            try:
                part, proof = queue_partition(page, fields, state, issue, deadline)
                rows.extend(part)
                proofs.append(proof)
            except (ValueError, OSError, RuntimeError) as exc:
                proofs.append({"stateFilter": state, "hadIssueFilter": issue,
                               "status": str(exc) if isinstance(exc, ValueError) else "order_shared_read_failed"})

    complete = len(proofs) == 6 and all(p["status"] == "complete" for p in proofs)
    result = queue_summary(rows, purchases, complete)
    result["coverage"].update(partitions=proofs, purchasedQuantityPublication=publication, timeZone="Asia/Shanghai")
    result.update(start=start.isoformat(), end=end.isoformat(), asOf=datetime.now(CN).isoformat(),
                  source="Order · FC27 主站 Game Coins 付款队列 × 已发布共享 ES 商品购买量",
                  reason="截至读取时点已完成／全部付款队列，分母含在途及已取消。按商户单去重；未核购买量留在未知档。",
                  status="complete" if complete and result["coverage"]["duplicateNativeRows"] == 0
                  and result["coverage"]["quantityLinked"] == result["totals"]["orders"] else "partial" if rows else "unavailable")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    if not args.start <= args.end < datetime.now(CN).date():
        parser.error("expected a closed date window")
    print(json.dumps(collect(args.start, args.end), ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
