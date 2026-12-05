"""S11: lineage cấp orchestrator. Mô phỏng sự kiện mà provider OpenLineage của Airflow 3 phát ra.

Một DAG run có job tên dag_id, jobType DAG. Mỗi task có job tên "{dag_id}.{task_id}", jobType TASK,
và facet parent trỏ về DAG run (root cũng là DAG run). Nhờ đó Marquez/DataHub nối task với DAG.
Hằng số và hàm kiểm nằm ở stretch/ol_facets.py; runId dùng lib.clock.run_id(batch, job).
"""
from collections import defaultdict
from datetime import timedelta

from lib.clock import parse_utc, run_id
from lib.runevent import to_wire
from lib.types import RunContext
from stretch.ol_facets import JOB_TYPE_SCHEMA, NAMESPACE, PARENT_SCHEMA, PRODUCER


def _job_type_facet(kind: str) -> dict:
    return {
        "_producer": PRODUCER,
        "_schemaURL": JOB_TYPE_SCHEMA,
        "processingType": "BATCH",
        "integration": "AIRFLOW",
        "jobType": kind,
    }


def _dataset_entries(names: list[str]) -> list[dict]:
    return [{"namespace": NAMESPACE, "name": name, "facets": {}} for name in names]


def dag_run_events(dag_id: str, logical_date: str, tasks: list, failed_task: str | None = None) -> list:
    """Nhận dag_id, logical_date UTC dạng "...Z", danh sách task theo thứ tự chạy
    [{"task_id", "inputs": [tên dataset], "outputs": [tên dataset]}] và task lỗi (nếu có).
    Trả danh sách RunEvent 2-0-2 theo thứ tự thời gian:
    DAG START, rồi mỗi task START và COMPLETE (task lỗi phát FAIL, các task sau không chạy),
    cuối cùng DAG COMPLETE hoặc FAIL.

    Quy ước:
    - batch = "{dag_id}/{logical_date}"; runId = run_id(batch, tên job).
    - eventTime = logical_date + i giây, i là chỉ số sự kiện trong danh sách (0, 1, 2, ...).
    - job.facets.jobType: processingType "BATCH", integration "AIRFLOW", jobType "DAG" hoặc "TASK".
    - Sự kiện task có run.facets.parent: run.runId và job của DAG, root cũng trỏ về DAG run.
    - Dataset dùng namespace NAMESPACE, facets rỗng. Sự kiện DAG không có inputs/outputs.
    Mọi facet có _producer = PRODUCER và _schemaURL đúng phiên bản. validate_full phải qua.

    Khi bị kẹt, xem docs/STRETCH.md mục S11 và tài liệu Airflow OpenLineage "Job hierarchy".
    """
    base_time = parse_utc(logical_date)
    batch = f"{dag_id}/{logical_date}"
    dag_rid = run_id(batch, dag_id)
    parent_facet = {
        "_producer": PRODUCER,
        "_schemaURL": PARENT_SCHEMA,
        "run": {"runId": dag_rid},
        "job": {"namespace": NAMESPACE, "name": dag_id},
        "root": {
            "run": {"runId": dag_rid},
            "job": {"namespace": NAMESPACE, "name": dag_id},
        },
    }

    events: list[dict] = []

    def emit(rid: str, job_name: str, event_type: str, kind: str,
             inputs: list[dict], outputs: list[dict], *, with_parent: bool) -> None:
        ev_time = base_time + timedelta(seconds=len(events))
        event = to_wire(RunContext(rid, job_name, ev_time), event_type, inputs, outputs)
        event["job"]["facets"]["jobType"] = _job_type_facet(kind)
        if with_parent:
            event["run"]["facets"]["parent"] = parent_facet
        events.append(event)

    emit(dag_rid, dag_id, "START", "DAG", [], [], with_parent=False)
    dag_failed = False
    for task in tasks:
        task_id = task["task_id"]
        job_name = f"{dag_id}.{task_id}"
        task_rid = run_id(batch, job_name)
        in_ds = _dataset_entries(task.get("inputs", []))
        out_ds = _dataset_entries(task.get("outputs", []))
        emit(task_rid, job_name, "START", "TASK", in_ds, [], with_parent=True)
        if failed_task is not None and task_id == failed_task:
            emit(task_rid, job_name, "FAIL", "TASK", in_ds, [], with_parent=True)
            dag_failed = True
            break
        emit(task_rid, job_name, "COMPLETE", "TASK", in_ds, out_ds, with_parent=True)

    emit(dag_rid, dag_id, "FAIL" if dag_failed else "COMPLETE", "DAG", [], [], with_parent=False)
    return events


def derive_task_graph(events: list) -> list:
    """Nhận danh sách sự kiện do dag_run_events tạo.
    Chỉ xét sự kiện COMPLETE của task (có facet parent). Một cạnh nối task A → task B khi một output
    của A là input của B và cả hai cùng DAG run. Trả [{"upstream", "downstream", "dataset"}]
    với upstream/downstream là tên job, sắp theo (upstream, downstream, dataset).
    """
    by_parent: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        if event.get("eventType") != "COMPLETE":
            continue
        parent = event.get("run", {}).get("facets", {}).get("parent")
        if not parent:
            continue
        by_parent[parent["run"]["runId"]].append(event)

    edges: set[tuple[str, str, str]] = set()
    for task_events in by_parent.values():
        producers: dict[tuple[str, str], set[str]] = defaultdict(set)
        consumers: dict[tuple[str, str], set[str]] = defaultdict(set)
        for event in task_events:
            job_name = event["job"]["name"]
            for ds in event.get("outputs", []):
                producers[(ds["namespace"], ds["name"])].add(job_name)
            for ds in event.get("inputs", []):
                consumers[(ds["namespace"], ds["name"])].add(job_name)
        for (ns, ds_name), upstreams in producers.items():
            for upstream in upstreams:
                for downstream in consumers.get((ns, ds_name), ()):
                    if upstream != downstream:
                        edges.add((upstream, downstream, ds_name))

    return [
        {"upstream": upstream, "downstream": downstream, "dataset": ds_name}
        for upstream, downstream, ds_name in sorted(edges)
    ]
