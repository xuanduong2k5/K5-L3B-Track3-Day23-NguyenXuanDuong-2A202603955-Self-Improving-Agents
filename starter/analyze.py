from dataclasses import dataclass
import json


class SplitError(ValueError):
    pass


@dataclass
class Cluster:
    key: str
    task_ids: list[str]
    evidence: list[dict]
    hypothesis: str = ""
    split: str = "dev"


def load_dev_trace(path: str) -> list[dict]:
    """Đọc tệp UTF-8 JSONL tại path, trả danh sách object theo thứ tự tệp.

    Bỏ dòng trắng, tệp rỗng cho danh sách rỗng. Một dòng thiếu split hoặc
    có split khác dev làm hỏng cả lượt đọc và gây SplitError. Tệp thiếu gây
    OSError, JSON lỗi gây ValueError. Ví dụ 2 dòng dev và 1 dòng trắng cho 2 row.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Tác vụ và trace.
    """
    rows = []
    with open(path, encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or row.get("split") != "dev":
                raise SplitError("Trace chỉ được chứa tác vụ dev")
            rows.append(row)
    return rows


def cluster_failures(rows: list[dict], min_size: int = 3) -> list[Cluster]:
    """Nhận trace dev và kích thước cụm tối thiểu, trả các Cluster tất định.

    Cụm dùng khóa family:tag đầu tiên, chỉ gồm tác vụ trượt, tính task_id
    duy nhất. Evidence lưu tối thiểu 2 event test_result thật dưới dạng
    {task_id, split, event}. hypothesis ban đầu rỗng. Loại cụm nhỏ hoặc
    thiếu evidence. Từ chối split khác dev bằng SplitError và min_size < 1
    bằng ValueError. Ví dụ 3 tác vụ cùng họ và tag đủ evidence tạo 1 cụm
    với min_size=3, còn 2 tác vụ tạo 0 cụm.

    Xem docs/GUIDE.md § CP1, docs/CONTRACTS.md § Hàm học viên.
    """
    if type(min_size) is not int or min_size < 1:
        raise ValueError("min_size phải là số nguyên dương")

    grouped = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("split") != "dev":
            raise SplitError("Trace chỉ được chứa tác vụ dev")
        if row.get("passed") is not False:
            continue
        tags = row.get("failed_tags")
        if not isinstance(tags, list) or not tags:
            continue
        task_id = row.get("task_id")
        family = row.get("family")
        if not isinstance(task_id, str) or not task_id or not isinstance(family, str) or not family:
            continue
        key = f"{family}:{tags[0]}"
        bucket = grouped.setdefault(key, {"task_ids": [], "evidence": []})
        if task_id not in bucket["task_ids"]:
            bucket["task_ids"].append(task_id)
        events = row.get("events", [])
        if isinstance(events, list):
            for event in events:
                if not isinstance(event, dict) or event.get("type") != "test_result":
                    continue
                bucket["evidence"].append({"task_id": task_id, "split": "dev", "event": event})

    clusters = []
    for key, data in grouped.items():
        if len(data["task_ids"]) < min_size or len(data["evidence"]) < 2:
            continue
        clusters.append(Cluster(key=key, task_ids=data["task_ids"], evidence=data["evidence"]))
    return clusters
