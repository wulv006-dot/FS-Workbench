"""Read historical delivery timings and paid-queue outcomes using existing 187 sources."""
import argparse
from datetime import date
import json
from time import monotonic
import sys

from fulfillment import collect, collect_queue


def purchase_projection(scope):
    sys.path.insert(0, "/opt/fs-hermes-fc")
    from shared_es_facts import latest_publication, read

    publication = (latest_publication() or {}).get("publication_id")
    if not publication:
        return {}, None
    result = read(scope, publication_id=publication)
    known = {}
    for row in result.get("rows", []):
        coin = row.get("fc27_coins") or {}
        if not coin.get("purchase_k") or str(row["site_id"]) != "266" or not coin.get("platform"):
            continue
        identity = str(row["order_no"])
        if identity in known:
            raise ValueError("duplicate_es_order_identity")
        known[identity] = {"purchase_k": str(coin["purchase_k"]), "platform": coin["platform"]}
    return known, publication


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("start", "end"):
        parser.add_argument("--" + field, required=True, type=date.fromisoformat)
    args = parser.parse_args()
    if not args.start <= args.end:
        parser.error("expected a closed date window")
    start, end = args.start.isoformat(), args.end.isoformat()
    scope = {"start": start, "end": end, "site_id": "266", "gid": "1327"}
    known, publication = purchase_projection(scope)
    from order_http import OrderHTTP
    reader = OrderHTTP()
    deadline = monotonic() + 110
    data = collect(args.start, args.end, reader=reader, deadline=deadline - 60)
    data["completion"] = collect_queue(args.start, args.end, known, publication, reader=reader, deadline=deadline)
    if (data["start"], data["end"]) != (start, end):
        raise ValueError("invalid_order_fulfillment_period")
    print(json.dumps(data, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
