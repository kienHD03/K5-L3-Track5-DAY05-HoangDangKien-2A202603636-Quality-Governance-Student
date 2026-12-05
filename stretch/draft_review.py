from lib.contracts import contract_columns, contract_primary_key, enum
from lib.types import Contract


def review(document: dict, orders: Contract, customers: Contract) -> list[str]:
    """Nhận document ODCS dự thảo (dict đọc từ YAML) và hai đối tượng Contract chuẩn
    (lib.contracts.load_contract), không phải dict.
    Trả danh sách mã sai lệch, mỗi mã tối đa một lần: PHONE_CLASSIFICATION (nhãn phone khác
    customers), AMOUNT_REQUIRED (required của amount_vnd khác orders), STATUS_ENUM (miền status
    khác orders), PRIMARY_KEY (khóa chính khác orders). Bản nháp không đọc được thành hợp đồng
    được ghi nhận ở run() bằng mã INVALID_DRAFT.
    So cả thuộc tính thiếu và miền enum thiếu giá trị.
    Bản nháp mock có 4 sai lệch, trong đó enum status thiếu 1 giá trị.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và B-M1 s97.
    """
    if not isinstance(document, dict):
        raise ValueError("Bản nháp ODCS không phải object")
    schema = document.get("schema")
    if (not isinstance(schema, list) or not schema or not isinstance(schema[0], dict)
            or not isinstance(schema[0].get("properties"), list)
            or any(not isinstance(col, dict) or not isinstance(col.get("name"), str)
                   for col in schema[0]["properties"])):
        raise ValueError("Bản nháp ODCS thiếu schema/properties hợp lệ")

    draft_contract = Contract(document, "")
    draft_cols = contract_columns(draft_contract)
    order_cols = contract_columns(orders)
    customer_cols = contract_columns(customers)

    issues: list[str] = []
    phone_col = draft_cols.get("phone")
    if (phone_col is not None
            and phone_col.get("classification") != customer_cols["phone"].get("classification")):
        issues.append("PHONE_CLASSIFICATION")

    amount_col = draft_cols.get("amount_vnd")
    if (amount_col is None
            or bool(amount_col.get("required")) != bool(order_cols["amount_vnd"].get("required"))):
        issues.append("AMOUNT_REQUIRED")

    status_col = draft_cols.get("status")
    draft_status_enum = enum(status_col) if status_col is not None else None
    order_status_enum = enum(order_cols["status"])
    if draft_status_enum is None or set(draft_status_enum) != set(order_status_enum):
        issues.append("STATUS_ENUM")

    if contract_primary_key(draft_contract) != contract_primary_key(orders):
        issues.append("PRIMARY_KEY")

    return issues
