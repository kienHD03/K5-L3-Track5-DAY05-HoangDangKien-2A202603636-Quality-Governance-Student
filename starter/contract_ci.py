from typing import Literal

from lib.contracts import (contract_columns, contract_primary_key, enum, fixture_valid, logical_type,
                           migration_matches, valid_contract, version)
from lib.types import Approval, Change, CiResult, Contract, Migration, Ownership


def classify_changes(base: Contract, proposed: Contract) -> list[Change]:
    """Nhận hợp đồng ODCS base và candidate đã đọc.
    Trả danh sách Change có trường, dạng thay đổi và mức tương thích.
    Đổi tên được biểu diễn bằng hai thay đổi. Xét cả enum, khóa chính và mô tả.
    Đổi status thành order_status từ 1.4.0 lên 1.5.0 tạo 2 thay đổi phá tương thích.
    kind thuộc REMOVE, ADD, TYPE, REQUIRED, ENUM, DESCRIPTION, CLASSIFICATION, PRIMARY_KEY.
    classification là BREAKING hoặc COMPATIBLE theo docs/CONTRACT_RULES.md.
    Phần cột mất và cột thêm đã cấp sẵn. Cần bổ sung cột chung và khóa chính.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s32–s44, Ch6 s59–s66 và s95.
    """
    old, new = contract_columns(base), contract_columns(proposed)
    changes: list[Change] = []
    for field in sorted(old.keys() - new.keys()):
        changes.append(Change(field, "REMOVE", "BREAKING", old[field]))
    for field in sorted(new.keys() - old.keys()):
        classification = "BREAKING" if new[field].get("required") else "COMPATIBLE"
        changes.append(Change(field, "ADD", classification, after=new[field]))
    for field in sorted(old.keys() & new.keys()):
        before_col, after_col = old[field], new[field]
        old_type, new_type = logical_type(before_col), logical_type(after_col)
        if old_type != new_type:
            classification = "COMPATIBLE" if (old_type, new_type) == ("int", "bigint") else "BREAKING"
            changes.append(Change(field, "TYPE", classification, old_type, new_type))
        old_req, new_req = bool(before_col.get("required")), bool(after_col.get("required"))
        if old_req != new_req:
            classification = "BREAKING" if new_req else "COMPATIBLE"
            changes.append(Change(field, "REQUIRED", classification, old_req, new_req))
        old_enum, new_enum = enum(before_col), enum(after_col)
        if old_enum != new_enum:
            if old_enum is None and new_enum is not None:
                changes.append(Change(field, "ENUM", "BREAKING", old_enum, new_enum))
            elif old_enum is not None and new_enum is None:
                changes.append(Change(field, "ENUM", "COMPATIBLE", old_enum, new_enum))
            elif set(old_enum) != set(new_enum):
                classification = "COMPATIBLE" if set(old_enum) <= set(new_enum) else "BREAKING"
                changes.append(Change(field, "ENUM", classification, old_enum, new_enum))
        old_cls, new_cls = before_col.get("classification"), after_col.get("classification")
        if old_cls != new_cls:
            changes.append(Change(field, "CLASSIFICATION", "COMPATIBLE", old_cls, new_cls))
        old_desc, new_desc = before_col.get("description"), after_col.get("description")
        if old_desc != new_desc:
            changes.append(Change(field, "DESCRIPTION", "COMPATIBLE", old_desc, new_desc))
    old_pk, new_pk = contract_primary_key(base), contract_primary_key(proposed)
    if old_pk != new_pk:
        changes.append(Change("primary_key", "PRIMARY_KEY", "BREAKING", old_pk, new_pk))
    return changes


def required_bump(changes: list[Change]) -> Literal["major", "minor", "patch"]:
    """Nhận danh sách Change từ phép so hợp đồng.
    Trả major, minor hoặc patch tối thiểu theo thay đổi nghiêm trọng nhất.
    Danh sách rỗng có mức tối thiểu patch.
    Thêm 1 cột optional và sửa 1 mô tả yêu cầu minor, ví dụ 1.4.0 lên 1.5.0.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s32–s44, Ch6 s59–s66 và s95.
    """
    if any(change.classification == "BREAKING" for change in changes):
        return "major"
    if any(change.kind in {"ADD", "TYPE", "REQUIRED", "ENUM", "CLASSIFICATION"} for change in changes):
        return "minor"
    return "patch"


def contract_gate(base: Contract, proposed: Contract, migration: Migration | None,
                  trusted_approvals: list[Approval], ownership: Ownership,
                  rows: list[dict[str, object]]) -> CiResult:
    """Nhận base, candidate, migration tùy chọn, registry phê duyệt tin cậy, ownership và các hàng fixture.
    Trả CiResult(decision, reason, fixture_check, changes). decision là PASS hoặc BLOCK.
    reason theo bảng "Thứ tự quyết định" trong docs/CONTRACT_RULES.md. Hai reason khi PASS là
    COMPATIBLE_CHANGE (không tăng major) và MIGRATION_VERIFIED (tăng major).
    fixture_check là SKIPPED khi chưa chạy fixture, PASS hoặc FAIL khi đã chạy.
    version(contract) trả bộ số (major, minor, patch). migration_matches và fixture_valid
    được cấp sẵn trong lib/contracts.py.
    Kiểm hình dạng và phiên bản trước khi kiểm phê duyệt, migration và fixture. Fixture rỗng không xác nhận migration.
    Đổi cột ở 1.5.0 bị BLOCK. Candidate 2.0.0 cần đủ phê duyệt khớp digest và fixture đạt.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch4 s32–s44, Ch6 s59–s66 và s95.
    """
    if (not valid_contract(base) or not valid_contract(proposed)
            or base.document["id"] != proposed.document["id"]):
        return CiResult("BLOCK", "INVALID_CONTRACT")
    changes = classify_changes(base, proposed)
    bump = required_bump(changes)
    old_ver, new_ver = version(base), version(proposed)
    major_increased = new_ver[0] > old_ver[0]
    if bump == "major" and not major_increased:
        return CiResult("BLOCK", "BREAKING_REQUIRES_MAJOR", "SKIPPED", changes)
    minor_ok = major_increased or (new_ver[0] == old_ver[0] and new_ver[1] > old_ver[1])
    patch_ok = new_ver > old_ver
    sufficient = {"major": major_increased, "minor": minor_ok, "patch": patch_ok}[bump]
    if not sufficient:
        return CiResult("BLOCK", "VERSION_BUMP_TOO_SMALL", "SKIPPED", changes)
    if major_increased:
        proposed_version = proposed.document["version"]
        approved = {
            approval.consumer_id
            for approval in trusted_approvals
            if approval.to_version == proposed_version and approval.candidate_sha256 == proposed.sha256
        }
        if not (ownership.required_consumers <= approved):
            return CiResult("BLOCK", "MISSING_CONSUMER_APPROVAL", "SKIPPED", changes)
        if not migration_matches(base, proposed, migration):
            return CiResult("BLOCK", "MIGRATION_MISMATCH", "SKIPPED", changes)
    if not fixture_valid(proposed, rows, migration if major_increased else None):
        return CiResult("BLOCK", "FIXTURE_FAILED", "FAIL", changes)
    reason = "MIGRATION_VERIFIED" if major_increased else "COMPATIBLE_CHANGE"
    return CiResult("PASS", reason, "PASS", changes)
