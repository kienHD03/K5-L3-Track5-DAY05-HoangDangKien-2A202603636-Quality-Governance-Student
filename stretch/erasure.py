from collections import defaultdict, deque

from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.clock import parse_utc


def erasure_plan(assets, source, *, effective_date):
    """Nhận tài sản, ID nguồn và thời điểm áp dụng UTC.
    Trả {"actions": [...], "audit": [...]} theo thứ tự duyệt theo chiều rộng từ source
    (tài sản con xếp theo ID). Mỗi phần tử có asset_id, action (delete, retain_legal_hold,
    escalate), reason_code, effective_date, owner. Bỏ tài sản có contains_customer_id = false.
    Thiếu owner thì escalate, xét trước legal hold. audit lặp lại actions, thêm trường event.
    Xét legal hold, thiếu owner và chu trình lineage.
    Một nguồn và 2 dẫn xuất đủ điều kiện có thể sinh 3 mục kế hoạch.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch7 s73 và s75–s77.
    """
    parse_utc(effective_date)
    by_id = {asset["id"]: asset for asset in assets}
    children: dict[str, list[str]] = defaultdict(list)
    for asset in assets:
        for parent_id in asset.get("parent_ids", []):
            children[parent_id].append(asset["id"])

    actions: list[dict] = []
    audit: list[dict] = []
    visited = {source}
    queue = deque([source])
    while queue:
        asset_id = queue.popleft()
        for child_id in sorted(children[asset_id]):
            if child_id not in visited:
                visited.add(child_id)
                queue.append(child_id)
        asset = by_id.get(asset_id)
        if asset is None or asset.get("contains_customer_id", True) is False:
            continue
        owner = asset.get("owner")
        if not owner:
            action, reason_code = "escalate", "MISSING_OWNER"
        elif asset.get("legal_hold"):
            action, reason_code = "retain_legal_hold", "LEGAL_HOLD"
        else:
            action, reason_code = "delete", "CUSTOMER_ERASURE"
        entry = {
            "asset_id": asset_id,
            "action": action,
            "reason_code": reason_code,
            "effective_date": effective_date,
            "owner": owner,
        }
        actions.append(entry)
        audit.append(entry | {"event": "ERASURE_PLAN"})
    return {"actions": actions, "audit": audit}


if __name__ == "__main__":
    import argparse
    from lib.io import read_json, write_json
    from lib.paths import FIXTURES, RESULTS

    parser = argparse.ArgumentParser(description="Lập kế hoạch xóa dữ liệu theo lineage")
    parser.add_argument("--graph", type=Path, default=FIXTURES / "s8/asset_graph.json")
    parser.add_argument("--out", type=Path, default=RESULTS / "stretch/erasure_plan.json")
    args = parser.parse_args()
    graph = read_json(args.graph)
    write_json(args.out, erasure_plan(graph["assets"], graph["source"],
                                    effective_date=graph["effective_date"]))
