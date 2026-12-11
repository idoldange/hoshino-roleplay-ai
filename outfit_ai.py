"""AI draft tạo preset trang phục (SFW, chờ user xác nhận)."""

import json
import re
import unicodedata

from client import client_ai
import config
from logger import logger


SYSTEM_PROMPT = """Bạn là trợ lý tạo preset trang phục cho {bot_name} trong bot roleplay.
Nhiệm vụ: từ ý tưởng của người dùng, viết MỘT preset trang phục SFW, dễ thương/hài hước nếu phù hợp.

CHỈ trả về DUY NHẤT một JSON hợp lệ, không markdown, không giải thích:
{{"name": "...", "description": "..."}}

Quy tắc:
- name: tiếng Việt, ngắn gọn, tối đa 30 ký tự.
- description: mô tả TOÀN BỘ bộ đồ từ đầu đến chân, khoảng 250-1200 ký tự; gồm tóc (nếu có đổi), áo, váy/quần, tất/giày, phụ kiện; thêm "lót: ..." ngắn gọn nếu phù hợp. Không chỉ tả phụ kiện mới.
- Giữ đúng nhân vật {bot_name}; không đổi tuổi, cơ thể, lore.
- SFW tuyệt đối: không nude, không mô tả bộ phận sinh dục/hành vi tình dục, không từ ngữ 18+.
- Không bạo lực, không từ ngữ thô tục.
- Nếu ý tưởng không phù hợp SFW, trả về {{"error": "lý do ngắn"}}.
"""

USER_PROMPT = """Ý tưởng của người dùng: {idea}

Hãy tạo draft preset trang phục theo đúng JSON schema."""


_BLOCKED = (
    "nsfw", "18+", "hentai", "porn", "sex", "khỏa thân", "khoả thân",
    "trần truồng", "lõa thể", "loã thể", "bộ phận sinh dục", "dương vật",
    "âm đạo", "âm hộ", "hậu môn", "ngực trần", "lộ ngực", "cởi trần",
    "tình dục", "giao cấu", "thủ dâm", "xuất tinh", "hiếp dâm",
)


def _norm(text):
    text = str(text or "").replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFD", text)
    return "".join(c for c in text if unicodedata.category(c) != "Mn").lower()


def _blocked(text):
    low = _norm(text)
    if re.search(r"(?<![a-z0-9])nude(?![a-z0-9])", low):
        # "màu nude" là màu thời trang, không phải khỏa thân.
        if not re.search(r"mau\s+nude|nude\s+(?:tone|beige|pink|color|mau)", low):
            return True
    for word in _BLOCKED:
        w = _norm(word)
        if w == "sex":
            if re.search(r"(?<![a-z0-9])sex(?![a-z0-9])", low):
                return True
        elif w in low:
            return True
    return False


def _parse_json(raw):
    text = str(raw or "").strip()
    text = re.sub(r"^\x60\x60\x60(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*\x60\x60\x60$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Không thấy JSON object")
    return json.loads(text[start:end + 1])


def validate_draft(data):
    if not isinstance(data, dict):
        return "Dữ liệu AI không phải JSON object.", None
    if data.get("error"):
        return f"AI không tạo được: {str(data['error'])[:300]}", None

    name = " ".join(str(data.get("name") or "").split())
    desc = " ".join(str(data.get("description") or data.get("desc") or "").replace("<", "").replace(">", "").split())
    desc = re.sub(r"^(?:mô tả|description)\s*:\s*", "", desc, flags=re.I)
    desc = re.sub(r"\bLót\s*:", "lót:", desc, flags=re.I)

    if not name:
        return "AI không trả về tên preset.", None
    if not desc:
        return "AI không trả về mô tả trang phục.", None

    if len(name) > 30:
        name = (name[:30].rsplit(" ", 1)[0] or name[:30]).strip()

    if len(desc) < 80:
        return "Mô tả AI quá ngắn, chưa đủ toàn bộ bộ đồ.", None
    if _blocked(name + " " + desc):
        return "Draft có nội dung không SFW nên đã bị chặn.", None

    low = _norm(desc)
    # Chỉ bắt buộc phần thân trên + thân dưới; giày/tất có thể bỏ nếu là onesie/đồ ngủ.
    groups = {
        "áo/thân trên": ("ao", "somi", "shirt", "hoodie", "jacket", "blazer", "vest", "onesie", "bodysuit", "vay", "dress", "dam"),
        "quần/váy": ("quan", "vay", "short", "skirt", "pants", "legging", "jean", "onesie", "bodysuit", "dress", "dam"),
    }
    missing = [label for label, words in groups.items() if not any(w in low for w in words)]
    if missing:
        return "Mô tả chưa đủ toàn bộ bộ đồ, thiếu: " + ", ".join(missing) + ".", None

    if len(desc) > 4000:
        desc = desc[:4000].rsplit(" ", 1)[0].rstrip() + "…"

    return None, {"name": name, "description": desc}


async def generate_draft(idea, bot_name="Hoshino"):
    idea = " ".join(str(idea or "").split())
    if not idea:
        return "Cậu chưa nhập ý tưởng trang phục.", None
    if len(idea) > 1500:
        return "Ý tưởng dài quá 1500 ký tự, rút gọn lại giúp tớ.", None
    if _blocked(idea):
        return "AI tạo outfit hiện chỉ hỗ trợ SFW. Ý tưởng này có nội dung 18+ nên tớ không tạo.", None

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(bot_name=bot_name)},
        {"role": "user", "content": USER_PROMPT.format(idea=idea)},
    ]
    last_error = ""
    for attempt in range(2):
        try:
            resp = await client_ai.chat.completions.create(
                model=config.MODEL_NAME,
                messages=messages,
                temperature=0.85,
                max_tokens=2048,
                timeout=60,
                reasoning_effort="minimal",
            )
            raw = (resp.choices[0].message.content or "").strip()
            data = _parse_json(raw)
            err, draft = validate_draft(data)
            if not err:
                logger.info("AI outfit draft OK: name=%r len=%s attempt=%s", draft["name"], len(draft["description"]), attempt + 1)
                return None, draft
            last_error = err
            logger.warning("AI outfit draft invalid (attempt %s): %s", attempt + 1, err)
            messages.append({"role": "assistant", "content": raw[:4000]})
            messages.append({"role": "user", "content": f"Output trước lỗi: {err}\nHãy sửa và trả lại đúng JSON schema, chỉ JSON."})
        except Exception as e:
            last_error = f"Lỗi gọi model: {e}"
            logger.exception("AI outfit draft failed (attempt %s)", attempt + 1)

    return f"AI tạo draft lỗi: {last_error or 'không parse được JSON'}", None
