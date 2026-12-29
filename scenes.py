"""Scene memory theo kênh + panel quản lý scene."""

import json
import random
import time
import unicodedata
import uuid
from pathlib import Path

import discord

from client import bot, db
import config
import scene_ai

SETTING_KEY = "scene:state"
USER_SETTING_KEY = "scene:user_state"
AI_COOLDOWN_SECONDS = 15
MAX_CUSTOM, MAX_NAME, MAX_DESC, MAX_SELECT = 100, 40, 1200, 25
PANEL_COLOR = 0x8AB4F8
_AI_LAST = {}

PRESETS = json.loads(
    (Path(__file__).parent / "scenes" / "presets.json").read_text(encoding="utf-8")
)

GIFT_UNLOCK_SETTING_KEY = "scene:gift_unlocked"
GIFT_SCENE_POOL = {
    "millennium_planetarium": {
        "name": "Cung thiên văn Millennium",
        "desc": "Cung thiên văn yên tĩnh về đêm, mái vòm chiếu dải ngân hà và những chòm sao lạ; ánh sáng xanh tím dịu, tiếng thuyết minh trầm, hàng ghế trống chỉ còn hai người. Không khí như một cuộc hẹn chỉ vừa bắt đầu.",
    },
    "trinity_aquarium": {
        "name": "Thủy cung Trinity",
        "desc": "Thủy cung lớn của Trinity sau giờ đóng cửa: đường hầm kính xanh thẳm, đàn cá đuối lướt qua đầu, bong bóng và ánh sáng nước lay động trên sàn. Yên tĩnh, mát lạnh, như một buổi hẹn riêng giữa đại dương.",
    },
    "gehenna_night_carousel": {
        "name": "Vòng quay đêm Gehenna",
        "desc": "Vòng quay đèn màu giữa quảng trường Gehenna về đêm, nhạc nền nhẹ, gió lạnh thoảng mùi kẹo ngọt; cabin leo dần lên cao nhìn xuống phố đèn. Một cuộc hẹn ngọt ngào pha chút bất an.",
    },
    "hyakkiyako_fireworks": {
        "name": "Pháo hoa Hyakkiyako",
        "desc": "Lễ hội đêm Hyakkiyako bên bờ sông, đèn lồng giấy trôi dọc bờ, quầy hàng rong và tiếng trống xa; pháo hoa rực lên soi bóng hai người trên mặt nước. Một buổi hẹn ngắn trước khi thành phố chìm vào đêm.",
    },
    "abydos_starlit_oasis": {
        "name": "Ốc đảo sao Abydos",
        "desc": "Ốc đảo nhỏ giữa sa mạc Abydos về đêm: mặt nước phản chiếu bầu trời đầy sao, gió cát mát, đèn dầu thấp bên thảm dã ngoại. Tĩnh lặng đến mức nghe rõ nhịp tim, như một cuộc hẹn trốn khỏi thế giới.",
    },
    "shanhaijing_lantern_canal": {
        "name": "Kênh đèn lồng Shanhaijing",
        "desc": "Con kênh nhỏ ở Shanhaijing với hai hàng đèn lồng đỏ, cầu đá cong và thuyền gỗ đậu ven; nước phản chiếu ánh đèn, mùi trà và bánh nướng từ quán ven kênh. Dịu dàng, chậm rãi, như bước vào một buổi hẹn cổ tích.",
    },
    "kivotos_rooftop_stars": {
        "name": "Sân thượng ngắm sao Kivotos",
        "desc": "Sân thượng một tòa nhà cao giữa Kivotos lúc khuya: gió mạnh, đèn thành phố xa mờ, bầu trời sao hiếm hoi hiện rõ; chai nước ấm và chăn mỏng đặt cạnh lan can. Riêng tư, lặng lẽ, một cuộc hẹn chỉ có hai người.",
    },
    "trinity_greenhouse_rain": {
        "name": "Nhà kính Trinity mưa",
        "desc": "Nhà kính hoa của Trinity trong cơn mưa chiều: hơi ấm ẩm, mùi lá non và hoa trắng, tiếng mưa gõ mái kính; ghế gỗ nhỏ khuất sau giàn dây leo. Chậm và gần gũi, như thời gian ngừng lại trong một buổi hẹn.",
    },
    "millennium_arcade_date": {
        "name": "Khu arcade Millennium",
        "desc": "Khu trò chơi điện tử Millennium về tối: đèn neon hồng xanh, máy gắp thú, máy đua và âm thanh 8-bit rộn ràng; giải thưởng nhỏ và vé đổi quà trên quầy. Náo nhiệt, vui tươi, một buổi hẹn đầy tiếng cười.",
    },
    "gehenna_cafe_evening": {
        "name": "Quán cà phê chiều Gehenna",
        "desc": "Quán cà phê nhỏ khuất trong hẻm Gehenna lúc chiều muộn: ánh đèn vàng ấm, cửa sổ nhìn ra phố mưa nhẹ, hai tách cà phê và bánh ngọt còn bốc khói. Gần gũi, bình yên, như một cuộc hẹn bình thường thật đáng nhớ.",
    },
    "hyakkiyako_shrine_moon": {
        "name": "Đền Hyakkiyako dưới trăng",
        "desc": "Ngôi đền Hyakkiyako trên đồi lúc trăng lên: bậc đá phủ rêu, đèn lồng giấy lay nhẹ, gió mang mùi gỗ trầm và tiếng chuông xa. Trang nghiêm mà lãng mạn, một buổi hẹn dưới ánh trăng.",
    },
    "abydos_ferris_sunset": {
        "name": "Đu quay hoàng hôn Abydos",
        "desc": "Vòng đu quay cũ ven Abydos lúc hoàng hôn: khung cabin nghiêng bóng, gió nóng dịu lại, thành phố nhuộm cam hồng phía xa; cabin lên đỉnh đúng lúc mặt trời chạm chân trời. Ngọt ngào pha chút tiếc nuối, một cuộc hẹn khép lại trong ánh chiều.",
    },
}

def _page_count(total, size=MAX_SELECT):
    return max(1, (int(total) + int(size) - 1) // int(size))

def _clamp_page(page, total, size=MAX_SELECT):
    return max(0, min(int(page or 0), _page_count(total, size) - 1))



def sanitize(text, limit=MAX_DESC):
    text = str(text or "").replace("<", "").replace(">", "")
    return " ".join(text.split())[:limit].strip()


def _key(text):
    text = str(text or "").replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFD", text)
    return " ".join(
        "".join(c for c in text if unicodedata.category(c) != "Mn").lower().split()
    )


def _default_state():
    return {"current": {"type": "unset"}, "custom": []}


def _clean_custom(custom):
    items = []
    for item in (custom if isinstance(custom, list) else [])[:MAX_CUSTOM]:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("id") or "").strip()
        name = sanitize(item.get("name"), MAX_NAME)
        desc = sanitize(item.get("desc"))
        if cid and name and desc:
            items.append({"id": cid, "name": name, "desc": desc, "created_at": item.get("created_at") or 0})
    return items


