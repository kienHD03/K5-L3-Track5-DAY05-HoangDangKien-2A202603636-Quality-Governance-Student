from collections import defaultdict

from lib.clock import parse_utc


def check_training(rows):
    """Nhận các hàng kèm order_id, feature_id, split và hai mốc UTC.
    Trả {"decision": "HOLD" hoặc "PASS", "future_features": [feature_id, đã sắp xếp],
    "overlap_orders": [order_id, đã sắp xếp]}.
    Feature đúng mốc dự báo được chấp nhận. Một đơn có thể có nhiều hàng trong cùng split.
    Một đơn xuất hiện ở 2 split dẫn đến HOLD.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch8 s83–s92.
    """
    future_features: set[str] = set()
    splits_by_order: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if parse_utc(row["available_at"]) > parse_utc(row["prediction_at"]):
            future_features.add(row["feature_id"])
        splits_by_order[row["order_id"]].add(row["split"])
    future_sorted = sorted(future_features)
    overlap_sorted = sorted(oid for oid, splits in splits_by_order.items() if len(splits) > 1)
    decision = "HOLD" if (future_sorted or overlap_sorted) else "PASS"
    return {
        "decision": decision,
        "future_features": future_sorted,
        "overlap_orders": overlap_sorted,
    }
