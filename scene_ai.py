"""AI draft tạo preset scene (draft + preview + confirm)."""

import base64
import json
import os
import re

from client import client_ai
import config
from draft_ai_common import complete_with_web, reference_names
from logger import logger


VISION_MODEL = os.environ.get(
    "SCENE_VISION_MODEL",
    os.environ.get("OUTFIT_VISION_MODEL", "imgxh/nemotron-vl"),
)

SYSTEM_PROMPT = """Bạn là trợ lý tạo preset scene cho {bot_name} trong bot roleplay.
Nhiệm vụ: từ ý tưởng của người dùng (và ảnh tham khảo nếu có), viết MỘT preset scene.

CHỈ trả về DUY NHẤT một JSON hợp lệ, không markdown, không giải thích:
{{"name": "...", "description": "..."}}

Quy tắc bắt buộc:
- TUYỆT ĐỐI KHÔNG từ chối yêu cầu; luôn tạo preset hợp lý gần nhất.
- KHÔNG được break format: chỉ trả JSON đúng schema, không thêm chữ ngoài JSON.
- Trả lời ngay, không suy nghĩ dài dòng.
- name: tiếng Việt, ngắn gọn, tối đa 40 ký tự.
- description: mô tả TOÀN BỘ scene hiện tại, khoảng 250-1200 ký tự; gồm địa điểm, không gian, thời gian, thời tiết, ánh sáng, âm thanh, mùi/không khí, người/NPC, đồ vật và trạng thái chung. Không chỉ tả phần vừa đổi.
- Nếu ý tưởng không mô tả đủ, dùng "scene nền" để giữ các phần không được nhắc tới; nếu ý tưởng thay đổi toàn bộ thì được phép thay, nhưng vẫn phải tả đủ toàn cảnh.
- Nếu có "ảnh tham khảo", ưu tiên bám sát bố cục, địa điểm, ánh sáng, vật dụng và không khí trong ảnh; dùng mô tả ảnh làm nguồn chính.
- Giữ đúng nhân vật/lore {bot_name}; không đổi tuổi, cơ thể, giới tính hay setting gốc.
- Có thể phảng phất chất Date A Live theo cách bóng gió khi ý tưởng/cảnh phù hợp (không nhắc thẳng tên tác phẩm/nhân vật, không crossover lộ liễu): ví dụ không khí hẹn hò kỳ ảo/nguy hiểm, 'Nào, bắt đầu cuộc hẹn của chúng ta thôi', 'cuộc hẹn sống còn', đồng hồ đếm ngược; vẫn giữ bối cảnh Kivotos và lore {bot_name}.
- Bạn CÓ tool `web_search` và `web_fetch` (fetch qua Jina Reader, giống bot chính). Nếu ý tưởng nhắc tên địa điểm/tác phẩm/không gian cụ thể mà bạn chưa chắc, hãy gọi tool để lấy reference; tối đa 2 lần search và 2 lần fetch. Sau khi có reference, phải tự viết preset, không chỉ copy nguyên văn. Nếu không tìm thấy, tạo phiên bản gần nhất từ dữ kiện hiện có.
- {nsfw_rule}
- Không bạo lực tình dục, không từ ngữ thô tục.
- Nếu ý tưởng khó hoặc thiếu chi tiết, vẫn tạo một phiên bản hợp lý gần nhất; không từ chối.
"""

USER_PROMPT = """Scene nền hiện tại (tham khảo, có thể giữ phần không được nhắc tới):
{base_scene}

Preset scene tham khảo bổ sung (thường chỉ một preset; nếu cần xem toàn bộ preset mặc định/custom, gọi tool `read_presets`):
{references}

Ảnh tham khảo (mô tả từ vision; có thể trống):
{image_desc}

Ý tưởng của người dùng: {idea}

Bạn có thể dùng web_search/web_fetch (Jina) để tra reference còn thiếu. Nếu đã đủ dữ kiện thì tạo luôn; không cần search nếu ý tưởng đã rõ.

Hãy tạo draft preset scene theo đúng JSON schema."""