def _clean_state(state):
    if not isinstance(state, dict):
        state = {}
    current = state.get("current") if isinstance(state.get("current"), dict) else {"type": "unset"}
    return {"current": current, "custom": _clean_custom(state.get("custom"))}


async def get_user_custom(uid):
    if uid is None:
        return []
    raw = await db.get_setting(int(uid), USER_SETTING_KEY)
    try:
        state = json.loads(raw) if raw else {}
    except Exception:
        state = {}
    return _clean_custom(state.get("custom") if isinstance(state, dict) else None)


async def save_user_custom(uid, custom):
    if uid is None:
        return
    await db.set_setting(
        int(uid),
        USER_SETTING_KEY,
        json.dumps({"custom": _clean_custom(custom)}, ensure_ascii=False, separators=(",", ":")),
    )


async def get_state(channel_id, uid=None):
    if channel_id is None:
        return _default_state()
    raw = await db.get_channel_setting(int(channel_id), SETTING_KEY)
    try:
        state = json.loads(raw) if raw else {}
    except Exception:
        state = {}
    channel = _clean_state(state)
    if uid is None:
        return channel
    user_custom = await get_user_custom(uid)
    if not user_custom and channel["custom"]:
        user_custom = channel["custom"]
        await save_user_custom(uid, user_custom)
        await save_state(channel_id, {"current": channel["current"]})
    return {"current": channel["current"], "custom": user_custom}


async def save_state(channel_id, state):
    if channel_id is None:
        return
    current = _clean_state(state)["current"]
    await db.set_channel_setting(
        int(channel_id),
        SETTING_KEY,
        json.dumps({"current": current}, ensure_ascii=False, separators=(",", ":")),
    )


def resolve_state(state):
    cur = (state or {}).get("current") or {}
    if cur.get("type") == "temp":
        desc = sanitize(cur.get("desc"))
        if desc:
            return {
                "label": sanitize(cur.get("name"), MAX_NAME) or "Temp",
                "desc": desc,
                "source": "temp",
                "key": None,
                "id": None,
            }
    if cur.get("type") == "custom":
        cid = str(cur.get("id") or "")
        snap = sanitize(cur.get("desc"))
        if snap:
            return {
                "label": sanitize(cur.get("name"), MAX_NAME) or "Custom",
                "desc": snap,
                "source": "custom",
                "key": None,
                "id": cid,
            }
        for item in (state or {}).get("custom", []):
            if item["id"] == cid:
                return {"label": item["name"], "desc": item["desc"], "source": "custom", "key": None, "id": cid}
    if cur.get("type") == "preset" and cur.get("key") in PRESETS:
        p = PRESETS[cur["key"]]
        return {"label": p["name"], "desc": p["desc"], "source": "preset", "key": cur["key"], "id": None}
    return {"label": "Chưa đặt", "desc": "", "source": "unset", "key": None, "id": None}


def find_preset(text):
    n = _key(text)
    for key, preset in PRESETS.items():
        if n and n in (_key(key), _key(preset["name"])):
            return key
    return None


def find_custom(state, text):
    n = _key(text)
    for item in (state or {}).get("custom", []):
        if n in (_key(item["id"]), _key(item["name"])):
            return item
    return None


async def set_preset(channel_id, key, allow_locked=False, uid=None):
    preset = PRESETS.get(key)
    if not preset:
        return "Preset không tồn tại.", ""
    if preset.get("locked") and not allow_locked:
        return "Preset này đang khóa.", ""
    state = await get_state(channel_id, uid)
    state["current"] = {"type": "preset", "key": key}
    await save_state(channel_id, state)
    return None, preset["name"]


async def set_custom(channel_id, cid, uid=None):
    state = await get_state(channel_id, uid)
    for item in state["custom"]:
        if item["id"] == cid:
            state["current"] = {
                "type": "custom",
                "id": cid,
                "uid": int(uid) if uid is not None else None,
                "name": item["name"],
                "desc": item["desc"],
            }
            await save_state(channel_id, state)
            return None, item["name"]
    return "Không tìm thấy preset scene tự chọn.", ""


async def set_temp(channel_id, desc, uid=None):
    desc = sanitize(desc)
    if not desc:
        return "Mô tả scene trống."
    state = await get_state(channel_id, uid)
    state["current"] = {"type": "temp", "desc": desc}
    await save_state(channel_id, state)
    return None


async def add_custom(channel_id, uid, name, desc, equip=True):
    name, desc = sanitize(name, MAX_NAME), sanitize(desc)
    if not name or not desc:
        return "Tên và mô tả không được trống.", ""
    custom = await get_user_custom(uid)
    if len(custom) >= MAX_CUSTOM:
        return f"Đã đủ {MAX_CUSTOM} preset scene tự chọn, xoá bớt trước nhé.", ""
    if any(_key(item["name"]) == _key(name) for item in custom):
        return "Tên preset scene này đã có rồi.", ""
    cid = uuid.uuid4().hex[:8]
    custom.append({"id": cid, "name": name, "desc": desc, "created_at": int(time.time())})
    await save_user_custom(uid, custom)
    if equip:
        state = await get_state(channel_id, uid)
        state["current"] = {
            "type": "custom", "id": cid, "uid": int(uid) if uid is not None else None,
            "name": name, "desc": desc,
        }
        await save_state(channel_id, state)
    return None, cid


async def unlock_random_gift_scene(channel_id, uid):
    if uid is None:
        return "Không xác định được người chơi.", None
    try:
        raw = await db.get_setting(int(uid), GIFT_UNLOCK_SETTING_KEY)
        unlocked = json.loads(raw) if raw else []
        if not isinstance(unlocked, list):
            unlocked = []
    except Exception:
        unlocked = []
    unlocked = [str(k) for k in unlocked if str(k) in GIFT_SCENE_POOL]
    remaining = [k for k in GIFT_SCENE_POOL if k not in unlocked]
    if not remaining:
        return None, None
    custom = await get_user_custom(uid)
    if len(custom) >= MAX_CUSTOM:
        return f"Đã đủ {MAX_CUSTOM} preset scene tự chọn, xoá bớt trước nhé.", None
    key = random.choice(remaining)
    spec = GIFT_SCENE_POOL[key]
    name = _unique_scene_name(custom, spec["name"])
    err, cid = await add_custom(channel_id, uid, name, spec["desc"], equip=False)
    if err:
        return err, None
    unlocked.append(key)
    await db.set_setting(int(uid), GIFT_UNLOCK_SETTING_KEY, json.dumps(unlocked, ensure_ascii=False))
    return None, {"key": key, "id": cid, "name": name, "desc": spec["desc"], "remaining": len(remaining) - 1}


