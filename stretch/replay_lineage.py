import argparse
import os
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.io import canonical, read_jsonl, write_json
from lib.paths import RESULTS
from lib.runevent import NAMESPACE, validate


def replay(events, url, out):
    """Nhận đường dẫn JSONL, địa chỉ API và tệp JSON kết quả.
    Trả danh sách mã HTTP đã nhận (theo thứ tự event) và ghi kèm danh sách job vào tệp out.
    Xác thực schema mỗi event trước khi gửi. Phân biệt lỗi HTTP với mã 200 hoặc 201.
    Ca full gửi 8 event. Run A nhận 8 mã HTTP 201.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch7 s75–s82.
    """
    rows = read_jsonl(Path(events))
    codes: list[int] = []
    for event in rows:
        validate(event)
        req = Request(
            url,
            data=canonical(event).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urlopen(req, timeout=15) as resp:
            code = int(resp.status)
            if code not in (200, 201):
                raise RuntimeError(f"Marquez trả mã HTTP không mong đợi: {code}")
            codes.append(code)
    parsed = urlsplit(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    jobs_url = f"{base}/api/v1/namespaces/{quote(NAMESPACE, safe='')}/jobs"
    with urlopen(jobs_url, timeout=15) as resp:
        jobs_payload = json.loads(resp.read().decode("utf-8"))
    write_json(Path(out), {"status_codes": codes, "jobs": jobs_payload.get("jobs", jobs_payload)})
    return codes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phát lại RunEvent vào Marquez")
    parser.add_argument("--events", type=Path, default=RESULTS / "lineage/full/events.jsonl")
    port = int(os.environ.get("LAB_PORT_BASE", 29200)) + 1
    parser.add_argument("--url", default=f"http://127.0.0.1:{port}/api/v1/lineage")
    parser.add_argument("--out", type=Path, default=RESULTS / "stretch/marquez_jobs.json")
    args = parser.parse_args()
    replay(args.events, args.url, args.out)
