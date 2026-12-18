"""Marker nội bộ: user tự xác nhận là Sensei hay không.

Marker chỉ dùng ở tầng code, bị strip khỏi memory trước khi đưa vào prompt.
"""

import re

_RE = re.compile(
    r"^\s*[-*•]?\s*Sensei\s+confirmed\s*:\s*(true|false|yes|no|1|0)\s*$",
    re.IGNORECASE,
)


def parse(memory: str) -> bool | None:
    """Trả về True/False nếu có marker, None nếu chưa xác nhận. Marker cuối thắng."""
    status = None
    for line in (memory or "").splitlines():
        match = _RE.match(line)
        if not match:
            continue
        status = match.group(1).lower() in ("true", "yes", "1")
    return status


def strip(memory: str) -> str:
    """Bỏ các dòng marker khỏi memory trước khi gửi model."""
    lines = [line for line in (memory or "").splitlines() if not _RE.match(line)]
    return "\n".join(lines).strip()


STUDENT_MARKERS = ("học sinh", "hoc sinh", "sinh viên", "sinh vien", "đàn em", "dan em")


def classify(raw_memory: str | None, identity: str | None = "", student_info: dict | None = None) -> dict:
    """Phân loại Sensei/học sinh dùng chung cho context, command và milestone."""
    confirmed = parse(raw_memory or "")
    memory_text = strip(raw_memory or "")
    student_by_name = bool(student_info) and confirmed is not True
    student_text = ((memory_text or "") + " " + (identity or "")).lower()
    student_marker_present = any(marker in student_text for marker in STUDENT_MARKERS)
    is_sensei = (
        confirmed is not False
        and (confirmed is True or (not student_by_name and not student_marker_present))
    )
    return {
        "confirmed": confirmed,
        "memory": memory_text,
        "student_by_name": student_by_name,
        "student_marker_present": student_marker_present,
        "is_sensei": is_sensei,
    }