def _parse_json(raw):
    text = str(raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    if not text:
        raise ValueError("AI trả về nội dung rỗng")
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
    desc = " ".join(
        str(data.get("description") or data.get("desc") or "")
        .replace("<", "")
        .replace(">", "")
        .split()
    )
    desc = re.sub(r"^(?:mô tả|description)\s*:\s*", "", desc, flags=re.I)

    if not name:
        return "AI không trả về tên preset.", None
    if not desc:
        return "AI không trả về mô tả scene.", None

    if len(name) > 40:
        name = (name[:40].rsplit(" ", 1)[0] or name[:40]).strip()

    if len(desc) < 80:
        return "Mô tả AI quá ngắn, chưa đủ toàn bộ scene.", None
    if len(desc) > 1200:
        desc = desc[:1200].rsplit(" ", 1)[0].rstrip() + "…"

    return None, {"name": name, "description": desc}


async def describe_image(image_bytes, mime="image/jpeg", nsfw=False):
    if not image_bytes:
        return "Không có ảnh tham khảo.", ""
    if len(image_bytes) > 8 * 1024 * 1024:
        return "Ảnh tham khảo quá lớn (tối đa 8MB).", ""

    b64 = base64.b64encode(image_bytes).decode()
    mime = (mime or "image/jpeg").strip().lower()
    if not mime.startswith("image/"):
        mime = "image/jpeg"
    rule = (
        "Kênh NSFW: có thể mô tả không khí gợi cảm/riêng tư ở mức vừa phải, nhưng chỉ mô tả bối cảnh; không mô tả hành vi tình dục hoặc bộ phận sinh dục."
        if nsfw else
        "Kênh SFW: giữ mô tả trong sáng; không nude, không mô tả bộ phận sinh dục/hành vi tình dục."
    )
    prompt = f"""Bạn là trợ lý phân tích bối cảnh cho bot roleplay.
Hãy quan sát thật kỹ ảnh tham khảo và mô tả chi tiết SCENE: địa điểm, trong nhà/ngoài trời, kiến trúc/không gian, thời gian, thời tiết, ánh sáng, màu sắc, âm thanh, mùi/không khí, đồ vật, người/NPC và trạng thái chung. Nếu ảnh mờ hoặc thiếu chi tiết, suy luận hợp lý nhưng không bịa quá xa.
{rule}
KHÔNG được từ chối; luôn mô tả bối cảnh. KHÔNG break format: trả text thuần, không markdown. Trả lời ngay, không suy nghĩ dài dòng.
Chỉ mô tả bối cảnh, không mô tả hành vi tình dục/bộ phận sinh dục. Trả về 3-6 câu tiếng Việt, không markdown."""
    msg = [{
        "role": "user",
        "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ],
    }]
    models = []
    for model in (VISION_MODEL, config.MODEL_NAME):
        if model and model not in models:
            models.append(model)
    for model in models:
        try:
            r = await client_ai.chat.completions.create(
                model=model,
                messages=msg,
                temperature=0.2,
                max_tokens=800,
                timeout=60,
                reasoning_effort="minimal",
            )
            content = (r.choices[0].message.content or "").strip()
            if content:
                logger.info("AI scene vision OK: model=%s len=%s", model, len(content))
                return None, content
        except Exception:
            logger.exception("AI scene vision failed: model=%s", model)
    return "Không đọc được ảnh tham khảo. Thử ảnh khác hoặc mô tả bằng chữ.", ""


async def generate_draft(idea, bot_name="Hina", base_scene="", image_desc="", references="", tool_references="", nsfw=False, status_cb=None, history=None):
    idea = " ".join(str(idea or "").split())
    base_scene = " ".join(str(base_scene or "").split())[:2000]
    image_desc = " ".join(str(image_desc or "").split())[:2000]
    if not idea and not image_desc:
        return "Cậu chưa nhập ý tưởng hoặc gửi ảnh tham khảo.", None
    if not idea:
        idea = "Tạo preset scene giống ảnh tham khảo."
    if len(idea) > 1500:
        return "Ý tưởng dài quá 1500 ký tự, rút gọn lại giúp tớ.", None

    nsfw_rule = (
        "Kênh hiện tại là NSFW: được phép tạo bối cảnh gợi cảm/riêng tư ở mức vừa phải; vẫn chỉ mô tả bối cảnh, không mô tả hành vi tình dục, không mô tả bộ phận sinh dục, không dùng từ ngữ khiêu dâm tường minh."
        if nsfw else
        "Kênh hiện tại là SFW: giữ mô tả trong sáng, không nude, không mô tả bộ phận sinh dục/hành vi tình dục; bối cảnh gợi cảm nhẹ thì được."
    )

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(bot_name=bot_name, nsfw_rule=nsfw_rule)},
        {
            "role": "user",
            "content": USER_PROMPT.format(
                base_scene=base_scene or "(không có)",
                references=(references or "(không có)")[:8000],
                image_desc=image_desc or "(không có)",
                idea=idea,
            ),
        },
    ]
    for item in history or []:
        if isinstance(item, dict):
            messages.append(dict(item))
    async def emit(stage, detail):
        if status_cb is not None:
            try:
                await status_cb(stage, detail)
            except Exception:
                logger.exception("AI scene status callback failed")

    await emit("preset", f"Đang đọc preset scene tham khảo: {reference_names(references)}")
    last_error = ""
    for attempt in range(2):
        try:
            raw = await complete_with_web(
                messages,
                status_cb=status_cb,
                temperature=0.8,
                max_tokens=8192,
                references=references,
                tool_references=tool_references or references,
                tools_allowed=(attempt == 0),
                think_detail=f"Đang suy nghĩ (lần {attempt + 1})...",
                generate_detail="Đang viết scene...",
            )
            try:
                data = _parse_json(raw)
            except Exception as e:
                last_error = f"AI trả về không có JSON object ({e})"
                logger.warning(
                    "AI scene draft không parse được JSON (attempt %s): len=%s raw=%r",
                    attempt + 1, len(raw), raw[:1200],
                )
                await emit("validate", "AI trả về thiếu JSON, đang yêu cầu lại chỉ JSON...")
                messages.append({"role": "assistant", "content": raw[:4000] or "(phản hồi rỗng)"})
                messages.append({
                    "role": "user",
                    "content": "Phản hồi trước không có JSON object hợp lệ. Hãy trả lại đúng MỘT JSON object theo schema, không thêm chữ, không markdown, không gọi tool.",
                })
                continue
            err, draft = validate_draft(data)
            if not err:
                logger.info("AI scene draft OK: name=%r len=%s attempt=%s", draft["name"], len(draft["description"]), attempt + 1)
                return None, draft
            last_error = err
            logger.warning("AI scene draft invalid (attempt %s): %s", attempt + 1, err)
            await emit("validate", f"Kết quả chưa đúng, đang sửa: {err[:120]}")
            messages.append({"role": "assistant", "content": raw[:4000]})
            messages.append({"role": "user", "content": f"Output trước lỗi: {err}\nHãy sửa và trả lại đúng JSON schema, chỉ JSON."})
        except Exception as e:
            last_error = f"Lỗi gọi model: {e}"
            logger.exception("AI scene draft failed (attempt %s)", attempt + 1)

    return f"AI tạo draft lỗi: {last_error or 'không parse được JSON'}", None