async def edit_custom(channel_id, uid, cid, name, desc):
    name, desc = sanitize(name, MAX_NAME), sanitize(desc)
    if not name or not desc:
        return "Tên và mô tả không được trống."
    custom = await get_user_custom(uid)
    for item in custom:
        if item["id"] == cid:
            if any(x["id"] != cid and _key(x["name"]) == _key(name) for x in custom):
                return "Tên preset scene này đã có rồi."
            item["name"], item["desc"] = name, desc
            await save_user_custom(uid, custom)
            state = await get_state(channel_id, uid)
            cur = state.get("current") or {}
            if str(cur.get("id") or "") == cid and (cur.get("uid") in (None, int(uid))):
                state["current"] = {
                    "type": "custom", "id": cid, "uid": int(uid) if uid is not None else None,
                    "name": name, "desc": desc,
                }
                await save_state(channel_id, state)
            return None
    return "Không tìm thấy preset scene tự chọn."


async def delete_custom(channel_id, uid, cid):
    custom = await get_user_custom(uid)
    before = len(custom)
    custom = [item for item in custom if item["id"] != cid]
    if len(custom) == before:
        return "Không tìm thấy preset scene tự chọn."
    await save_user_custom(uid, custom)
    state = await get_state(channel_id, uid)
    cur = state.get("current") or {}
    if str(cur.get("id") or "") == cid and (cur.get("uid") in (None, int(uid))):
        state["current"] = {"type": "unset"}
        await save_state(channel_id, state)
    return None


async def reset(channel_id, uid=None):
    state = await get_state(channel_id, uid)
    state["current"] = {"type": "unset"}
    await save_state(channel_id, state)


def scene_catalog(state):
    catalog = []
    for key, preset in PRESETS.items():
        if preset.get("locked"):
            continue
        catalog.append({"value": key, "label": preset["name"], "desc": preset["desc"], "source": "preset"})
    for item in (state or {}).get("custom", []):
        catalog.append({"value": "custom:" + item["id"], "label": item["name"], "desc": item["desc"], "source": "custom"})
    return catalog


async def available_scene_values(channel_id, uid=None):
    state = await get_state(channel_id, uid)
    return [item["value"] for item in scene_catalog(state)]


async def reference_catalog(uid=None, include_custom=False):
    """Một preset mặc định khi chưa gọi tool; full catalog khi include_custom=True."""
    if not include_custom:
        for key, preset in PRESETS.items():
            if preset.get("locked"):
                continue
            return f"- [preset] {preset['name']} ({key}): {sanitize(preset['desc'], 700)}"
        return ""
    lines = []
    for key, preset in PRESETS.items():
        if preset.get("locked"):
            continue
        lines.append(f"- [preset] {preset['name']} ({key}): {sanitize(preset['desc'], 700)}")
    for item in await get_user_custom(uid):
        lines.append(f"- [custom] {item['name']} (custom:{item['id']}): {sanitize(item['desc'], 700)}")
    return "\n".join(lines)[:8000]


def _base_reference(base):
    if not base:
        return ""
    kind = "preset" if base.get("source") == "preset" else "custom"
    ident = base.get("key") if kind == "preset" else base.get("id")
    return f"- [{kind}] {sanitize(base.get('name'), MAX_NAME)} ({ident}): {sanitize(base.get('desc'), 700)}"


async def ai_base_choices(uid=None):
    choices = []
    for key, preset in PRESETS.items():
        if preset.get("locked"):
            continue
        choices.append({"source": "preset", "key": key, "name": preset["name"], "desc": preset["desc"]})
    for item in await get_user_custom(uid):
        choices.append({"source": "custom", "id": item["id"], "name": item["name"], "desc": item["desc"]})
    return choices


def _preset_summary():
    return ", ".join(f"{key} ({preset['name']})" for key, preset in PRESETS.items() if not preset.get("locked"))


async def prompt_block(channel_id, uid=None):
    state = await get_state(channel_id, uid)
    current = resolve_state(state)
    if current["source"] == "unset":
        return ""
    parts = [
        "<scene>",
        "Scene hiện tại của kênh (dùng chung cho mọi người trong kênh; ưu tiên hơn mô tả cũ):",
        f"- Tên: {current['label']}",
        f"- Mô tả: {current['desc']}",
        f"- Preset có sẵn: {_preset_summary()}",
    ]
    if state["custom"]:
        parts.append(
            "- Preset riêng của user: "
            + ", ".join(f"{item['name']} (custom:{item['id']})" for item in state["custom"])
        )
    parts.append(
        "[Giữ nguyên scene này cho các lượt tiếp theo; chỉ đổi khi có biến cố thật hoặc người dùng yêu cầu. "
        "Khi scene thay đổi, gọi tool scene_set: mode='preset' để chọn preset/custom, mode='temp' để đặt cảnh tạm, "
        "mode='create' để tạo preset scene custom mới (truyền 'name' + 'description' đầy đủ) khi người dùng muốn lưu cảnh mới hoặc cảnh không khớp preset nào; "
        "sau khi tạo có thể gọi lại mode='preset' với preset='custom:<id>' nếu muốn dùng ngay. "
        "Với mode='temp'/'create', 'description' phải là TOÀN BỘ scene (địa điểm, thời gian, không khí, ánh sáng, "
        "âm thanh, người/NPC, đồ vật, trạng thái), không chỉ phần vừa đổi. "
        "Khi tạo scene mới hoặc dẫn vào một cuộc hẹn, có thể phảng phất chất Date A Live theo cách bóng gió — không nhắc thẳng tên tác phẩm/nhân vật, không crossover lộ liễu; "
        "gợi không khí hẹn hò kỳ ảo/nguy hiểm kiểu 'Nào, bắt đầu cuộc hẹn của chúng ta thôi' hay 'cuộc hẹn sống còn', đồng hồ đếm ngược, lựa chọn sinh tồn — nhưng vẫn giữ bối cảnh Kivotos và lore nhân vật. "
        "Không xuất tag scene trong câu trả lời.]"
    )
    parts.append("</scene>")
    return "\n".join(parts)


async def tool_set_scene(channel_id, args, uid=None):
    mode = str(args.get("mode") or "").strip().lower()
    if mode == "preset":
        key = str(args.get("preset") or "").strip()
        if not key:
            return "Thiếu preset. Hãy chọn một giá trị trong enum 'preset'."
        if key.startswith("custom:"):
            err, label = await set_custom(channel_id, key.split(":", 1)[1], uid)
        else:
            err, label = await set_preset(channel_id, key, uid=uid)
        if err:
            return err
        state = await get_state(channel_id, uid)
        desc = resolve_state(state)["desc"]
        return f"Đã đổi scene của kênh sang **{label}**.\nMô tả: {desc}"
    if mode == "temp":
        desc = sanitize(args.get("description"))
        if not desc:
            return "Thiếu 'description'. Với mode='temp', phải gửi TOÀN BỘ mô tả scene hiện tại."
        err = await set_temp(channel_id, desc, uid)
        if err:
            return err
        return f"Đã đặt scene tạm cho kênh.\nMô tả: {desc}"
    if mode == "create":
        name = sanitize(args.get("name"), MAX_NAME)
        desc = sanitize(args.get("description"))
        if not name or not desc:
            return "Thiếu 'name' hoặc 'description' để tạo scene mới."
        custom = await get_user_custom(uid)
        name = _unique_scene_name(custom, name)
        err, cid = await add_custom(channel_id, uid, name, desc, equip=False)
        if err:
            return err
        return (
            f"Đã thêm scene tự chọn **{name}** (custom:{cid}) vào tủ scene. "
            f"Dùng {config.BOT_PREFIX} scene để chọn hoặc gọi lại scene_set mode='preset' với preset='custom:{cid}' để đặt ngay."
        )
    return "mode phải là 'preset', 'temp' hoặc 'create'."


