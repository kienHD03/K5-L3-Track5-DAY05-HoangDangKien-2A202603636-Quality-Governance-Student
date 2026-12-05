import argparse
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.contracts import load_contract
from lib.io import canonical, read_jsonl, write_json, write_text
from lib.llm import draft
from lib.paths import CONTRACTS, DATA, RESULTS
from stretch.draft_review import review

_FENCE_RE = re.compile(r"\A\s*```(?:ya?ml)?\s*\n(.*?)\n```\s*\Z", re.DOTALL | re.IGNORECASE)
_SAFE_FIELDS = ("order_id", "customer_id", "status", "amount_vnd", "currency")


def _strip_fence(text: str) -> str:
    match = _FENCE_RE.match(text.strip())
    return match.group(1) if match else text


def run(out):
    """Nhận thư mục results cần ghi bản nháp, đối chiếu và usage.
    Trả danh sách vấn đề từ bản nháp so với hợp đồng chuẩn.
    Xử lý YAML sai hoặc YAML bọc trong code fence. Mặc định mock.
    Mẫu tối đa 50 lần nhận cho bản nháp mock có 4 sai lệch.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và B-M1 s97.
    """
    out = Path(out)
    raw_rows = read_jsonl(DATA / "integration/order_events.jsonl")[:50]
    sample = [
        {k: row["after"].get(k) for k in _SAFE_FIELDS}
        for row in raw_rows
        if isinstance(row, dict) and isinstance(row.get("after"), dict)
    ]
    messages = [
        {
            "role": "system",
            "content": (
                "Draft an ODCS v3.2.0 YAML DataContract for the orders table with "
                "apiVersion, kind, id, version, and schema[0].properties."
            ),
        },
        {
            "role": "user",
            "content": f"Infer an ODCS v3.2.0 YAML contract from these filtered samples:\n{canonical(sample)}",
        },
    ]
    raw_reply = draft(messages, out)
    cleaned = _strip_fence(raw_reply)
    write_text(out / "stretch/draft.odcs.yaml", cleaned if cleaned.endswith("\n") else cleaned + "\n")

    orders = load_contract(CONTRACTS / "orders.odcs.yaml")
    customers = load_contract(CONTRACTS / "customers.odcs.yaml")
    try:
        document = yaml.safe_load(cleaned)
        issues = review(document, orders, customers)
    except (yaml.YAMLError, ValueError):
        issues = ["INVALID_DRAFT"]

    write_json(out / "stretch/draft_review.json", {
        "issues": issues,
        "sample_count": len(sample),
        "draft_file": "stretch/draft.odcs.yaml",
    })
    return issues


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="So bản nháp ODCS với hợp đồng chuẩn")
    parser.add_argument("--out", type=Path, default=RESULTS)
    print("\n".join(run(parser.parse_args().out)))
