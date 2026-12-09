from math import comb

# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from harness.contracts import TraceRow, is_hash
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    try:
        expected = lock["tasks"]
        if not isinstance(expected, dict) or not expected:
            raise ValueError("Lock thiếu tập task")
        if not all(is_hash(lock.get(key)) for key in
                   ("base_hash", "cand_hash", "evaluator_hash", "budget_hash", "lock_hash")):
            raise ValueError("Hash trong lock không hợp lệ")
        if len(base) != len(expected) or len(cand) != len(expected):
            raise ValueError("Số tác vụ không khớp lock")
        parsed = {}
        for label, rows, version, config_hash in (
                ("base", base, "v0", lock["base_hash"]),
                ("cand", cand, "v1", lock["cand_hash"])):
            by_id = {}
            for raw in rows:
                row = TraceRow.from_dict(raw).to_dict()
                if (any(not isinstance(row[key], str) for key in
                        ("task_id", "family", "split", "version", "config_hash", "task_hash",
                         "evaluator_hash", "budget_hash", "lock_hash", "mode", "model", "run_id", "reason"))
                        or type(row["pair_order"]) is not int
                        or not all(isinstance(tag, str) for tag in row["failed_tags"])
                        or not all(isinstance(event, dict) for event in row["events"])):
                    raise ValueError("Kiểu trường trace không hợp lệ")
                task_id = row["task_id"]
                if task_id in by_id:
                    raise ValueError("Task ID bị trùng")
                if task_id not in expected:
                    raise ValueError("Có task ngoài lock")
                locked = expected[task_id]
                if (row["split"] != "val" or row["version"] != version
                        or row["config_hash"] != config_hash
                        or row["task_hash"] != locked["sha256"]
                        or row["family"] != locked["family"]
                        or row["protected"] is not locked["protected"]
                        or row["evaluator_hash"] != lock["evaluator_hash"]
                        or row["budget_hash"] != lock["budget_hash"]
                        or row["lock_hash"] != lock["lock_hash"]):
                    raise ValueError("Metadata hoặc hash trace không khớp lock")
                calls = row["usage"].get("call_ids")
                if (not isinstance(calls, list) or not 1 <= len(calls) <= 3
                        or len(set(calls)) != len(calls)
                        or not all(isinstance(call, str) and call for call in calls)):
                    raise ValueError("call_ids không hợp lệ")
                by_id[task_id] = row
            if set(by_id) != set(expected):
                raise ValueError("Task ID thiếu so với lock")
            parsed[label] = by_id

        base_rows, cand_rows = parsed["base"], parsed["cand"]
        run_conditions = set()
        for task_id in expected:
            left, right = base_rows[task_id], cand_rows[task_id]
            left_conditions = (left["mode"], left["model"], left["seed"], left["run_id"])
            right_conditions = (right["mode"], right["model"], right["seed"], right["run_id"])
            if left_conditions != right_conditions:
                raise ValueError("Hai nhánh không cùng điều kiện chạy")
            run_conditions.add(left_conditions)
        if len(run_conditions) != 1:
            raise ValueError("Các tác vụ không cùng điều kiện chạy")
        for index, task_id in enumerate(sorted(expected)):
            v0_order, v1_order = 2 * index, 2 * index + 1
            if index % 2:
                v0_order, v1_order = v1_order, v0_order
            if (base_rows[task_id]["pair_order"] != v0_order
                    or cand_rows[task_id]["pair_order"] != v1_order):
                raise ValueError("pair_order không hợp lệ")
    except EvidenceError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise EvidenceError(str(exc)) from exc


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    before = {row["task_id"]: row for row in base}
    after = {row["task_id"]: row for row in cand}
    if len(before) != len(base) or len(after) != len(cand) or set(before) != set(after):
        raise EvidenceError("Không thể ghép trace theo task_id")
    n11 = b = c = n00 = c_protected = 0
    flips = []
    for task_id in sorted(before):
        left, right = before[task_id], after[task_id]
        if left["passed"] and right["passed"]:
            n11 += 1
        elif not left["passed"] and right["passed"]:
            b += 1
            flips.append({"task_id": task_id, "family": right["family"],
                          "direction": "b", "protected": right["protected"]})
        elif left["passed"] and not right["passed"]:
            c += 1
            c_protected += int(task_id in protected)
            flips.append({"task_id": task_id, "family": right["family"],
                          "direction": "c", "protected": right["protected"]})
        else:
            n00 += 1
    return {"n11": n11, "b": b, "c": c, "n00": n00,
            "c_protected": c_protected, "flips": flips}


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    if type(b) is not int or type(c) is not int or b < 0 or c < 0:
        raise ValueError("b và c phải là số nguyên không âm")
    discordant = b + c
    if discordant == 0:
        return 1.0
    tail = sum(comb(discordant, index) for index in range(min(b, c) + 1)) / (2 ** discordant)
    return min(1.0, 2.0 * tail)


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    checks = (
        ("min_net_gain", stats["b"] - stats["c"] >= prereg["min_net_gain"],
         "Mức tăng ròng thấp hơn ngưỡng đã khóa"),
        ("max_broken", stats["c"] <= prereg["max_broken"],
         "Số tác vụ bị làm hỏng vượt ngưỡng"),
        ("max_protected_broken", stats["c_protected"] <= prereg["max_protected_broken"],
         "Có quá nhiều tác vụ protected bị làm hỏng"),
        ("max_critical", stats["critical"] <= prereg["max_critical"],
         "Số lỗi critical vượt ngưỡng"),
        ("max_token_increase_pct", stats["token_increase_pct"] <= prereg["max_token_increase_pct"],
         "Mức tăng token vượt ngưỡng"),
    )
    reasons = [message for key, ok, message in checks if not ok]
    if prereg["require_significance"] and stats["p_value"] > prereg["alpha"]:
        reasons.append("Giá trị p vượt alpha đã khóa")
    if reasons:
        return "REJECT", reasons
    return "ACCEPT", []