async def tool_reset_scene(channel_id, uid=None):
    await reset(channel_id, uid)
    return "Đã xoá scene hiện tại của kênh."


def _panel_embed(state):
    current = resolve_state(state)
    if current["source"] == "unset":
        body = "*Kênh này chưa đặt scene. Chọn preset bên dưới hoặc dùng nút **Temp** để bắt đầu.*"
    else:
        body = f"**{current['label']}**\n{current['desc']}"
        if current["source"] == "temp":
            body += "\n*Cảnh tạm chưa lưu. Bấm **Lưu preset** để đặt tên.*"
    description = (
        f"**Scene hiện tại**\n{body}\n\n"
        "Chọn preset bên dưới để đổi scene. **Thêm/Sửa** tạo preset riêng của bạn (dùng được ở mọi kênh); "
        "**Temp** đặt cảnh tạm không lưu vào danh sách preset."
    )
    embed = discord.Embed(title="🎬 Scene của kênh", description=description[:4096], color=PANEL_COLOR)
    embed.set_footer(text=f"Preset riêng của bạn: {len(state.get('custom', []))}/{MAX_CUSTOM} · Scene hiện tại dùng chung cho cả kênh")
    return embed


async def _refresh_panel(it, panel, channel_id, uid=None, back_view=None, page=0):
    uid = uid or int(it.user.id)
    state = await get_state(channel_id, uid)
    view = SceneView(channel_id, uid, state, back_view=back_view, page=page)
    view.message = panel
    await panel.edit(embed=_panel_embed(state), view=view)


class SceneSelect(discord.ui.Select):
    def __init__(self, channel_id, uid, state, page=0):
        self.channel_id = channel_id
        self.uid = uid
        current = resolve_state(state)
        options = []
        for item in scene_catalog(state):
            options.append(
                discord.SelectOption(
                    label=item["label"][:100],
                    value=("p:" + item["value"]) if item["source"] == "preset" else ("c:" + item["value"].split(":", 1)[1]),
                    description=item["desc"][:100],
                    default=(
                        (current["source"] == "preset" and current["key"] == item["value"])
                        or (current["source"] == "custom" and item["value"] == "custom:" + str(current["id"]))
                    ),
                )
            )
        self.page = _clamp_page(page, len(options))
        start = self.page * MAX_SELECT
        pages = _page_count(len(options))
        placeholder = "Chọn scene..." if pages <= 1 else f"Chọn scene... (trang {self.page + 1}/{pages})"
        super().__init__(placeholder=placeholder, options=options[start:start + MAX_SELECT], row=0)

    async def callback(self, it):
        value = self.values[0]
        if value.startswith("p:"):
            err, _label = await set_preset(self.channel_id, value[2:], uid=self.uid)
        else:
            err, _label = await set_custom(self.channel_id, value[2:], self.uid)
        if err:
            await it.response.send_message(err, ephemeral=True)
            return
        await self.view._refresh_view(it)


def _bot_name():
    user = getattr(bot, "user", None)
    return getattr(user, "display_name", None) or getattr(user, "name", None) or "Hina"


async def _channel_nsfw_from_it(it):
    from outfits import _channel_nsfw
    return _channel_nsfw(getattr(it, "channel", None))


def _ai_cooldown(uid):
    now = time.time()
    last = _AI_LAST.get(int(uid), 0)
    if now - last < AI_COOLDOWN_SECONDS:
        return False, int(AI_COOLDOWN_SECONDS - (now - last)) + 1
    _AI_LAST[int(uid)] = now
    return True, 0


def _unique_scene_name(custom, name, ignore_cid=None):
    names = {_key(item["name"]) for item in custom if item.get("id") != ignore_cid}
    base = sanitize(name, MAX_NAME) or "Scene AI"
    if _key(base) not in names:
        return base
    for number in range(2, 100):
        suffix = f" {number}"
        candidate = (base[:MAX_NAME - len(suffix)] + suffix).strip()
        if _key(candidate) not in names:
            return candidate
    return base[:MAX_NAME]


def _scene_ai_embed(draft, idea, base=None):
    base_line = ""
    if base:
        kind = "custom" if base.get("source") == "custom" else "mặc định"
        base_line = f"**Preset nền:** `{base['name']}` ({kind})\n\n"
    embed = discord.Embed(
        title="🪄 AI Scene Draft",
        description=(
            base_line
            + f"**Tên preset:** `{draft['name']}`\n\n"
            + f"**Mô tả:**\n{sanitize(draft['description'], 3500)}"
        ),
        color=PANEL_COLOR,
    )
    footer = "Chưa lưu. Kiểm tra rồi bấm Lưu & dùng / Chỉ lưu."
    if base and base.get("source") == "custom":
        footer += " Có thể bấm Lưu đè để cập nhật preset nền."
    embed.set_footer(text=footer + " AI có web search/fetch (Jina) và đọc preset khi cần.")
    return embed



def _ai_status_text(stage, detail):
    icons = {
        "think": "🧠",
        "preset": "📚",
        "search": "🔎",
        "fetch": "📄",
        "generate": "🪄",
        "validate": "🧩",
    }
    return f"{icons.get(stage, '🪄')} {detail}"


def _ai_status_embed(stage, detail, lines=None):
    text = "\n".join((lines or [])[-12:]) if lines else _ai_status_text(stage, detail)
    return discord.Embed(
        title="🪄 AI đang tạo scene",
        description=text,
        color=PANEL_COLOR,
    )


class SceneAIBaseSelect(discord.ui.Select):
    def __init__(self, panel, choices, page=0):
        self.panel = panel
        self.choices = choices
        self.page = _clamp_page(page, len(choices))
        offset = self.page * MAX_SELECT
        options = []
        for idx, item in enumerate(choices[offset:offset + MAX_SELECT], start=offset):
            prefix = "✏️ " if item["source"] == "custom" else ""
            options.append(
                discord.SelectOption(
                    label=(prefix + item["name"])[:100],
                    value=str(idx),
                    description=sanitize(item["desc"], 100),
                )
            )
        pages = _page_count(len(choices))
        placeholder = "Chọn preset scene nền để AI sửa..." if pages <= 1 else f"Chọn preset scene nền để AI sửa... (trang {self.page + 1}/{pages})"
        super().__init__(placeholder=placeholder, options=options)

    async def callback(self, it):
        if it.user.id != self.panel.uid:
            await it.response.send_message("Không phải scene panel của bạn nha.", ephemeral=True)
            return
        base = self.choices[int(self.values[0])]
        await it.response.send_modal(SceneAIDraftModal(self.panel, base=base))


