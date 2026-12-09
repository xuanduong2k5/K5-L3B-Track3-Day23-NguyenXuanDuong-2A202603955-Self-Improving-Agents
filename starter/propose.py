import json
import shutil
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record
from harness.contracts import canonical


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    if type(max_cards) is not int:
        raise ValueError("max_cards phải là số nguyên")
    cards = []
    for cluster in clusters:
        if cluster.get("split") != "dev":
            raise ValueError("Chỉ được dùng cụm dev")
        if len(cards) >= min(3, max(0, max_cards)):
            break
        events = []
        for item in cluster.get("evidence", []):
            if item.get("split") != "dev":
                raise ValueError("Chỉ được dùng evidence dev")
            event = item.get("event", {})
            if not isinstance(event, dict):
                continue
            events.append({key: event[key] for key in ("suite", "passed", "attempt", "failed_tags")
                           if key in event})
        cards.append({"key": cluster["key"], "count": len(cluster.get("task_ids", [])), "events": events})

    config = {}
    prompt = Path(config_dir) / "system_prompt.md"
    if prompt.is_file():
        config["system_prompt.md"] = prompt.read_text(encoding="utf-8")
    skills_dir = Path(config_dir) / "skills"
    if skills_dir.is_dir():
        for path in sorted(skills_dir.rglob("*.md")):
            if path.is_symlink():
                raise ValueError("Snapshot cấu hình không được có symlink")
            config[path.relative_to(config_dir).as_posix()] = path.read_text(encoding="utf-8")
    memory = Path(config_dir) / "memory.jsonl"
    if memory.is_file():
        config["memory.jsonl"] = memory.read_text(encoding="utf-8")

    payload = {"split": "dev", "cards": cards, "config": config}
    return [
        {"role": "system", "content": "Reflect only on the supplied dev evidence and configuration. Return one Proposal JSON object."},
        {"role": "user", "content": canonical(payload)},
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir, out_dir = Path(base_dir), Path(out_dir)
    if out_dir.exists() or out_dir.is_symlink():
        raise ValueError("Thư mục ứng viên đã tồn tại")
    target = proposal.target_file
    if (proposal.change_type == "edit_prompt" and target == "system_prompt.md"
            or proposal.change_type == "add_memory" and target == "memory.jsonl"):
        pass
    elif (proposal.change_type == "add_skill" and target.startswith("skills/")
          and target.endswith(".md") and ".." not in Path(target).parts):
        pass
    else:
        raise ValueError("Đường dẫn đề xuất ngoài bề mặt")

    target_path = base_dir / target
    if target_path.is_symlink() or not target_path.resolve().is_relative_to(base_dir.resolve()):
        raise ValueError("Đường dẫn cấu hình không an toàn")
    if proposal.change_type == "add_skill" and target_path.exists():
        raise ValueError("Skill đã tồn tại")
    before = target_path.read_text(encoding="utf-8") if target_path.is_file() else ""
    if proposal.change_type == "add_memory":
        if not target_path.is_file():
            raise ValueError("Thiếu memory.jsonl")
        addition = proposal.content.strip()
        lines = addition.splitlines()
        if (not 1 <= len(lines) <= 5
                or any(not isinstance(json.loads(line), dict) for line in lines)):
            raise ValueError("Memory cần các dòng JSON object")
        after = before + ("" if not before or before.endswith(("\n", "\r")) else "\n") + addition + "\n"
    else:
        after = proposal.content
    if after == before:
        raise ValueError("Đề xuất không làm thay đổi nội dung")

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(base_dir, out_dir)
    destination = out_dir / target
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(after, encoding="utf-8", newline="\n")
    write_candidate_record(out_dir, proposal, before, after)
    return out_dir
