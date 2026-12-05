from datetime import datetime
from fractions import Fraction
import math


def _as_finite_number(value, name: str, *, allow_negative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} phải là số hữu hạn")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} không được âm")
    return float(value)


def _parse_aware_iso(value: str, name: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{name} phải là chuỗi ISO-8601")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError(f"{name} thiếu múi giờ")
    return dt


def volume_check(baseline: int, observed: int, minimum: float = 0.75) -> dict:
    """Nhận số hàng nền, số quan sát cùng cửa sổ và ngưỡng tối thiểu.
    Trả {"volume_ratio": float hoặc None, "action": "WARN" hoặc "PASS"}.
    Mẫu số 0 cho tỷ lệ None. Báo lỗi với số hàng âm hoặc ngưỡng ngoài đoạn từ 0 đến 1.
    260/1.000 = 0,26, thấp hơn 0,75 nên WARN.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58.
    """
    base = _as_finite_number(baseline, "baseline")
    obs = _as_finite_number(observed, "observed")
    min_ratio = _as_finite_number(minimum, "minimum")
    if not (0.0 <= min_ratio <= 1.0):
        raise ValueError("minimum phải nằm trong [0, 1]")
    if base == 0:
        return {"volume_ratio": None, "action": "PASS"}
    ratio = obs / base
    return {"volume_ratio": ratio, "action": "WARN" if ratio < min_ratio else "PASS"}


def freshness_check(checked_at: str, latest_published_at: str, max_minutes: float = 15) -> dict:
    """Nhận thời điểm kiểm và mốc công bố mới nhất dạng ISO-8601 có múi giờ (chấp nhận hậu tố Z).
    Trả {"age_minutes": float, "action": "WARN" hoặc "PASS"}.
    WARN khi tuổi dữ liệu lớn hơn ngưỡng; đúng bằng ngưỡng vẫn PASS.
    Báo lỗi khi thiếu múi giờ, khi mốc công bố nằm sau thời điểm kiểm, hoặc ngưỡng không dương hay không hữu hạn.
    Kiểm 08:20, mốc mới nhất 08:01 cho 19 phút, lớn hơn 15 nên WARN.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58.
    """
    limit = _as_finite_number(max_minutes, "max_minutes")
    if limit <= 0:
        raise ValueError("max_minutes phải lớn hơn 0")
    t_checked = _parse_aware_iso(checked_at, "checked_at")
    t_latest = _parse_aware_iso(latest_published_at, "latest_published_at")
    age_minutes = (t_checked - t_latest).total_seconds() / 60.0
    if age_minutes < 0:
        raise ValueError("latest_published_at nằm sau checked_at")
    return {
        "age_minutes": round(age_minutes, 6),
        "action": "WARN" if age_minutes > limit else "PASS",
    }


def baseline_band(history: list, observed, sensitivity: float = 3, direction: str = "drop") -> dict:
    """Nhận lịch sử cùng khung giờ, giá trị quan sát, hệ số nhạy và hướng theo dõi.
    Kỳ vọng là trung bình lịch sử, độ lệch chuẩn mẫu (n−1), dải là kỳ vọng ± sensitivity·std.
    Trả {"expected", "lower", "upper", "z_score", "action"} với các số làm tròn 2 chữ số.
    direction nhận "drop", "spike" hoặc "both"; WARN khi quan sát ra ngoài dải về phía theo dõi.
    Độ lệch chuẩn 0 cho z_score None và vẫn WARN nếu quan sát khác kỳ vọng theo hướng theo dõi.
    Báo lỗi khi lịch sử dưới 2 điểm, có giá trị âm, không phải số hoặc không hữu hạn (NaN, vô cực),
    sensitivity ≤ 0 hoặc không hữu hạn, direction lạ.
    Lịch sử 940, 984, 1.020 cho dải 861,13–1.101,53; hôm nay 260 nên z ≈ −18,0 và WARN.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58.
    """
    if direction not in {"drop", "spike", "both"}:
        raise ValueError("direction phải là drop, spike hoặc both")
    sens = _as_finite_number(sensitivity, "sensitivity")
    if sens <= 0:
        raise ValueError("sensitivity phải lớn hơn 0")
    if not isinstance(history, list) or len(history) < 2:
        raise ValueError("history cần ít nhất 2 điểm")
    vals = [_as_finite_number(v, "history") for v in history]
    obs = _as_finite_number(observed, "observed")

    mean = sum(vals) / len(vals)
    variance = sum((v - mean) ** 2 for v in vals) / (len(vals) - 1)
    std = math.sqrt(variance)
    lower = mean - sens * std
    upper = mean + sens * std
    if std == 0:
        z_score = None
        is_drop = obs < mean
        is_spike = obs > mean
    else:
        z_score = round((obs - mean) / std, 2)
        is_drop = obs < lower
        is_spike = obs > upper
    warn = is_drop if direction == "drop" else is_spike if direction == "spike" else (is_drop or is_spike)
    return {
        "expected": round(mean, 2),
        "lower": round(lower, 2),
        "upper": round(upper, 2),
        "z_score": z_score,
        "action": "WARN" if warn else "PASS",
    }


def distribution_check(history: list, observed: dict, value: str = "paid", sensitivity: float = 3) -> dict:
    """Nhận lịch sử số hàng theo trạng thái của từng lô (kết quả GROUP BY status) và lô quan sát.
    Tính tỷ trọng của trạng thái value trong mỗi lô rồi so bằng baseline_band(direction="both").
    Trả {"share", "expected", "lower", "upper", "z_score", "action"}.
    Báo lỗi khi một lô có tổng 0, khi số hàng âm hoặc không phải số.
    Ba lô trước có paid 22 %, 23 %, 21 %; lô thứ tư còn 4 % nên WARN.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58.
    """
    def _share(batch: dict) -> float:
        if not isinstance(batch, dict):
            raise ValueError("Mỗi lô phải là dict")
        total = 0.0
        for count in batch.values():
            total += _as_finite_number(count, "count")
        if total <= 0:
            raise ValueError("Tổng số hàng của lô phải dương")
        target_count = _as_finite_number(batch.get(value, 0), "value")
        return target_count / total

    if not isinstance(history, list):
        raise ValueError("history phải là list")
    hist_shares = [_share(batch) for batch in history]
    obs_share = _share(observed)
    band = baseline_band(hist_shares, obs_share, sensitivity=sensitivity, direction="both")
    return {"share": round(obs_share, 4)} | band


def slo_check(good: int, total: int, target: float = 0.99) -> dict:
    """Nhận số lượt tốt, tổng số lượt và mục tiêu SLO trong khoảng (0, 1).
    Trả {"sli": float hoặc None, "budget_remaining": float hoặc None, "action": "PASS" hoặc "WARN"}.
    budget_remaining = 1 − bad/((1 − target)·total), có thể âm. Tổng 0 cho None và PASS.
    So tại đúng biên bằng Fraction. Báo lỗi khi good > total, khi số âm, khi target ngoài (0, 1).
    199/200 = 0,995 ≥ 0,99 nên PASS với budget_remaining 0,5.

    Khi bị kẹt, xem docs/PSEUDOCODE.md và Ch5 s45–s58.
    """
    if isinstance(good, bool) or isinstance(total, bool) or not isinstance(good, int) or not isinstance(total, int):
        raise ValueError("good và total phải là số nguyên")
    if good < 0 or total < 0 or good > total:
        raise ValueError("good và total không hợp lệ")
    tgt = _as_finite_number(target, "target")
    if not (0.0 < tgt < 1.0):
        raise ValueError("target phải nằm trong (0, 1)")
    if total == 0:
        return {"sli": None, "budget_remaining": None, "action": "PASS"}
    sli_f = Fraction(good, total)
    target_f = Fraction(str(tgt))
    bad = total - good
    budget_f = Fraction(1) - Fraction(bad) / ((Fraction(1) - target_f) * total)
    action = "PASS" if sli_f >= target_f else "WARN"
    return {
        "sli": float(sli_f),
        "budget_remaining": float(budget_f),
        "action": action,
    }