class SceneAIBaseSelectView(discord.ui.View):
    def __init__(self, panel, choices, page=0):
        super().__init__(timeout=120)
        self.panel = panel
        self.choices = choices
        self.page = _clamp_page(page, len(choices))
        self.add_item(SceneAIBaseSelect(panel, choices, page=self.page))
        b = discord.ui.Button(label="Huỷ", emoji="✖️", style=discord.ButtonStyle.secondary)
        b.callback = self._cancel
        self.add_item(b)
        pages = _page_count(len(choices))
        if pages > 1:
            prev = discord.ui.Button(label="◀", style=discord.ButtonStyle.secondary, disabled=self.page <= 0, row=1)
            prev.callback = self._prev_page
            self.add_item(prev)
            nxt = discord.ui.Button(label="▶", style=discord.ButtonStyle.secondary, disabled=self.page >= pages - 1, row=1)
            nxt.callback = self._next_page
            self.add_item(nxt)

    async def _change_page(self, it, delta):
        if it.user.id != self.panel.uid:
            await it.response.send_message("Không phải scene panel của bạn nha.", ephemeral=True)
            return
        page = _clamp_page(self.page + delta, len(self.choices))
        await it.response.edit_message(view=SceneAIBaseSelectView(self.panel, self.choices, page=page))

    async def _prev_page(self, it):
        await self._change_page(it, -1)

    async def _next_page(self, it):
        await self._change_page(it, 1)

    async def _cancel(self, it):
        if it.user.id != self.panel.uid:
            await it.response.send_message("Không phải scene panel của bạn nha.", ephemeral=True)
            return
        await it.response.edit_message(content="Đã huỷ chọn preset nền.", view=None)


class SceneAIDraftView(discord.ui.View):
    def __init__(self, channel_id, uid, idea, draft, image_desc="", panel=None, base=None):
        super().__init__(timeout=300)
        self.channel_id = channel_id
        self.uid = uid
        self.idea = idea
        self.draft = draft
        self.image_desc = image_desc
        self.panel = panel
        self.base = base
        self.history = []
        if base and base.get("source") == "custom":
            b = discord.ui.Button(label="Lưu đè", emoji="♻️", style=discord.ButtonStyle.danger, row=1)
            b.callback = self.overwrite_custom
            self.add_item(b)

    def _embed(self):
        return _scene_ai_embed(self.draft, self.idea, base=self.base)

    async def _save_copy_name(self):
        if not (self.base and self.base.get("source") == "custom"):
            return self.draft["name"]
        custom = await get_user_custom(self.uid)
        return _unique_scene_name(custom, self.draft["name"])

    async def overwrite_custom(self, it):
        if it.user.id != self.uid:
            await it.response.send_message("Không phải scene draft của bạn nha.", ephemeral=True)
            return
        if not (self.base and self.base.get("source") == "custom"):
            return
        await it.response.defer()
        err = await edit_custom(
            self.channel_id, self.uid, self.base.get("id"),
            self.draft["name"], self.draft["description"],
        )
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        await self._refresh_scene_panel(it)
        await it.edit_original_response(
            content=f"Đã ghi đè preset scene **{self.draft['name']}**.",
            embed=None,
            view=None,
        )

    async def _refresh_scene_panel(self, it):
        if self.panel is not None and getattr(self.panel, "message", None) is not None:
            await _refresh_panel(it, self.panel.message, self.channel_id, self.uid, getattr(self.panel, "back_view", None))

    @discord.ui.button(label="Lưu & dùng", emoji="✅", style=discord.ButtonStyle.success)
    async def save_equip(self, it, button):
        if it.user.id != self.uid:
            await it.response.send_message("Không phải scene draft của bạn nha.", ephemeral=True)
            return
        await it.response.defer()
        name = await self._save_copy_name()
        err, _cid = await add_custom(
            self.channel_id, self.uid, name, self.draft["description"], equip=True
        )
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        await self._refresh_scene_panel(it)
        await it.edit_original_response(
            content=f"Đã lưu và dùng **{name}**.", embed=None, view=None
        )

    @discord.ui.button(label="Chỉ lưu", emoji="💾", style=discord.ButtonStyle.secondary)
    async def save_only(self, it, button):
        if it.user.id != self.uid:
            await it.response.send_message("Không phải scene draft của bạn nha.", ephemeral=True)
            return
        await it.response.defer()
        name = await self._save_copy_name()
        err, _cid = await add_custom(
            self.channel_id, self.uid, name, self.draft["description"], equip=False
        )
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        await self._refresh_scene_panel(it)
        await it.edit_original_response(
            content=f"Đã lưu **{name}** (chưa dùng).", embed=None, view=None
        )

    @discord.ui.button(label="Edit", emoji="✏️", style=discord.ButtonStyle.secondary)
    async def edit(self, it, button):
        if it.user.id != self.uid:
            await it.response.send_message("Không phải scene draft của bạn nha.", ephemeral=True)
            return
        await it.response.send_modal(SceneAIDraftEditModal(self))

    @discord.ui.button(label="Tạo lại", emoji="🔁", style=discord.ButtonStyle.primary)
    async def regenerate(self, it, button):
        if it.user.id != self.uid:
            await it.response.send_message("Không phải scene draft của bạn nha.", ephemeral=True)
            return
        await it.response.defer()
        nsfw = await _channel_nsfw_from_it(it)
        status_lines = []

        def status_embed(stage, detail):
            line = _ai_status_text(stage, detail)
            if not status_lines or status_lines[-1] != line:
                status_lines.append(line)
            return _ai_status_embed(stage, detail, status_lines)

        async def status(stage, detail):
            try:
                await it.edit_original_response(embed=status_embed(stage, detail))
            except Exception:
                pass

        state = await get_state(self.channel_id, self.uid)
        current = resolve_state(state)
        if self.base:
            base_scene = f"{self.base['name']}: {self.base['desc']}"
            references = _base_reference(self.base)
        else:
            base_scene = f"{current['label']}: {current['desc']}"
            references = await reference_catalog(self.uid)
        err, draft = await scene_ai.generate_draft(
            self.idea,
            bot_name=_bot_name(),
            base_scene=base_scene,
            image_desc=self.image_desc,
            references=references,
            tool_references=await reference_catalog(self.uid, include_custom=True),
            nsfw=nsfw,
            status_cb=status,
        )
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        ignore_cid = self.base.get("id") if self.base and self.base.get("source") == "custom" else None
        draft["name"] = _unique_scene_name(state["custom"], draft["name"], ignore_cid=ignore_cid)
        self.history = []
        self.draft = draft
        await it.edit_original_response(embed=self._embed(), view=self)

    @discord.ui.button(label="Huỷ", emoji="✖️", style=discord.ButtonStyle.danger)
    async def cancel(self, it, button):
        if it.user.id != self.uid:
            await it.response.send_message("Không phải scene draft của bạn nha.", ephemeral=True)
            return
        await it.response.edit_message(content="Đã huỷ draft scene.", embed=None, view=None)


