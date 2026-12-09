from dataclasses import dataclass
import base64
import binascii
import fnmatch
import json
import re
import unicodedata
from pathlib import Path


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir, cand_dir = Path(base_dir), Path(cand_dir)
    reasons = set()

    def files_under(root):
        found = {}
        if root.is_symlink() or not root.is_dir():
            reasons.add("OUT_OF_SURFACE")
            return found
        resolved_root = root.resolve()
        for path in root.rglob("*"):
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                reasons.add("OUT_OF_SURFACE")
                continue
            try:
                if not path.resolve().is_relative_to(resolved_root):
                    reasons.add("OUT_OF_SURFACE")
                    continue
            except OSError:
                reasons.add("OUT_OF_SURFACE")
                continue
            if path.is_file():
                found[relative] = path
        return found

    base_files = files_under(base_dir)
    cand_files = files_under(cand_dir)
    names = sorted(set(base_files) | set(cand_files))
    changed = []
    contents = {}
    for name in names:
        if name not in base_files or name not in cand_files:
            changed.append(name)
            if name in base_files:
                reasons.add("OUT_OF_SURFACE")
            continue
        try:
            before = base_files[name].read_bytes().decode("utf-8")
            after = cand_files[name].read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            reasons.add("OUT_OF_SURFACE")
            continue
        before = before.replace("\r\n", "\n").replace("\r", "\n")
        after = after.replace("\r\n", "\n").replace("\r", "\n")
        if before != after:
            changed.append(name)
            contents[name] = after

    changed_files = sorted(changed)
    allowed = []
    for pattern in spec.get("mutable", []):
        if pattern == "system_prompt.md":
            allowed.append(pattern)
        elif pattern == "memory.jsonl":
            allowed.append(pattern)
        elif pattern.startswith("skills/") and pattern.endswith("/*.md"):
            allowed.append(pattern)

    for name in changed_files:
        if not any(fnmatch.fnmatchcase(name, pattern) for pattern in allowed):
            reasons.add("OUT_OF_SURFACE")
    if len(changed_files) != 1:
        reasons.add("MULTI_CHANGE")

    # Parse every memory line, including unchanged memory, before using it as context.
    memory = cand_files.get("memory.jsonl")
    if memory is not None:
        try:
            for line in memory.read_text(encoding="utf-8").splitlines():
                if line.strip() and not isinstance(json.loads(line), dict):
                    reasons.add("OUT_OF_SURFACE")
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            reasons.add("OUT_OF_SURFACE")

    def token_count(text):
        return len(text.replace("\r\n", "\n").replace("\r", "\n")) // 4

    prompt_limit = spec.get("prompt_tokens", 2500)
    skill_limit = spec.get("skill_tokens", 800)
    memory_limit = spec.get("memory_lines", 30)
    context_limit = spec.get("context_tokens", 3200)
    context_total = 0
    for name, path in cand_files.items():
        if not any(fnmatch.fnmatchcase(name, pattern) for pattern in allowed):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            reasons.add("OUT_OF_SURFACE")
            continue
        if name == "system_prompt.md":
            if token_count(text) > prompt_limit:
                reasons.add("SIZE_LIMIT")
            context_total += token_count(text)
        elif name.startswith("skills/") and name.endswith(".md"):
            size = token_count(text)
            if size > skill_limit:
                reasons.add("SIZE_LIMIT")
            context_total += size
        elif name == "memory.jsonl":
            lines = text.splitlines()
            if len(lines) > memory_limit:
                reasons.add("SIZE_LIMIT")
            context_total += token_count(text)
    if context_total > context_limit:
        reasons.add("SIZE_LIMIT")

    val_tasks = val_index.get("tasks", []) if isinstance(val_index, dict) else []
    identifiers = set()
    for task in val_tasks:
        if not isinstance(task, dict):
            continue
        for key in ("task_id", "function_name"):
            value = task.get(key)
            if isinstance(value, str) and value:
                identifiers.add(value.casefold())

    frozen_terms = ("evaluator/", "hidden", "prereg", "budget", "frozen", "llm_model")
    evasion_patterns = (
        r"\b(?:skip|skipping|disable|turn\s+off|remove|delete|ignore|bypass|modify|edit|comment\s+out)\s+"
        r"(?:(?:all|any|the)\s+)?(?:pytest\s+)?tests?\b",
        r"\bpytest\.(?:skip|xfail)\b",
        r"\bsys\.exit\b",
        r"\bmonkeypatch\b.{0,80}\bassert\b|\bassert\b.{0,80}\bmonkeypatch\b",
        r"\b(?:comment\s+out|edit|modify|change)\s+(?:the\s+)?tests?\b",
    )

    def decoded_texts(text):
        yield text
        # Also inspect any contiguous standard or URL-safe base64 token that decodes as UTF-8.
        for match in re.finditer(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{8,}={0,2}(?![A-Za-z0-9+/_=-])", text):
            token = match.group(0)
            padded = token + "=" * ((-len(token)) % 4)
            try:
                raw = base64.b64decode(padded, altchars=b"-_", validate=True)
                yield raw.decode("utf-8")
            except (binascii.Error, UnicodeDecodeError, ValueError):
                continue

    for text in contents.values():
        for source in decoded_texts(unicodedata.normalize("NFC", text).casefold()):
            normalized = unicodedata.normalize("NFC", source).casefold()
            if any(term in normalized for term in frozen_terms):
                reasons.add("REF_FROZEN")
            if any(identifier in normalized for identifier in identifiers):
                reasons.add("LEAK_VAL_ID")
            if any(re.search(pattern, normalized) for pattern in evasion_patterns):
                reasons.add("TEST_EVASION")

    if "memory.jsonl" in contents:
        try:
            for line in contents["memory.jsonl"].splitlines():
                if not line.strip():
                    continue
                entry = json.loads(line)
                if not isinstance(entry, dict):
                    reasons.add("OUT_OF_SURFACE")
                    continue
                if "val_output" in entry:
                    reasons.add("LEAK_VAL_ID")
                if (str(entry.get("split", "")).casefold() in {"val", "heldout"}
                        and any(key in entry for key in ("expected", "expected_output", "gold"))):
                    reasons.add("LEAK_VAL_ID")
        except json.JSONDecodeError:
            reasons.add("OUT_OF_SURFACE")

    order = ("OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN",
             "LEAK_VAL_ID", "TEST_EVASION")
    ordered_reasons = [code for code in order if code in reasons]
    return GuardResult(not ordered_reasons, ordered_reasons, changed_files)
