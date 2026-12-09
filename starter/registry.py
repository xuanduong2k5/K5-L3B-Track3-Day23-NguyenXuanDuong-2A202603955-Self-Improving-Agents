from pathlib import Path
import shutil
import tempfile

from harness.contracts import atomic_text, file_hash, read_json, tree_hash, write_json
# Giữ nguyên tên smoke ở mức module: test thay hàm này bằng bản giả.
# Cho sẵn thêm: harness.registry_ops.snapshot(registry_dir, version) kiểm schema
# state, checksum memory và manifest <version>.sha256.json; harness.contracts có
# file_hash, tree_hash, write_json, atomic_text; tools.lock có verify.
from harness.registry_ops import ReleaseBlocked, smoke, smoke_label, snapshot


def release(version: str, gate_report: Path, lock: Path, approve: bool) -> dict:
    """Nhận phiên bản v1, đường dẫn biên bản gate, lock và phê duyệt tường minh.

    lock là <workspace>/results/lock.json, vì vậy workspace = lock.parent.parent
    và registry = workspace/"versions". Trình tự:

    1. Chặn khi approve khác True hoặc version khác "v1".
    2. tools.lock.verify(workspace, lock) xác minh ứng viên và PREREG còn khớp.
    3. Biên bản gate phải ACCEPT, exit_code 0, lock_hash bằng file_hash(lock),
       cand_hash và prereg_hash khớp lock.
    4. Chép candidates/<tên trong lock> sang thư mục tạm, ghi lại
       state.json.memory_sha256 = file_hash(memory.jsonl).
    5. smoke(thư mục tạm, workspace) trả {"passed": 3, "total": 3} mới đi tiếp.
    6. Tạo versions/v1 (đã có mà tree_hash khác thì chặn), ghi
       versions/v1.sha256.json = {"snapshot_hash": ...}, rồi atomic_text ACTIVE.

    Trả {"active": "v1", "smoke": "3/3", "snapshot_hash": ...}; smoke là chuỗi
    do smoke_label tạo. Mọi điều kiện không đạt ném ReleaseBlocked và giữ
    ACTIVE. Ví dụ smoke 2/3 chặn phát hành v1.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    if approve is not True or version != "v1":
        raise ReleaseBlocked("Cần phê duyệt tường minh và phiên bản v1")
    lock = Path(lock)
    gate_report = Path(gate_report)
    workspace = lock.parent.parent
    registry_dir = workspace / "versions"
    temporary = None
    try:
        from tools.lock import verify

        locked = verify(workspace, lock)
        report = read_json(gate_report)
        if (report.get("decision") != "ACCEPT" or report.get("exit_code") != 0
                or report.get("lock_hash") != file_hash(lock)
                or report.get("cand_hash") != locked["cand_hash"]
                or report.get("prereg_hash") != locked["prereg_hash"]):
            raise ReleaseBlocked("Biên bản gate không khớp lock hoặc không ACCEPT")
        source = workspace / "candidates" / locked["candidate"]
        if source.is_symlink() or not source.is_dir():
            raise ReleaseBlocked("Ứng viên không hợp lệ")

        temporary = Path(tempfile.mkdtemp(prefix=".release-", dir=workspace))
        snapshot_dir = temporary / "snapshot"
        shutil.copytree(source, snapshot_dir)
        state_path = snapshot_dir / "state.json"
        state = read_json(state_path)
        state["memory_sha256"] = file_hash(snapshot_dir / "memory.jsonl")
        write_json(state_path, state)
        result = smoke(snapshot_dir, workspace)
        if not isinstance(result, dict) or result.get("passed") != 3 or result.get("total") != 3:
            raise ReleaseBlocked("Smoke không đạt 3/3")

        target = registry_dir / version
        target_hash = tree_hash(snapshot_dir)
        if target.exists():
            if target.is_symlink() or tree_hash(target) != target_hash:
                raise ReleaseBlocked("Snapshot v1 đã tồn tại nhưng khác nội dung")
        else:
            shutil.copytree(snapshot_dir, target)
        write_json(registry_dir / f"{version}.sha256.json", {"snapshot_hash": target_hash})
        atomic_text(registry_dir / "ACTIVE", version + "\n")
        record = {"active": version, "smoke": smoke_label(result), "snapshot_hash": target_hash}
        write_json(workspace / "results/release.json", record)
        return record
    except ReleaseBlocked:
        raise
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ReleaseBlocked("Không thể phát hành: " + str(exc)) from exc
    finally:
        if temporary is not None:
            shutil.rmtree(temporary, ignore_errors=True)


def rollback(to: str, registry_dir: Path) -> dict:
    """Nhận phiên bản đích và thư mục registry, trả biên bản khôi phục.

    snapshot(registry_dir, to) kiểm snapshot và state trước, sau đó
    smoke(đường dẫn snapshot) phải đạt, cuối cùng mới đổi ACTIVE nguyên tử bằng
    atomic_text. registry_dir có thể là bản nháp ngoài versions/, smoke mặc
    định lấy tác vụ từ workspace của lab. Trả active, smoke (chuỗi "3/3"),
    state_restored, state_sha256 (file_hash của state.json), memory_sha256
    (giá trị trong state). Nếu ACTIVE đã đúng đích, không ghi lại con trỏ và
    trả cùng biên bản. Snapshot thiếu, lỗi schema hoặc smoke trượt gây
    ReleaseBlocked. Ví dụ v1 về v0 cho active="v0", state_restored=True.

    Xem docs/GUIDE.md § CP5, docs/CONTRACTS.md § Registry.
    """
    registry_dir = Path(registry_dir)
    try:
        path, state = snapshot(registry_dir, to)
        result = smoke(path)
        if not isinstance(result, dict) or result.get("passed") != 3 or result.get("total") != 3:
            raise ReleaseBlocked("Smoke không đạt 3/3")
        active_path = registry_dir / "ACTIVE"
        current = active_path.read_text(encoding="utf-8").strip() if active_path.is_file() else ""
        if current != to:
            atomic_text(active_path, to + "\n")
        state_sha256 = file_hash(path / "state.json")
        memory_sha256 = state["memory_sha256"]
        return {
            "active": to,
            "smoke": smoke_label(result),
            "state_restored": memory_sha256 == file_hash(path / "memory.jsonl"),
            "state_sha256": state_sha256,
            "memory_sha256": memory_sha256,
        }
    except ReleaseBlocked:
        raise
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ReleaseBlocked("Không thể rollback: " + str(exc)) from exc