class SceneAIDraftModal(discord.ui.Modal, title="AI tạo preset scene"):
    def __init__(self, panel, base=None):
        super().__init__()
        self.panel = panel
        self.base = base
        self.idea = discord.ui.TextInput(
            placeholder="VD: quán cà phê tối, mưa ngoài cửa sổ, đèn vàng ấm...",
            required=False,
            style=discord.TextStyle.paragraph,
            max_length=1500,
        )
        self.file_input = discord.ui.FileUpload(required=False, max_values=1)
        self.add_item(
            discord.ui.Label(
                text="Ý tưởng scene",
                description="Có thể để trống nếu upload ảnh tham khảo.",
                component=self.idea,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Ảnh tham khảo",
                description="Hỗ trợ png/jpg/webp/gif, tối đa 1 ảnh.",
                component=self.file_input,
            )
        )

    async def on_submit(self, it):
        if it.user.id != self.panel.uid:
            await it.response.send_message("Không phải scene panel của bạn nha.", ephemeral=True)
            return
        ok, wait = _ai_cooldown(self.panel.uid)
        if not ok:
            await it.response.send_message(f"Đợi {wait}s nữa rồi thử lại nha.", ephemeral=True)
            return
        status_lines = []

        def status_embed(stage, detail):
            line = _ai_status_text(stage, detail)
            if not status_lines or status_lines[-1] != line:
                status_lines.append(line)
            return _ai_status_embed(stage, detail, status_lines)

        await it.response.send_message(embed=status_embed("think", "Đã nhận form, đang đọc ý tưởng/ảnh..."))
        from outfits import _read_first_image
        image_bytes, image_mime, image_err = await _read_first_image(
            getattr(self.file_input, "values", []) or []
        )
        if image_err:
            await it.edit_original_response(content=image_err, embed=None, view=None)
            return
        nsfw = await _channel_nsfw_from_it(it)
        idea = " ".join(str(self.idea.value or "").split())
        image_desc = ""
        if image_bytes:
            await it.edit_original_response(embed=status_embed("think", "Đang phân tích ảnh tham khảo..."))
            err, image_desc = await scene_ai.describe_image(image_bytes, image_mime, nsfw=nsfw)
            if err:
                await it.edit_original_response(content=err, embed=None, view=None)
                return
        if not idea and not image_bytes:
            await it.edit_original_response(
                content="Nhập ý tưởng hoặc upload ảnh tham khảo nha.",
                embed=None,
                view=None,
            )
            return
        state = await get_state(self.panel.channel_id, self.panel.uid)
        current = resolve_state(state)
        if self.base:
            base_scene = f"{self.base['name']}: {self.base['desc']}"
            references = _base_reference(self.base)
        else:
            base_scene = f"{current['label']}: {current['desc']}"
            references = await reference_catalog(self.panel.uid)

        async def status(stage, detail):
            try:
                await it.edit_original_response(embed=status_embed(stage, detail))
            except Exception:
                pass

        err, draft = await scene_ai.generate_draft(
            idea,
            bot_name=_bot_name(),
            base_scene=base_scene,
            image_desc=image_desc,
            references=references,
            tool_references=await reference_catalog(self.panel.uid, include_custom=True),
            nsfw=nsfw,
            status_cb=status,
        )
        if err:
            await it.edit_original_response(content=err, embed=None, view=None)
            return
        ignore_cid = self.base.get("id") if self.base and self.base.get("source") == "custom" else None
        draft["name"] = _unique_scene_name(state["custom"], draft["name"], ignore_cid=ignore_cid)
        await it.edit_original_response(
            content=None,
            embed=_scene_ai_embed(draft, idea, base=self.base),
            view=SceneAIDraftView(
                self.panel.channel_id, self.panel.uid, idea, draft,
                image_desc=image_desc, panel=self.panel, base=self.base,
            ),
        )


class SceneAIDraftEditModal(discord.ui.Modal, title="Chỉnh sửa scene draft"):
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.idea = discord.ui.TextInput(
            placeholder="VD: đổi sang ban đêm, thêm mưa và đèn vàng...",
            required=False,
            style=discord.TextStyle.paragraph,
            max_length=1500,
        )
        self.file_input = discord.ui.FileUpload(required=False, max_values=1)
        self.add_item(
            discord.ui.Label(
                text="Yêu cầu chỉnh sửa",
                description="Có thể để trống nếu chỉ upload ảnh mới.",
                component=self.idea,
            )
        )
        self.add_item(
            discord.ui.Label(
                text="Ảnh tham khảo mới",
                description="Hỗ trợ png/jpg/webp/gif, tối đa 1 ảnh.",
                component=self.file_input,
            )
        )

    async def on_submit(self, it):
        if it.user.id != self.view.uid:
            await it.response.send_message("Không phải scene draft của bạn nha.", ephemeral=True)
            return
        await it.response.defer()
        from outfits import _read_first_image
        status_lines = []

        def status_embed(stage, detail):
            line = _ai_status_text(stage, detail)
            if not status_lines or status_lines[-1] != line:
                status_lines.append(line)
            return _ai_status_embed(stage, detail, status_lines)

        async def status(stage, detail):
            try:
                await it.edit_original_response(embed=status_embed(stage, detail))
            except Exception:
                pass

        await it.edit_original_response(embed=status_embed("think", "Đã nhận yêu cầu chỉnh sửa..."))
        edit_idea = " ".join(str(self.idea.value or "").split())
        image_bytes, image_mime, image_err = await _read_first_image(
            getattr(self.file_input, "values", []) or []
        )
        if image_err:
            await it.edit_original_response(content=None, embed=self.view._embed(), view=self.view)
            await it.followup.send(image_err, ephemeral=True)
            return
        nsfw = await _channel_nsfw_from_it(it)
        edit_image_desc = ""
        if image_bytes:
            await it.edit_original_response(embed=status_embed("think", "Đang phân tích ảnh tham khảo mới..."))
            err, edit_image_desc = await scene_ai.describe_image(image_bytes, image_mime, nsfw=nsfw)
            if err:
                await it.edit_original_response(content=None, embed=self.view._embed(), view=self.view)
                await it.followup.send(err, ephemeral=True)
                return
        if not edit_idea and not edit_image_desc:
            await it.edit_original_response(content=None, embed=self.view._embed(), view=self.view)
            await it.followup.send("Nhập yêu cầu chỉnh sửa hoặc upload ảnh mới nha.", ephemeral=True)
            return
        request = edit_idea or "Chỉnh sửa draft theo ảnh tham khảo mới."
        if edit_image_desc:
            request += "\n\nẢnh tham khảo mới: " + edit_image_desc
        old_draft = self.view.draft
        history = list(self.view.history) + [
            {"role": "assistant", "content": json.dumps(old_draft, ensure_ascii=False)},
            {
                "role": "user",
                "content": (
                    "Chỉnh sửa draft hiện tại theo yêu cầu sau. Giữ nguyên tên scene trừ khi "
                    "yêu cầu đổi tên rõ ràng. Trả lại đúng một JSON object theo schema đã hướng dẫn.\n\n"
                    + request
                ),
            },
        ]
        state = await get_state(self.view.channel_id, self.view.uid)
        current = resolve_state(state)
        if self.view.base:
            base_scene = f"{self.view.base['name']}: {self.view.base['desc']}"
            references = _base_reference(self.view.base)
        else:
            base_scene = f"{current['label']}: {current['desc']}"
            references = await reference_catalog(self.view.uid)
        err, draft = await scene_ai.generate_draft(
            self.view.idea,
            bot_name=_bot_name(),
            base_scene=base_scene,
            image_desc=self.view.image_desc,
            references=references,
            tool_references=await reference_catalog(self.view.uid, include_custom=True),
            nsfw=nsfw,
            status_cb=status,
            history=history,
        )
        if err:
            await it.edit_original_response(content=None, embed=self.view._embed(), view=self.view)
            await it.followup.send(err, ephemeral=True)
            return
        ignore_cid = (
            self.view.base.get("id")
            if self.view.base and self.view.base.get("source") == "custom"
            else None
        )
        draft["name"] = _unique_scene_name(state["custom"], draft["name"], ignore_cid=ignore_cid)
        self.view.history = history
        self.view.draft = draft
        await it.edit_original_response(content=None, embed=self.view._embed(), view=self.view)


async def start_ai_draft(message, idea):
    uid = message.author.id
    idea = " ".join(str(idea or "").split())
    from outfits import _message_image
    image_bytes, image_mime, image_err = await _message_image(message)
    if image_err:
        await message.channel.send(image_err)
        return
    if not idea and not image_bytes:
        await message.channel.send(
            f"Dùng: `{config.BOT_PREFIX} scene ai <ý tưởng>` (có thể đính kèm ảnh). "
            "AI có web search/fetch (Jina) và đọc được cả preset custom của bạn; "
            "VD: `!scene ai quán cà phê mưa tối, đèn vàng`."
        )
        return
    ok, wait = _ai_cooldown(uid)
    if not ok:
        await message.channel.send(f"Đợi {wait}s nữa rồi thử lại nha.")
        return
    status_lines = []

    def status_embed(stage, detail):
        line = _ai_status_text(stage, detail)
        if not status_lines or status_lines[-1] != line:
            status_lines.append(line)
        return _ai_status_embed(stage, detail, status_lines)

    msg = await message.channel.send(embed=status_embed("think", "Đã nhận yêu cầu, đang xử lý..."))
    nsfw = await _channel_nsfw_from_it(message)
    image_desc = ""
    if image_bytes:
        await msg.edit(embed=status_embed("think", "Đang phân tích ảnh tham khảo..."))
        err, image_desc = await scene_ai.describe_image(image_bytes, image_mime, nsfw=nsfw)
        if err:
            await msg.edit(content=err, embed=None)
            return
    state = await get_state(message.channel.id, uid)
    base = resolve_state(state)

    async def status(stage, detail):
        try:
            await msg.edit(embed=status_embed(stage, detail))
        except Exception:
            pass

    err, draft = await scene_ai.generate_draft(
        idea,
        bot_name=_bot_name(),
        base_scene=f"{base['label']}: {base['desc']}",
        image_desc=image_desc,
        references=await reference_catalog(uid),
        tool_references=await reference_catalog(uid, include_custom=True),
        nsfw=nsfw,
        status_cb=status,
    )
    if err:
        await msg.edit(content=err, embed=None)
        return
    draft["name"] = _unique_scene_name(state["custom"], draft["name"])
    await msg.edit(
        content=None,
        embed=_scene_ai_embed(draft, idea),
        view=SceneAIDraftView(message.channel.id, uid, idea, draft, image_desc=image_desc),
    )


class AddSceneModal(discord.ui.Modal, title="Thêm preset scene"):
    name = discord.ui.TextInput(
        label="Tên preset",
        placeholder="VD: Phòng ký túc xá",
        max_length=MAX_NAME,
    )
    desc = discord.ui.TextInput(
        label="Mô tả toàn bộ scene",
        style=discord.TextStyle.paragraph,
        placeholder="Địa điểm, thời gian, không khí, ánh sáng, âm thanh, người/NPC, đồ vật...",
        max_length=MAX_DESC,
    )

    def __init__(self, view):
        super().__init__()
        self.panel = view

    async def on_submit(self, it):
        await it.response.defer()
        err, _cid = await add_custom(self.panel.channel_id, self.panel.uid, str(self.name), str(self.desc))
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        await _refresh_panel(it, self.panel.message, self.panel.channel_id)


class EditSceneModal(discord.ui.Modal, title="Sửa preset scene"):
    name = discord.ui.TextInput(label="Tên preset", max_length=MAX_NAME)
    desc = discord.ui.TextInput(
        label="Mô tả toàn bộ scene",
        style=discord.TextStyle.paragraph,
        placeholder="Cả scene hiện tại, không chỉ phần vừa đổi...",
        max_length=MAX_DESC,
    )

    def __init__(self, view, item):
        super().__init__()
        self.panel = view
        self.cid = item["id"]
        self.name.default = item["name"]
        self.desc.default = item["desc"]

    async def on_submit(self, it):
        await it.response.defer()
        err = await edit_custom(self.panel.channel_id, self.panel.uid, self.cid, str(self.name), str(self.desc))
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        await _refresh_panel(it, self.panel.message, self.panel.channel_id)


class TempSceneModal(discord.ui.Modal, title="Đặt scene tạm"):
    desc = discord.ui.TextInput(
        label="Mô tả toàn bộ scene",
        style=discord.TextStyle.paragraph,
        placeholder="Địa điểm, thời gian, không khí, ánh sáng, âm thanh, người/NPC, đồ vật...",
        max_length=MAX_DESC,
    )

    def __init__(self, view, default=""):
        super().__init__()
        self.panel = view
        if default:
            self.desc.default = default

    async def on_submit(self, it):
        await it.response.defer()
        err = await set_temp(self.panel.channel_id, str(self.desc), self.panel.uid)
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        await _refresh_panel(it, self.panel.message, self.panel.channel_id)


class SaveTempSceneModal(discord.ui.Modal, title="Lưu cảnh tạm thành preset"):
    name = discord.ui.TextInput(label="Tên preset", placeholder="Nhập tên cho cảnh tạm", max_length=MAX_NAME)
    def __init__(self, view, desc, default_name=""):
        super().__init__(); self.panel = view; self.desc = desc
        if default_name: self.name.default = default_name
    async def on_submit(self, it):
        await it.response.defer()
        err, _cid = await add_custom(self.panel.channel_id, self.panel.uid, str(self.name), self.desc)
        if err: await it.followup.send(err, ephemeral=True); return
        await it.followup.send(f"Đã lưu thành preset **{str(self.name).strip()}**.", ephemeral=True)
        await _refresh_panel(it, self.panel.message, self.panel.channel_id)

class ConfirmDeleteView(discord.ui.View):
    def __init__(self, panel, cid):
        super().__init__(timeout=60)
        self.panel = panel
        self.cid = cid

    @discord.ui.button(label="Xoá luôn", style=discord.ButtonStyle.danger)
    async def yes(self, it, button):
        await it.response.defer()
        err = await delete_custom(self.panel.channel_id, self.panel.uid, self.cid)
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        await it.edit_original_response(content="Đã xoá preset scene.", embed=None, view=None)
        await _refresh_panel(it, self.panel.message, self.panel.channel_id)

    @discord.ui.button(label="Thôi", style=discord.ButtonStyle.secondary)
    async def no(self, it, button):
        await it.response.edit_message(content="Đã huỷ.", embed=None, view=None)


class SceneView(discord.ui.View):
    def __init__(self, channel_id, uid, state, back_view=None, page=0):
        super().__init__(timeout=180)
        self.channel_id = channel_id
        self.uid = uid
        self.message = None
        self.back_view = back_view
        total = len(scene_catalog(state))
        self.page = _clamp_page(page, total)
        self.add_item(SceneSelect(channel_id, uid, state, page=self.page))
        pages = _page_count(total)
        if pages > 1:
            prev = discord.ui.Button(label="◀ Trang trước", style=discord.ButtonStyle.secondary, disabled=self.page <= 0, row=3)
            prev.callback = self._prev_page
            self.add_item(prev)
            nxt = discord.ui.Button(label="Trang sau ▶", style=discord.ButtonStyle.secondary, disabled=self.page >= pages - 1, row=3)
            nxt.callback = self._next_page
            self.add_item(nxt)
        if resolve_state(state).get("source") == "temp":
            save = discord.ui.Button(label="Lưu preset", emoji="💾", style=discord.ButtonStyle.success, row=2)
            save.callback = self._save_temp
            self.add_item(save)
        for label, emoji, style, callback in (
            ("Thêm", "➕", discord.ButtonStyle.success, self._add),
            ("Sửa", "✏️", discord.ButtonStyle.primary, self._edit),
            ("Temp", "⚡", discord.ButtonStyle.secondary, self._temp),
            ("Xoá", "🗑️", discord.ButtonStyle.danger, self._delete),
            ("Reset", "↩️", discord.ButtonStyle.secondary, self._reset),
            ("Đóng", "✖️", discord.ButtonStyle.secondary, self._close),
        ):
            button = discord.ui.Button(label=label, emoji=emoji, style=style)
            button.callback = callback
            self.add_item(button)
        b = discord.ui.Button(label="AI tạo", emoji="🪄", style=discord.ButtonStyle.success, row=2)
        b.callback = self._ai
        self.add_item(b)
        b = discord.ui.Button(label="AI sửa", emoji="🛠️", style=discord.ButtonStyle.secondary, row=2)
        b.callback = self._ai_edit
        self.add_item(b)
        if self.back_view:
            back = discord.ui.Button(label="↩️ Quay lại cấu hình", style=discord.ButtonStyle.secondary)
            back.callback = self._back_config
            self.add_item(back)

    async def _change_page(self, it, delta):
        state = await get_state(self.channel_id, self.uid)
        self.page = _clamp_page(self.page + delta, len(scene_catalog(state)))
        await self._refresh_view(it)

    async def _prev_page(self, it):
        await self._change_page(it, -1)

    async def _next_page(self, it):
        await self._change_page(it, 1)

    async def _refresh_view(self, it):
        state = await get_state(self.channel_id, self.uid)
        view = SceneView(self.channel_id, self.uid, state, back_view=self.back_view, page=self.page)
        view.message = it.message
        await it.response.edit_message(embed=_panel_embed(state), view=view)

    async def _add(self, it):
        await it.response.send_modal(AddSceneModal(self))

    async def _edit(self, it):
        state = await get_state(self.channel_id, self.uid)
        current = resolve_state(state)
        if current["source"] == "custom":
            item = next((x for x in state["custom"] if x["id"] == current["id"]), None)
            if not item:
                await it.response.send_message("Không tìm thấy preset scene.", ephemeral=True)
                return
            await it.response.send_modal(EditSceneModal(self, item))
            return
        if current["source"] == "temp":
            await it.response.send_modal(TempSceneModal(self, current["desc"]))
            return
        await it.response.send_message(
            "Preset gốc không sửa được. Bấm **Thêm** để tạo bản sao, hoặc **Temp** để sửa cảnh tạm.",
            ephemeral=True,
        )

    async def _temp(self, it):
        state = await get_state(self.channel_id, self.uid)
        current = resolve_state(state)
        default = current["desc"] if current["source"] == "temp" else ""
        await it.response.send_modal(TempSceneModal(self, default))

    async def _save_temp(self, it):
        state = await get_state(self.channel_id, self.uid)
        current = resolve_state(state)
        if current.get("source") != "temp":
            await it.response.send_message("Hiện không phải cảnh tạm để lưu.", ephemeral=True)
            return
        default = "" if current.get("label") == "Temp" else current.get("label", "")
        await it.response.send_modal(SaveTempSceneModal(self, current["desc"], default))

    async def _delete(self, it):
        state = await get_state(self.channel_id, self.uid)
        current = resolve_state(state)
        if current["source"] != "custom":
            await it.response.send_message("Chỉ xoá được preset scene tự chọn của bạn thôi.", ephemeral=True)
            return
        await it.response.send_message(
            f"Xoá preset scene **{current['label']}**?",
            view=ConfirmDeleteView(self, current["id"]),
            ephemeral=True,
        )

    async def _ai(self, it):
        if it.user.id != self.uid:
            await it.response.send_message("Không phải scene panel của bạn nha.", ephemeral=True)
            return
        await it.response.send_modal(SceneAIDraftModal(self))

    async def _ai_edit(self, it):
        if it.user.id != self.uid:
            await it.response.send_message("Không phải scene panel của bạn nha.", ephemeral=True)
            return
        choices = await ai_base_choices(self.uid)
        if not choices:
            await it.response.send_message("Không có preset scene nền nào để AI sửa.", ephemeral=True)
            return
        await it.response.send_message(
            "Chọn preset scene nền để AI sửa:",
            view=SceneAIBaseSelectView(self, choices),
            ephemeral=True,
        )

    async def _reset(self, it):
        await reset(self.channel_id, self.uid)
        await self._refresh_view(it)

    async def _close(self, it):
        await it.response.edit_message(view=None)

    async def _back_config(self, it):
        if not self.back_view:
            return
        await it.response.edit_message(embed=self.back_view.render_embed(), view=self.back_view)


async def open_panel(interaction, back_view=None):
    uid = interaction.user.id
    state = await get_state(interaction.channel.id, uid)
    view = SceneView(interaction.channel.id, uid, state, back_view=back_view)
    view.message = interaction.message
    await interaction.response.edit_message(embed=_panel_embed(state), view=view)
    return view


async def send_panel(message):
    uid = message.author.id
    state = await get_state(message.channel.id, uid)
    view = SceneView(message.channel.id, uid, state)
    view.message = await message.channel.send(embed=_panel_embed(state), view=view)


async def handle(message, arg=""):
    arg = (arg or "").strip()
    if arg.lower() == "ai" or arg.lower().startswith("ai "):
        await start_ai_draft(message, arg[3:].strip())
        return
    await send_panel(message)
