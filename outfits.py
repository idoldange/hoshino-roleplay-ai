"""Outfit presets + panel cho Hoshino."""

import json, re, time, unicodedata, uuid
from pathlib import Path
import discord
import config
from client import db
import outfit_ai
from affection import affection
from logger import logger

SETTING_KEY = "outfit:state"
SCENE_SETTING_KEY = "outfit:scene_state"
DEFAULT_KEY = "abydos"
MAX_CUSTOM, MAX_NAME, MAX_SELECT = 100, 30, 25
LOT_LUST_REQUIRED = 4
LOT_BOND_REQUIRED = 20
MAX_SCENE = 300
SCENE_TTL_SECONDS = 6 * 3600

PRESETS = json.loads(
    (Path(__file__).parent / "outfits" / "presets.json").read_text(encoding="utf-8")
)

NSFW_PRESET_KEYS = {k for k, p in PRESETS.items() if isinstance(p, dict) and p.get("nsfw")}

def is_nsfw_preset(key):
    return key in NSFW_PRESET_KEYS

GIFT_PRESETS = {
    "lingerie": {
        "name": "Lingerie",
        "desc": "Chỉ mặc bộ lingerie đen ren: bra ren mỏng có gọng, dây vai mảnh + quần lót ren đồng bộ; không mặc sơ mi, harness, chân váy, tất, giày; chân trần. Tóc hồng dài tới đùi buộc hai phần bằng kẹp đỏ, răng nanh phải, mắt dị sắc; halo hồng.",
    },
}


def _page_count(total, size=MAX_SELECT):
    return max(1, (int(total) + int(size) - 1) // int(size))


def _clamp_page(page, total, size=MAX_SELECT):
    return max(0, min(int(page or 0), _page_count(total, size) - 1))


def _outfit_option_total(state, nsfw=False):
    n = sum(1 for p in PRESETS.values() if not (isinstance(p, dict) and p.get("nsfw") and not nsfw))
    return n + len((state or {}).get("custom", []))


async def ensure_gift_preset(uid, key, equip=False):
    spec = GIFT_PRESETS.get(key)
    if not spec:
        return None
    name = sanitize(spec["name"], MAX_NAME)
    desc = sanitize(spec["desc"])
    state = await get_state(uid)
    if any(_key(c["name"]) == _key(name) for c in state.get("custom", [])):
        return "exists"
    if len(state.get("custom", [])) >= MAX_CUSTOM:
        return f"Tủ đồ đã đủ {MAX_CUSTOM} preset, xoá bớt một preset rồi tặng lại nhé."
    err, _cid = await add_custom(uid, name, desc, equip=equip)
    return err


# Outfit unlock helpers

def _unlock_spec(preset):
    raw = (preset or {}).get("unlock")
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key in ("bond", "lust"):
        value = raw.get(key)
        if value is None:
            continue
        try:
            value = float(value)
        except (TypeError, ValueError):
            continue
        if value > 0:
            out[key] = value
    return out

def _fmt_threshold(value):
    value = float(value)
    return str(int(value)) if value.is_integer() else f"{value:g}"

def _unlock_text(preset):
    if (preset or {}).get("locked"):
        return "Preset này đang khóa."
    spec = _unlock_spec(preset)
    parts = []
    if "bond" in spec:
        parts.append(f"Bond {_fmt_threshold(spec['bond'])}")
    if "lust" in spec:
        parts.append(f"Lust {_fmt_threshold(spec['lust'])}")
    return "Cần " + " + ".join(parts) if parts else ""

def _check_preset_lock(preset, bond, lust):
    if (preset or {}).get("locked"):
        return True, "Preset này đang khóa."
    spec = _unlock_spec(preset)
    missing = []
    if "bond" in spec and bond < spec["bond"]:
        missing.append(f"Bond {_fmt_threshold(spec['bond'])} (hiện {bond:.1f})")
    if "lust" in spec and lust < spec["lust"]:
        missing.append(f"Lust {_fmt_threshold(spec['lust'])} (hiện {int(lust)})")
    if missing:
        return True, "Cần " + " + ".join(missing) + " để mở khóa."
    return False, ""

async def preset_lock_map(uid):
    bond = float(affection.get_bond(int(uid)) or 0)
    lust = int(await affection.get_lust_level(int(uid)) or 0)
    state = await get_state(uid)
    unlocked = set(state.get("unlocked") or [])
    result = {}
    for key, preset in PRESETS.items():
        if key in unlocked:
            locked, reason = False, ""
        else:
            locked, reason = _check_preset_lock(preset, bond, lust)
        result[key] = {
            "locked": locked,
            "reason": reason,
            "unlock": _unlock_text(preset),
        }
    return result

_tool_last = {}
_ai_last = {}
AI_COOLDOWN_SECONDS = 15
_scene_outfits = {}

_SCENE_TAG_RE = re.compile(
    r"<(?P<set_tag>outfit_scene|scene_outfit)>(?P<body>.*?)</(?P=set_tag)\s*>"
    r"|<(?P<reset_tag>outfit_reset|scene_outfit_reset)\s*/?>",
    re.IGNORECASE | re.DOTALL,
)
_UNCLOSED_SCENE_RE = re.compile(
    r"<(?:outfit_scene|scene_outfit)\b.*$",
    re.IGNORECASE | re.DOTALL,
)

def sanitize(text, limit=None):
    text = str(text or "").replace("<", "").replace(">", "")
    text = " ".join(text.split()).strip()
    return text[:limit] if limit else text

def _key(text):
    text = str(text or "").replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFD", text)
    return " ".join("".join(c for c in text if unicodedata.category(c) != "Mn").lower().split())

def _prune_scene(now=None):
    now = time.time() if now is None else now
    for cid, item in list(_scene_outfits.items()):
        if now - float(item.get("updated_at") or 0) > SCENE_TTL_SECONDS:
            _scene_outfits.pop(cid, None)

async def load_scene_outfits():
    """Load persisted per-channel scene outfits from DB."""
    try:
        rows = await db.get_channel_settings_by_key(SCENE_SETTING_KEY)
    except Exception:
        logger.exception("Không tải được trang phục theo cảnh từ DB")
        return
    now = time.time()
    loaded = {}
    for cid, raw in rows:
        try:
            item = json.loads(raw)
        except Exception:
            continue
        if not isinstance(item, dict):
            continue
        desc = sanitize(item.get("desc"), MAX_SCENE)
        updated_at = float(item.get("updated_at") or 0)
        if not desc or now - updated_at > SCENE_TTL_SECONDS:
            continue
        entry = {"desc": desc, "updated_at": updated_at or now, "turn_id": item.get("turn_id")}
        name = sanitize(item.get("name"), 70)
        if name:
            entry["name"] = name
        loaded[int(cid)] = entry
    _scene_outfits.clear()
    _scene_outfits.update(loaded)
    logger.info("Đã tải %d trang phục theo cảnh từ DB", len(_scene_outfits))

async def _persist_scene_outfit(channel_id):
    cid = int(channel_id)
    item = _scene_outfits.get(cid)
    try:
        if item is None:
            await db.delete_channel_setting(cid, SCENE_SETTING_KEY)
        else:
            await db.set_channel_setting(cid, SCENE_SETTING_KEY, json.dumps(item, ensure_ascii=False))
    except Exception:
        logger.exception("Không lưu được trang phục theo cảnh channel=%s", cid)

def get_scene_outfit(channel_id):
    if channel_id is None:
        return None
    _prune_scene()
    return _scene_outfits.get(int(channel_id))

async def set_scene_outfit(channel_id, desc, turn_id=None, name=None):
    if channel_id is None:
        return None
    desc = sanitize(desc, MAX_SCENE)
    if not desc:
        await reset_scene_outfit(channel_id)
        return None
    old = _scene_outfits.get(int(channel_id)) or {}
    entry = {
        "desc": desc,
        "updated_at": time.time(),
        "turn_id": turn_id if turn_id is not None else old.get("turn_id"),
    }
    final_name = sanitize(name, 70) if name is not None else sanitize(old.get("name"), 70)
    if final_name:
        entry["name"] = final_name
    _scene_outfits[int(channel_id)] = entry
    await _persist_scene_outfit(channel_id)
    return desc

async def reset_scene_outfit(channel_id):
    if channel_id is None:
        return False
    removed = _scene_outfits.pop(int(channel_id), None) is not None
    await _persist_scene_outfit(channel_id)
    return removed

async def set_scene_default(channel_id, turn_id=None):
    """Đưa outfit theo cảnh về preset mặc định của nhân vật."""
    if channel_id is None:
        return None
    desc = PRESETS[DEFAULT_KEY]["desc"]
    _scene_outfits[int(channel_id)] = {
        "desc": desc,
        "updated_at": time.time(),
        "turn_id": turn_id,
    }
    await _persist_scene_outfit(channel_id)
    return desc

def scene_prompt_block(channel_id):
    item = get_scene_outfit(channel_id)
    if not item:
        return ""
    return (
        "<outfit>\n"
        "Trang phục hiện tại (theo cảnh, ưu tiên hơn mô tả cũ):\n"
        f"{item['desc']}\n"
        "</outfit>\n"
        "[Giữ nguyên trang phục này cho các lượt tiếp theo; chỉ đổi khi cảnh thay đổi thật "
        "hoặc có tag reset. Khi cập nhật, ghi TOÀN BỘ bộ đồ đang mặc, không chỉ phần vừa thay đổi. Nếu một phần không mặc gì, ghi rõ 'không mặc ...'; nếu khỏa thân hoàn toàn ghi rõ 'đang khỏa thân hoàn toàn'.]"
    )

async def apply_scene_outfit_tags(text, channel_id, turn_id=None, apply=True, uid=None):
    changed = False
    actions = []

    def _replace(match):
        nonlocal changed
        changed = True
        if not apply:
            return ""
        actions.append(match.group("body"))
        return ""

    cleaned = _SCENE_TAG_RE.sub(_replace, text or "")
    cleaned = _UNCLOSED_SCENE_RE.sub("", cleaned)

    for body in actions:
        if body is not None:
            await set_scene_outfit(channel_id, body, turn_id=turn_id)
            continue
        # Reset: nếu đang có scene thì đưa scene về Abydos; nếu không có scene
        # thì đổi luôn preset đã lưu về Abydos để custom cũ (vd. mecha) không quay lại.
        if get_scene_outfit(channel_id):
            await set_scene_default(channel_id, turn_id=turn_id)
        elif uid is not None:
            err, _ = await set_preset(uid, DEFAULT_KEY, allow_locked=True)
            if err:
                await set_scene_default(channel_id, turn_id=turn_id)
        else:
            await set_scene_default(channel_id, turn_id=turn_id)

    return cleaned, changed

def _default_state():
    return {"current": {"type":"preset","key":DEFAULT_KEY}, "custom":[], "unlocked":[]}

async def get_state(uid):
    raw = await db.get_setting(uid, SETTING_KEY)
    try: state = json.loads(raw) if raw else {}
    except Exception: state = {}
    if not isinstance(state, dict): state = {}
    custom = []
    for item in (state.get("custom") if isinstance(state.get("custom"), list) else [])[:MAX_CUSTOM]:
        if not isinstance(item, dict): continue
        cid, name, desc = str(item.get("id") or "").strip(), sanitize(item.get("name"), MAX_NAME), sanitize(item.get("desc"))
        if cid and name and desc:
            custom.append({"id":cid,"name":name,"desc":desc,"created_at":item.get("created_at") or 0})
    current = state.get("current") if isinstance(state.get("current"), dict) else {"type":"preset","key":DEFAULT_KEY}
    unlocked = [k for k in (state.get("unlocked") or []) if k in PRESETS]
    return {"current":current,"custom":custom,"unlocked":unlocked}

async def save_state(uid, state):
    await db.set_setting(uid, SETTING_KEY, json.dumps(state, ensure_ascii=False, separators=(",",":")))

def find_preset(text):
    n = _key(text)
    for k, p in PRESETS.items():
        if n and n in (_key(k), _key(p["name"])): return k
    return None

def find_custom(state, text):
    n = _key(text)
    for c in state.get("custom", []):
        if n in (_key(c["id"]), _key(c["name"])): return c
    return None

async def reset_nsfw_for_sfw(uid, nsfw):
    if nsfw:
        return False
    state = await get_state(uid)
    cur = state.get("current") or {}
    if cur.get("type") == "preset" and is_nsfw_preset(cur.get("key")):
        await set_preset(uid, DEFAULT_KEY, allow_locked=True)
        return True
    return False

def resolve_state(state):
    cur = state.get("current") or {}
    if cur.get("type") == "inline":
        d = sanitize(cur.get("desc"))
        if d:
            return {
                "label": sanitize(cur.get("name"), MAX_NAME) or "Temp",
                "desc": d,
                "source": "inline",
                "key": None,
                "id": None,
            }
    if cur.get("type") == "custom":
        cid = str(cur.get("id") or "")
        for c in state.get("custom", []):
            if c["id"] == cid: return {"label":c["name"],"desc":c["desc"],"source":"custom","key":None,"id":cid}
    key = cur.get("key") if cur.get("key") in PRESETS else DEFAULT_KEY
    p = PRESETS[key]
    return {"label":p["name"],"desc":p["desc"],"source":"preset","key":key,"id":None}

async def get_current(uid): return resolve_state(await get_state(uid))

async def set_preset(uid, key, allow_locked=False, nsfw=None):
    p = PRESETS.get(key)
    if not p: return "Preset không tồn tại.", ""
    if nsfw is False and is_nsfw_preset(key):
        return "Preset này chỉ dùng trong kênh NSFW.", ""
    s = await get_state(uid)
    unlocked = key in set(s.get("unlocked") or [])
    if not allow_locked and not unlocked and (p.get("locked") or _unlock_spec(p)):
        bond = float(affection.get_bond(int(uid)) or 0)
        lust = int(await affection.get_lust_level(int(uid)) or 0)
        locked, reason = _check_preset_lock(p, bond, lust)
        if locked: return reason, ""
    s["current"] = {"type":"preset","key":key}; await save_state(uid,s)
    return None, p["name"]

async def unlock_preset(uid, key):
    """Model đã đổi được preset này trong roleplay -> mở khóa vĩnh viễn cho user."""
    p = PRESETS.get(key)
    if not p or not (p.get("locked") or _unlock_spec(p)): return False
    s = await get_state(uid)
    if key in set(s.get("unlocked") or []): return False
    s["unlocked"] = [*(s.get("unlocked") or []), key]
    await save_state(uid,s)
    return True

async def set_custom(uid, cid):
    s = await get_state(uid)
    if any(c["id"] == cid for c in s["custom"]):
        s["current"] = {"type":"custom","id":cid}; await save_state(uid,s); return None
    return "Không tìm thấy preset tự chọn."

async def set_inline(uid, desc):
    desc = sanitize(desc)
    if not desc: return "Mô tả trang phục trống."
    s = await get_state(uid); s["current"] = {"type":"inline","desc":desc}; await save_state(uid,s)
    return None

async def add_custom(uid, name, desc, equip=True):
    name, desc = sanitize(name, MAX_NAME), sanitize(desc)
    if not name or not desc: return "Tên và mô tả không được trống.", ""
    s = await get_state(uid)
    if len(s["custom"]) >= MAX_CUSTOM: return f"Tủ đồ đã đủ {MAX_CUSTOM} preset, xoá bớt trước nhé.", ""
    if any(_key(c["name"]) == _key(name) for c in s["custom"]): return "Tên preset này đã có rồi.", ""
    cid = uuid.uuid4().hex[:8]
    s["custom"].append({"id":cid,"name":name,"desc":desc,"created_at":int(time.time())})
    if equip:
        s["current"] = {"type":"custom","id":cid}
    await save_state(uid,s)
    return None, cid

async def edit_custom(uid, cid, name, desc):
    name, desc = sanitize(name, MAX_NAME), sanitize(desc)
    if not name or not desc: return "Tên và mô tả không được trống."
    s = await get_state(uid)
    for c in s["custom"]:
        if c["id"] == cid:
            if any(x["id"] != cid and _key(x["name"]) == _key(name) for x in s["custom"]): return "Tên preset này đã có rồi."
            c["name"], c["desc"] = name, desc; await save_state(uid,s); return None
    return "Không tìm thấy preset tự chọn."

async def delete_custom(uid, cid):
    s = await get_state(uid); before = len(s["custom"])
    s["custom"] = [c for c in s["custom"] if c["id"] != cid]
    if len(s["custom"]) == before: return "Không tìm thấy preset tự chọn."
    if (s.get("current") or {}).get("id") == cid: s["current"] = {"type":"preset","key":DEFAULT_KEY}
    await save_state(uid,s); return None

async def reset(uid):
    s = await get_state(uid); s["current"] = {"type":"preset","key":DEFAULT_KEY}; await save_state(uid,s)

async def build_prompt_block(uid, channel_id=None, nsfw=True):
    if not nsfw:
        await reset_nsfw_for_sfw(uid, nsfw)
    scene = scene_prompt_block(channel_id)
    if scene:
        return scene
    c = await get_current(uid)
    return (
        "<outfit>\nTrang phục hiện tại: " + c["label"] + "\nMô tả: " + c["desc"] + "\n</outfit>"
    )

async def _auto_name(state):
    used = {_key(c["name"]) for c in state["custom"]}; n = 1
    while _key(f"Tự chọn {n}") in used: n += 1
    return f"Tự chọn {n}"

def _unique_ai_name(state, name, ignore_cid=None):
    base = sanitize(name, MAX_NAME) or "AI Outfit"
    used = {_key(c["name"]) for c in state.get("custom", []) if c.get("id") != ignore_cid}
    used |= {_key(p["name"]) for p in PRESETS.values()}
    used |= {_key(k) for k in PRESETS}
    if _key(base) not in used:
        return base
    n = 2
    while True:
        suffix = f" {n}"
        cut = max(1, MAX_NAME - len(suffix))
        candidate = (base[:cut].rstrip() + suffix)[:MAX_NAME]
        if _key(candidate) not in used:
            return candidate
        n += 1

async def quick_set(uid, desc):
    desc = sanitize(desc)
    if not desc: return "Sensei chưa nhập mô tả. Ghi từ đầu đến chân: tóc, áo, váy/quần, tất/giày, phụ kiện, màu/chất liệu, lót nếu có."
    s = await get_state(uid)
    for c in s["custom"]:
        if c["desc"] == desc:
            s["current"] = {"type":"custom","id":c["id"]}; await save_state(uid,s); return _outfit_status(c["name"], c["desc"], "Đã mặc lại")
    if len(s["custom"]) >= MAX_CUSTOM:
        await set_inline(uid, desc); return "Đã đổi trang phục tạm (tủ đồ đã đầy, chưa lưu preset)." + chr(10) + "👗 " + sanitize(desc, 900)
    name = await _auto_name(s); err, _ = await add_custom(uid, name, desc)
    return err or _outfit_status(name, desc, "Đã lưu và mặc")


async def reference_catalog(uid, nsfw=False, include_custom=False):
    """Một preset mặc định khi chưa gọi tool; full catalog khi include_custom=True."""
    if not include_custom:
        preset = PRESETS.get(DEFAULT_KEY)
        if not isinstance(preset, dict):
            return ""
        if preset.get("nsfw") and not nsfw:
            return ""
        return f"- [preset] {preset['name']} ({DEFAULT_KEY}): {sanitize(preset['desc'], 700)}"
    lines = []
    for key, preset in PRESETS.items():
        if not isinstance(preset, dict):
            continue
        if preset.get("nsfw") and not nsfw:
            continue
        if preset.get("locked"):
            continue
        lines.append(f"- [preset] {preset['name']} ({key}): {sanitize(preset['desc'], 700)}")
    state = await get_state(uid)
    for item in state.get("custom", []):
        lines.append(f"- [custom] {item['name']} (custom:{item['id']}): {sanitize(item['desc'], 700)}")
    return "\n".join(lines)[:8000]


def _base_reference(base):
    if not base:
        return ""
    kind = "preset" if base.get("source") == "preset" else "custom"
    ident = base.get("key") if kind == "preset" else base.get("id")
    return f"- [{kind}] {sanitize(base.get('name'), MAX_NAME)} ({ident}): {sanitize(base.get('desc'), 700)}"


async def ai_base_choices(uid, nsfw=False):
    state = await get_state(uid)
    locks = await preset_lock_map(uid)
    choices = []
    for key, preset in PRESETS.items():
        if not isinstance(preset, dict):
            continue
        if preset.get("nsfw") and not nsfw:
            continue
        if (locks.get(key) or {}).get("locked") or preset.get("locked"):
            continue
        choices.append({"source": "preset", "key": key, "name": preset["name"], "desc": preset["desc"]})
    for item in state.get("custom", []):
        choices.append({"source": "custom", "id": item["id"], "name": item["name"], "desc": item["desc"]})
    return choices

async def available_outfits(uid, nsfw=False):
    """Enum trang phuc cho tool cua model (preset + preset tu chon), cap nhat realtime."""
    state = await get_state(uid)
    return [
        *(k for k in PRESETS if nsfw or not is_nsfw_preset(k)),
        *(c["name"] for c in state["custom"]),
    ]

async def tool_set_outfit(uid, args, nsfw=False):
    now = time.time()
    if now - _tool_last.get(uid, 0) < 20: return "Vừa đổi trang phục xong, đừng đổi liên tục."
    outfit = str(args.get("outfit") or "").strip()
    name, desc = sanitize(args.get("name"), MAX_NAME), sanitize(args.get("description"))

    if outfit:
        key = find_preset(outfit)
        if key:
            if is_nsfw_preset(key) and not nsfw:
                return "Preset này chỉ dùng trong kênh NSFW."
            err, label = await set_preset(uid, key, allow_locked=True, nsfw=nsfw)
            if err: return err
            await unlock_preset(uid, key)
            _tool_last[uid] = now; c = await get_current(uid); return _outfit_status(label, c["desc"])
        item = find_custom(await get_state(uid), outfit)
        if item:
            err = await set_custom(uid, item["id"])
            if err: return err
            _tool_last[uid] = now; return _outfit_status(item["name"], item["desc"])
        return "Trang phục không có trong danh sách. Dùng đúng giá trị trong enum 'outfit'."

    if not desc: return "Cần 'outfit' để mặc bộ có sẵn, hoặc 'description' để tạo/sửa bộ mới."

    state = await get_state(uid)
    target = find_custom(state, name) if name else None
    if not target:
        same = next((c for c in state["custom"] if c["desc"] == desc), None)
        if same: target = same
    if target:
        err = await edit_custom(uid, target["id"], target["name"], desc)
        if err: return err
        _tool_last[uid] = now; return _outfit_status(target["name"], desc, "Đã cập nhật và mặc lại")
    if name and find_preset(name): return "Tên này trùng preset có sẵn, chọn trong enum 'outfit' thay vì tạo mới."
    if not name: name = await _auto_name(state)
    err, _cid = await add_custom(uid, name, desc)
    if err: return err
    _tool_last[uid] = now; return _outfit_status(name, desc, "Đã tạo và mặc")

async def _owner_ok(it, uid):
    if it.user.id != uid:
        await it.response.send_message("Tủ đồ này không phải của bạn nha.", ephemeral=True); return False
    return True

def _public_desc(desc, lust, bond=0):
    """An phan lot: mo khi Lust >= 4 hoac Bond >= 20."""
    try:
        bond = float(bond or 0)
    except (TypeError, ValueError):
        bond = 0.0
    if int(lust or 0) >= LOT_LUST_REQUIRED or bond >= LOT_BOND_REQUIRED:
        return desc
    i = desc.lower().find("lót:")
    return desc[:i].rstrip("; ").rstrip() if i >= 0 else desc

STATUS_DESC_LIMIT = 300

def _status_desc(desc):
    full = sanitize(desc, 900)
    if not full:
        return ""
    if len(full) <= STATUS_DESC_LIMIT:
        return full
    hint = f"… (xem đầy đủ: {config.BOT_PREFIX} outfit)"
    return full[:STATUS_DESC_LIMIT].rstrip() + hint

def _outfit_status(label, desc, verb="Đã đổi sang"):
    desc = _status_desc(desc)
    text = f"{verb} **{label}**."
    return text + ((chr(10) + "👗 " + desc) if desc else "")

def scene_outfit_status(channel_id, verb="Đã cập nhật trang phục theo cảnh"):
    item = get_scene_outfit(channel_id) or {}
    full_desc = sanitize(item.get("desc"), 900)
    if not full_desc:
        return verb + "."
    desc = _status_desc(full_desc)
    name = sanitize(item.get("name"), 70)
    if not name:
        return desc
    return f"{verb}: **{name}**"


def _short_desc(text, limit=3500):
    text = str(text or "")
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _ai_cooldown(uid):
    now = time.time()
    last = _ai_last.get(uid, 0)
    if now - last < AI_COOLDOWN_SECONDS:
        return False, int(AI_COOLDOWN_SECONDS - (now - last)) + 1
    _ai_last[uid] = now
    return True, 0

def _channel_nsfw(channel):
    if channel is None:
        return False
    if getattr(channel, "guild", None) is None:
        return True
    try:
        value = getattr(channel, "nsfw", False)
        if callable(value):
            value = value()
        if value:
            return True
    except Exception:
        pass
    try:
        fn = getattr(channel, "is_nsfw", None)
        if callable(fn):
            return bool(fn())
    except Exception:
        pass
    return False

def _is_image_attachment(a):
    ct = (getattr(a, "content_type", "") or "").lower()
    if ct.startswith("image/"):
        return True
    url = (getattr(a, "url", "") or "").split("?")[0].lower()
    return url.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif"))

async def _read_first_image(attachments):
    for a in attachments or []:
        if not _is_image_attachment(a):
            continue
        size = int(getattr(a, "size", 0) or 0)
        if size > 8 * 1024 * 1024:
            return None, None, "Ảnh tham khảo quá lớn (tối đa 8MB)."
        try:
            data = await a.read()
        except Exception:
            continue
        mime = (getattr(a, "content_type", "") or "image/jpeg").lower()
        if not mime.startswith("image/"):
            mime = "image/jpeg"
        return data, mime, None
    return None, None, None

async def _message_image(message):
    data, mime, err = await _read_first_image(getattr(message, "attachments", []) or [])
    if data or err:
        return data, mime, err
    ref = getattr(message, "reference", None)
    if ref is None:
        return None, None, None
    resolved = getattr(ref, "resolved", None)
    if resolved is None:
        mid = getattr(ref, "message_id", None)
        if mid:
            try:
                resolved = await message.channel.fetch_message(mid)
            except Exception:
                resolved = None
    if resolved is None:
        return None, None, None
    return await _read_first_image(getattr(resolved, "attachments", []) or [])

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
        title="🪄 AI đang tạo outfit",
        description=text,
        color=0xC77DFF,
    )


def _ai_embed(uid, draft, idea, base=None):
    base_line = ""
    if base:
        kind = "custom" if base.get("source") == "custom" else "mặc định"
        base_line = f"**Preset nền:** `{base['name']}` ({kind})\n\n"
    e = discord.Embed(
        title="🪄 AI Outfit Draft",
        description=(
            base_line
            + f"**Tên preset:** `{draft['name']}`\n\n"
            + f"**Mô tả:**\n{_short_desc(draft['description'], 3500)}"
        ),
        color=0xC77DFF,
    )
    footer = "Chưa lưu. Kiểm tra rồi bấm Lưu & mặc / Chỉ lưu."
    if base and base.get("source") == "custom":
        footer += " Có thể bấm Lưu đè để cập nhật preset nền."
    e.set_footer(text=footer + " AI có web search/fetch (Jina) và đọc preset khi cần.")
    return e


class AIBaseSelect(discord.ui.Select):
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
        placeholder = "Chọn preset nền để AI sửa..." if pages <= 1 else f"Chọn preset nền để AI sửa... (trang {self.page + 1}/{pages})"
        super().__init__(placeholder=placeholder, options=options)

    async def callback(self, it):
        if not await _owner_ok(it, self.panel.uid):
            return
        base = self.choices[int(self.values[0])]
        await it.response.send_modal(AIDraftModal(self.panel, base=base))


class AIBaseSelectView(discord.ui.View):
    def __init__(self, panel, choices, page=0):
        super().__init__(timeout=120)
        self.panel = panel
        self.choices = choices
        self.page = _clamp_page(page, len(choices))
        self.add_item(AIBaseSelect(panel, choices, page=self.page))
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
        if not await _owner_ok(it, self.panel.uid):
            return
        page = _clamp_page(self.page + delta, len(self.choices))
        await it.response.edit_message(view=AIBaseSelectView(self.panel, self.choices, page=page))

    async def _prev_page(self, it):
        await self._change_page(it, -1)

    async def _next_page(self, it):
        await self._change_page(it, 1)

    async def _cancel(self, it):
        if not await _owner_ok(it, self.panel.uid):
            return
        await it.response.edit_message(content="Đã huỷ chọn preset nền.", view=None)


class AIDraftView(discord.ui.View):
    def __init__(self, uid, idea, draft, image_desc="", panel=None, base=None):
        super().__init__(timeout=300)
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
        return _ai_embed(self.uid, self.draft, self.idea, base=self.base)

    async def _save_copy_name(self):
        if not (self.base and self.base.get("source") == "custom"):
            return self.draft["name"]
        state = await get_state(self.uid)
        return _unique_ai_name(state, self.draft["name"])

    async def overwrite_custom(self, it):
        if not await _owner_ok(it, self.uid):
            return
        if not (self.base and self.base.get("source") == "custom"):
            return
        await it.response.defer()
        err = await edit_custom(
            self.uid, self.base.get("id"), self.draft["name"], self.draft["description"]
        )
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        await self._refresh_outfit_panel(it)
        await it.edit_original_response(
            content=_outfit_status(self.draft["name"], self.draft["description"], "Đã ghi đè preset"),
            embed=None,
            view=None,
        )

    async def _refresh_outfit_panel(self, it):
        if self.panel is not None and getattr(self.panel, "message", None) is not None:
            await _refresh_panel(
                it, self.panel.message, self.uid,
                self.panel.back_view, self.panel.nsfw,
            )

    @discord.ui.button(label="Lưu & mặc", emoji="✅", style=discord.ButtonStyle.success)
    async def save_equip(self, it, button):
        if not await _owner_ok(it, self.uid):
            return
        await it.response.defer()
        name = await self._save_copy_name()
        err, _cid = await add_custom(self.uid, name, self.draft["description"], equip=True)
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        if getattr(it, "channel", None) is not None:
            await reset_scene_outfit(it.channel.id)
        await self._refresh_outfit_panel(it)
        await it.edit_original_response(content=_outfit_status(name, self.draft["description"], "Đã lưu và mặc"), embed=None, view=None)

    @discord.ui.button(label="Chỉ lưu", emoji="💾", style=discord.ButtonStyle.secondary)
    async def save_only(self, it, button):
        if not await _owner_ok(it, self.uid):
            return
        await it.response.defer()
        name = await self._save_copy_name()
        err, _cid = await add_custom(self.uid, name, self.draft["description"], equip=False)
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        await self._refresh_outfit_panel(it)
        await it.edit_original_response(content=f"Đã lưu **{name}** (chưa mặc).", embed=None, view=None)

    @discord.ui.button(label="Edit", emoji="✏️", style=discord.ButtonStyle.secondary)
    async def edit(self, it, button):
        if not await _owner_ok(it, self.uid):
            return
        await it.response.send_modal(AIDraftEditModal(self))

    @discord.ui.button(label="Tạo lại", emoji="🔁", style=discord.ButtonStyle.primary)
    async def regenerate(self, it, button):
        if not await _owner_ok(it, self.uid):
            return
        await it.response.defer()
        nsfw = _channel_nsfw(it.channel)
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

        state = await get_state(self.uid)
        current = resolve_state(state)
        if self.base:
            base_outfit = f"{self.base['name']}: {self.base['desc']}"
            references = _base_reference(self.base)
        else:
            base_outfit = f"{current['label']}: {current['desc']}"
            references = await reference_catalog(self.uid, nsfw)
        err, draft = await outfit_ai.generate_draft(
            self.idea, bot_name="Hoshino",
            base_outfit=base_outfit,
            image_desc=self.image_desc,
            references=references,
            tool_references=await reference_catalog(self.uid, nsfw, include_custom=True),
            nsfw=nsfw,
            status_cb=status,
        )
        if err:
            await it.followup.send(err, ephemeral=True)
            return
        ignore_cid = self.base.get("id") if self.base and self.base.get("source") == "custom" else None
        draft["name"] = _unique_ai_name(state, draft["name"], ignore_cid=ignore_cid)
        self.history = []
        self.draft = draft
        await it.edit_original_response(embed=self._embed(), view=self)

    @discord.ui.button(label="Huỷ", emoji="✖️", style=discord.ButtonStyle.danger)
    async def cancel(self, it, button):
        if not await _owner_ok(it, self.uid):
            return
        await it.response.edit_message(content="Đã huỷ draft.", embed=None, view=None)


class AIDraftModal(discord.ui.Modal, title="AI tạo preset trang phục"):
    def __init__(self, panel, base=None):
        super().__init__()
        self.panel = panel
        self.base = base
        self.idea = discord.ui.TextInput(
            placeholder="VD: áo hoodie đen, chân váy xám, tất đen, sneaker trắng...",
            required=False,
            style=discord.TextStyle.paragraph,
            max_length=1500,
        )
        self.file_input = discord.ui.FileUpload(required=False, max_values=1)
        self.add_item(
            discord.ui.Label(
                text="Ý tưởng",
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
            await it.response.send_message("Không phải tủ đồ của bạn nha.", ephemeral=True)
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
        idea = " ".join(str(self.idea.value or "").split())
        image_bytes, image_mime, image_err = await _read_first_image(
            getattr(self.file_input, "values", []) or []
        )
        if image_err:
            await it.edit_original_response(content=image_err, embed=None, view=None)
            return
        nsfw = _channel_nsfw(it.channel)
        image_desc = ""
        if image_bytes:
            await it.edit_original_response(embed=status_embed("think", "Đang phân tích ảnh tham khảo..."))
            err, image_desc = await outfit_ai.describe_image(image_bytes, image_mime, nsfw=nsfw)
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
        state = await get_state(self.panel.uid)
        current = resolve_state(state)
        if self.base:
            base_outfit = f"{self.base['name']}: {self.base['desc']}"
            references = _base_reference(self.base)
        else:
            base_outfit = f"{current['label']}: {current['desc']}"
            references = await reference_catalog(self.panel.uid, nsfw)

        async def status(stage, detail):
            try:
                await it.edit_original_response(embed=status_embed(stage, detail))
            except Exception:
                pass

        err, draft = await outfit_ai.generate_draft(
            idea, bot_name="Hoshino",
            base_outfit=base_outfit,
            image_desc=image_desc,
            references=references,
            tool_references=await reference_catalog(self.panel.uid, nsfw, include_custom=True),
            nsfw=nsfw,
            status_cb=status,
        )
        if err:
            await it.edit_original_response(content=err, embed=None, view=None)
            return
        ignore_cid = self.base.get("id") if self.base and self.base.get("source") == "custom" else None
        draft["name"] = _unique_ai_name(state, draft["name"], ignore_cid=ignore_cid)
        await it.edit_original_response(
            content=None,
            embed=_ai_embed(self.panel.uid, draft, idea, base=self.base),
            view=AIDraftView(
                self.panel.uid, idea, draft,
                image_desc=image_desc, panel=self.panel, base=self.base,
            ),
        )


class AIDraftEditModal(discord.ui.Modal, title="Chỉnh sửa outfit draft"):
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.idea = discord.ui.TextInput(
            placeholder="VD: đổi giày thành sneaker trắng, thêm áo khoác đen...",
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
            await it.response.send_message("Không phải tủ đồ của bạn nha.", ephemeral=True)
            return
        await it.response.defer()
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
        nsfw = _channel_nsfw(it.channel)
        edit_image_desc = ""
        if image_bytes:
            await it.edit_original_response(embed=status_embed("think", "Đang phân tích ảnh tham khảo mới..."))
            err, edit_image_desc = await outfit_ai.describe_image(image_bytes, image_mime, nsfw=nsfw)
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
                    "Chỉnh sửa draft hiện tại theo yêu cầu sau. Giữ nguyên tên preset trừ khi "
                    "yêu cầu đổi tên rõ ràng. Trả lại đúng một JSON object theo schema đã hướng dẫn.\n\n"
                    + request
                ),
            },
        ]
        state = await get_state(self.view.uid)
        current = resolve_state(state)
        if self.view.base:
            base_outfit = f"{self.view.base['name']}: {self.view.base['desc']}"
            references = _base_reference(self.view.base)
        else:
            base_outfit = f"{current['label']}: {current['desc']}"
            references = await reference_catalog(self.view.uid, nsfw)
        err, draft = await outfit_ai.generate_draft(
            self.view.idea, bot_name="Hoshino",
            base_outfit=base_outfit,
            image_desc=self.view.image_desc,
            references=references,
            tool_references=await reference_catalog(self.view.uid, nsfw, include_custom=True),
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
        draft["name"] = _unique_ai_name(state, draft["name"], ignore_cid=ignore_cid)
        self.view.history = history
        self.view.draft = draft
        await it.edit_original_response(content=None, embed=self.view._embed(), view=self.view)


async def start_ai_draft(message, idea):
    uid = message.author.id
    idea = " ".join(str(idea or "").split())
    image_bytes, image_mime, image_err = await _message_image(message)
    if image_err:
        await message.channel.send(image_err)
        return
    if not idea and not image_bytes:
        await message.channel.send(
            f"Dùng: `{config.BOT_PREFIX} outfit ai <ý tưởng>` (có thể đính kèm ảnh). "
            "AI có web search/fetch (Jina) và đọc preset custom; vẫn nên gửi ảnh nếu muốn cực sát reference — "
            f"VD: `{config.BOT_PREFIX} outfit ai hoodie mèo đen + chân váy`."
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
    nsfw = _channel_nsfw(message.channel)
    image_desc = ""
    if image_bytes:
        await msg.edit(embed=status_embed("think", "Đang phân tích ảnh tham khảo..."))
        err, image_desc = await outfit_ai.describe_image(image_bytes, image_mime, nsfw=nsfw)
        if err:
            await msg.edit(content=err, embed=None)
            return
    state = await get_state(uid)
    base = resolve_state(state)

    async def status(stage, detail):
        try:
            await msg.edit(embed=status_embed(stage, detail))
        except Exception:
            pass

    err, draft = await outfit_ai.generate_draft(
        idea, bot_name="Hoshino",
        base_outfit=f"{base['label']}: {base['desc']}",
        image_desc=image_desc,
        references=await reference_catalog(uid, nsfw),
        tool_references=await reference_catalog(uid, nsfw, include_custom=True),
        nsfw=nsfw,
        status_cb=status,
    )
    if err:
        await msg.edit(content=err, embed=None)
        return
    state = await get_state(uid)
    draft["name"] = _unique_ai_name(state, draft["name"])
    await msg.edit(content=None, embed=_ai_embed(uid, draft, idea), view=AIDraftView(uid, idea, draft, image_desc=image_desc))



def _panel_embed(state, lust=0, locks=None, bond=0, channel_id=None):
    c = resolve_state(state)
    locks = locks or {}
    scene = get_scene_outfit(channel_id) if channel_id is not None else None
    if scene:
        scene_name = sanitize(scene.get("name"), 70)
        current_line = (
            "**Trang phục theo kênh:**"
            + (f" {scene_name}" if scene_name else "")
            + "\n"
            + _short_desc(scene.get("desc") or "")
            + "\n*Đang ưu tiên trang phục theo kênh thay cho preset của bạn. Bấm **Sửa** để đổi, **Reset** để bỏ.*"
        )
    else:
        current_desc = _short_desc(_public_desc(c["desc"], lust, bond))
        if c.get("source") == "preset":
            lock = locks.get(c.get("key")) or {}
            if lock.get("locked"):
                current_desc = "🔒 " + (lock.get("reason") or "Preset này đang khóa.")
        if c.get("source") == "inline":
            current_desc += "\n*Đồ tạm chưa lưu. Bấm **Lưu preset** để đặt tên.*"
        current_line = f"**Đang mặc:** {c['label']}\n{current_desc}"
    e = discord.Embed(title="🎀 Tủ đồ của Hoshino", description=f"{current_line}\n\nChọn preset bên dưới, hoặc thêm/sửa preset tự chọn. Khi nhập thủ công, mô tả từ đầu đến chân: tóc, áo, váy/quần, tất/giày, phụ kiện, màu sắc/chất liệu và lớp lót nếu có; càng chi tiết càng tốt, không chỉ món mới. Một số preset cần Bond/Lust để mở khóa; preset đang khóa chỉ hiện tên và điều kiện.", color=0xE88BB5)
    e.set_footer(text=f"Preset tự chọn: {len(state.get('custom', []))}/{MAX_CUSTOM}")
    return e



async def _refresh_panel(it, panel, uid, back_view=None, nsfw=None, page=0):
    if nsfw is None:
        nsfw = _channel_nsfw(getattr(it, "channel", None))
    await reset_nsfw_for_sfw(uid, nsfw)
    channel_id = getattr(getattr(it, "channel", None), "id", None)
    s = await get_state(uid); locks = await preset_lock_map(uid); v = OutfitView(uid, s, back_view=back_view, locks=locks, nsfw=nsfw, channel_id=channel_id, page=page); v.message = panel
    bond = float(affection.get_bond(int(uid)) or 0)
    await panel.edit(embed=_panel_embed(s, await db.get_lust_level(uid), locks, bond, channel_id=channel_id), view=v)

class OutfitSelect(discord.ui.Select):
    def __init__(self, uid, state, locks=None, nsfw=False, page=0):
        self.uid = uid; c = resolve_state(state); opts = []; locks = locks or {}
        for k, p in PRESETS.items():
            if p.get("nsfw") and not nsfw:
                continue
            lock = locks.get(k) or {}
            locked = bool(lock.get("locked") or p.get("locked"))
            if locked:
                label = ("🔒 " + p["name"])[:100]
                desc = (lock.get("reason") or _unlock_text(p) or "Preset này đang khóa.")[:100]
            else:
                label = p["name"][:100]
                desc = p["desc"][:100]
            opts.append(discord.SelectOption(label=label, value="p:"+k, description=desc, default=c["source"]=="preset" and c["key"]==k))
        for x in state.get("custom", []):
            opts.append(discord.SelectOption(label=("✏️ "+x["name"])[:100], value="c:"+x["id"], description=x["desc"][:100], default=c["source"]=="custom" and c["id"]==x["id"]))
        self.page = _clamp_page(page, len(opts))
        start = self.page * MAX_SELECT
        pages = _page_count(len(opts))
        placeholder = "Chọn trang phục..." if pages <= 1 else f"Chọn trang phục... (trang {self.page + 1}/{pages})"
        super().__init__(placeholder=placeholder, options=opts[start:start + MAX_SELECT], row=0)
    async def callback(self, it):
        if not await _owner_ok(it, self.uid): return
        v = self.values[0]
        nsfw = getattr(self.view, "nsfw", False)
        err = (await set_preset(self.uid, v[2:], nsfw=nsfw))[0] if v.startswith("p:") else await set_custom(self.uid, v[2:])
        if err: await it.response.send_message(err, ephemeral=True); return
        channel_id = getattr(self.view, "channel_id", None)
        if channel_id is not None and get_scene_outfit(channel_id):
            await reset_scene_outfit(channel_id)
        await self.view._refresh_view(it)

class AddOutfitModal(discord.ui.Modal, title="Thêm preset trang phục"):
    name = discord.ui.TextInput(label="Tên preset", placeholder="VD: Đồ đi học", max_length=MAX_NAME)
    desc = discord.ui.TextInput(label="Mô tả trọn bộ (tóc→giày, màu, lót)", style=discord.TextStyle.paragraph, placeholder="Từ đầu đến chân: tóc, áo, váy/quần, tất/giày, phụ kiện, màu/chất liệu, lót...")
    def __init__(self, view): super().__init__(); self.panel = view
    async def on_submit(self, it):
        if it.user.id != self.panel.uid: await it.response.send_message("Không phải tủ đồ của bạn nha.", ephemeral=True); return
        await it.response.defer(); err, _ = await add_custom(self.panel.uid, str(self.name), str(self.desc))
        if err: await it.followup.send(err, ephemeral=True); return
        await _refresh_panel(it, self.panel.message, self.panel.uid, self.panel.back_view)

class EditOutfitModal(discord.ui.Modal, title="Sửa preset trang phục"):
    name = discord.ui.TextInput(label="Tên preset", max_length=MAX_NAME)
    desc = discord.ui.TextInput(label="Mô tả trọn bộ (tóc→giày, màu, lót)", style=discord.TextStyle.paragraph, placeholder="Sửa cả bộ: tóc, áo, váy/quần, tất/giày, phụ kiện, màu/chất liệu, lót...")
    def __init__(self, view, item):
        super().__init__(); self.panel = view; self.cid = item["id"]; self.name.default = item["name"]; self.desc.default = item["desc"]
    async def on_submit(self, it):
        if it.user.id != self.panel.uid: await it.response.send_message("Không phải tủ đồ của bạn nha.", ephemeral=True); return
        await it.response.defer(); err = await edit_custom(self.panel.uid, self.cid, str(self.name), str(self.desc))
        if err: await it.followup.send(err, ephemeral=True); return
        await _refresh_panel(it, self.panel.message, self.panel.uid, self.panel.back_view)

class EditSceneOutfitModal(discord.ui.Modal, title="Sửa trang phục theo kênh"):
    desc = discord.ui.TextInput(label="Mô tả trọn bộ đang mặc", style=discord.TextStyle.paragraph, placeholder="Từ đầu đến chân: tóc, áo, váy/quần, tất/giày, phụ kiện, màu/chất liệu, lót...")
    def __init__(self, view):
        super().__init__(); self.panel = view
        scene = get_scene_outfit(view.channel_id) or {}
        self.desc.default = scene.get("desc") or ""
    async def on_submit(self, it):
        if it.user.id != self.panel.uid: await it.response.send_message("Không phải tủ đồ của bạn nha.", ephemeral=True); return
        cid = self.panel.channel_id
        if cid is None: await it.response.send_message("Không xác định được kênh để lưu trang phục.", ephemeral=True); return
        await it.response.defer()
        desc = sanitize(str(self.desc), MAX_SCENE)
        if not desc:
            await reset_scene_outfit(cid)
            await it.followup.send("Đã bỏ trang phục theo kênh; đang dùng preset của bạn.", ephemeral=True)
        else:
            scene = get_scene_outfit(cid) or {}
            await set_scene_outfit(cid, desc, turn_id=scene.get("turn_id"), name=scene.get("name"))
            await it.followup.send("Đã cập nhật trang phục theo kênh.", ephemeral=True)
        await _refresh_panel(it, self.panel.message, self.panel.uid, self.panel.back_view, self.panel.nsfw)

class SaveTempOutfitModal(discord.ui.Modal, title="Lưu thành preset"):
    name = discord.ui.TextInput(label="Tên preset", placeholder="Nhập tên cho bộ đồ đang mặc", max_length=MAX_NAME)
    def __init__(self, view, desc, default_name=""):
        super().__init__(); self.panel = view; self.desc = desc
        if default_name: self.name.default = default_name
    async def on_submit(self, it):
        if it.user.id != self.panel.uid: await it.response.send_message("Không phải tủ đồ của bạn nha.", ephemeral=True); return
        await it.response.defer()
        err, _ = await add_custom(self.panel.uid, str(self.name), self.desc)
        if err: await it.followup.send(err, ephemeral=True); return
        if self.panel.scene_desc and self.panel.channel_id is not None:
            await reset_scene_outfit(self.panel.channel_id)
        await it.followup.send(_outfit_status(str(self.name).strip(), self.desc, "Đã lưu thành preset"), ephemeral=True)
        await _refresh_panel(it, self.panel.message, self.panel.uid, self.panel.back_view, self.panel.nsfw)

class ConfirmDeleteView(discord.ui.View):
    def __init__(self, panel, cid): super().__init__(timeout=60); self.panel, self.cid = panel, cid
    @discord.ui.button(label="Xoá luôn", style=discord.ButtonStyle.danger)
    async def yes(self, it, button):
        if not await _owner_ok(it, self.panel.uid): return
        await it.response.defer(); err = await delete_custom(self.panel.uid, self.cid)
        if err: await it.followup.send(err, ephemeral=True); return
        await it.edit_original_response(content="Đã xoá preset.", embed=None, view=None)
        await _refresh_panel(it, self.panel.message, self.panel.uid, self.panel.back_view)
    @discord.ui.button(label="Thôi", style=discord.ButtonStyle.secondary)
    async def no(self, it, button):
        if not await _owner_ok(it, self.panel.uid): return
        await it.response.edit_message(content="Đã huỷ.", embed=None, view=None)

class OutfitView(discord.ui.View):
    def __init__(self, uid, state, back_view=None, locks=None, nsfw=False, channel_id=None, page=0):
        super().__init__(timeout=300 if back_view else 180)
        self.uid = uid
        self.message = None
        self.back_view = back_view
        self.locks = locks or {}
        self.nsfw = nsfw
        self.channel_id = channel_id
        scene = get_scene_outfit(channel_id) if channel_id is not None else None
        self.scene_desc = (scene or {}).get("desc") or ""
        total = _outfit_option_total(state, nsfw)
        self.page = _clamp_page(page, total)
        self.add_item(OutfitSelect(uid, state, locks=self.locks, nsfw=nsfw, page=self.page))
        pages = _page_count(total)
        if pages > 1:
            prev = discord.ui.Button(label="◀ Trang trước", style=discord.ButtonStyle.secondary, disabled=self.page <= 0, row=3)
            prev.callback = self._prev_page
            self.add_item(prev)
            nxt = discord.ui.Button(label="Trang sau ▶", style=discord.ButtonStyle.secondary, disabled=self.page >= pages - 1, row=3)
            nxt.callback = self._next_page
            self.add_item(nxt)
        if self.scene_desc or resolve_state(state).get("source") == "inline":
            b = discord.ui.Button(label="Lưu preset", emoji="💾", style=discord.ButtonStyle.success, row=2)
            b.callback = self._save_temp
            self.add_item(b)
        for label, emoji, style, cb in (("Thêm","➕",discord.ButtonStyle.success,self._add),("Sửa","✏️",discord.ButtonStyle.primary,self._edit),("Xoá","🗑️",discord.ButtonStyle.danger,self._delete),("Reset","↩️",discord.ButtonStyle.secondary,self._reset),("Đóng","✖️",discord.ButtonStyle.secondary,self._close)):
            b = discord.ui.Button(label=label, emoji=emoji, style=style); b.callback = cb; self.add_item(b)
        b = discord.ui.Button(label="AI tạo", emoji="🪄", style=discord.ButtonStyle.success, row=2)
        b.callback = self._ai
        self.add_item(b)
        b = discord.ui.Button(label="AI sửa", emoji="🛠️", style=discord.ButtonStyle.secondary, row=2)
        b.callback = self._ai_edit
        self.add_item(b)
        if back_view is not None:
            b = discord.ui.Button(label="↩️ Quay lại cấu hình", style=discord.ButtonStyle.secondary, row=2)
            b.callback = self._back_to_config
            self.add_item(b)
    async def _change_page(self, it, delta):
        if not await _owner_ok(it, self.uid):
            return
        s = await get_state(self.uid)
        self.page = _clamp_page(self.page + delta, _outfit_option_total(s, self.nsfw))
        await self._refresh_view(it)

    async def _prev_page(self, it):
        await self._change_page(it, -1)

    async def _next_page(self, it):
        await self._change_page(it, 1)

    async def _refresh_view(self, it):
        await reset_nsfw_for_sfw(self.uid, self.nsfw)
        channel_id = getattr(getattr(it, "channel", None), "id", None)
        s = await get_state(self.uid); locks = await preset_lock_map(self.uid); v = OutfitView(self.uid, s, back_view=self.back_view, locks=locks, nsfw=self.nsfw, channel_id=channel_id, page=self.page); v.message = it.message
        bond = float(affection.get_bond(int(self.uid)) or 0)
        await it.response.edit_message(embed=_panel_embed(s, await db.get_lust_level(self.uid), locks, bond, channel_id=channel_id), view=v)
    async def _back_to_config(self, it):
        if self.back_view is None: return
        if not await _owner_ok(it, self.uid): return
        await it.response.edit_message(content=None, embed=self.back_view.render_embed(), view=self.back_view)
    async def _add(self, it):
        if await _owner_ok(it, self.uid): await it.response.send_modal(AddOutfitModal(self))
    async def _save_temp(self, it):
        if not await _owner_ok(it, self.uid): return
        if self.scene_desc:
            await it.response.send_modal(SaveTempOutfitModal(self, self.scene_desc, "Theo cảnh"))
            return
        c = resolve_state(await get_state(self.uid))
        if c.get("source") != "inline":
            await it.response.send_message("Hiện không phải đồ tạm để lưu.", ephemeral=True); return
        default = "" if c.get("label") == "Temp" else c.get("label", "")
        await it.response.send_modal(SaveTempOutfitModal(self, c["desc"], default))
    async def _ai(self, it):
        if await _owner_ok(it, self.uid): await it.response.send_modal(AIDraftModal(self))
    async def _ai_edit(self, it):
        if not await _owner_ok(it, self.uid):
            return
        choices = await ai_base_choices(self.uid, self.nsfw)
        if not choices:
            await it.response.send_message("Không có preset nền nào để AI sửa.", ephemeral=True)
            return
        await it.response.send_message(
            "Chọn preset nền để AI sửa:",
            view=AIBaseSelectView(self, choices),
            ephemeral=True,
        )
    async def _edit(self, it):
        if not await _owner_ok(it, self.uid): return
        if self.channel_id is not None and get_scene_outfit(self.channel_id):
            await it.response.send_modal(EditSceneOutfitModal(self)); return
        s = await get_state(self.uid); c = resolve_state(s)
        if c["source"] != "custom": await it.response.send_message("Preset gốc không sửa được. Bấm **Thêm** để tạo bản sao nhé.", ephemeral=True); return
        item = next((x for x in s["custom"] if x["id"] == c["id"]), None)
        if not item: await it.response.send_message("Không tìm thấy preset.", ephemeral=True); return
        await it.response.send_modal(EditOutfitModal(self, item))
    async def _delete(self, it):
        if not await _owner_ok(it, self.uid): return
        if self.channel_id is not None and get_scene_outfit(self.channel_id):
            await it.response.send_message("Đang dùng trang phục theo kênh. Bấm **Reset** để bỏ trang phục theo kênh trước khi xoá preset.", ephemeral=True); return
        c = resolve_state(await get_state(self.uid))
        if c["source"] != "custom": await it.response.send_message("Chỉ xoá được preset tự chọn của bạn thôi.", ephemeral=True); return
        await it.response.send_message(f"Xoá preset **{c['label']}**?", view=ConfirmDeleteView(self, c["id"]), ephemeral=True)
    async def _reset(self, it):
        if not await _owner_ok(it, self.uid): return
        if self.channel_id is not None and get_scene_outfit(self.channel_id):
            await reset_scene_outfit(self.channel_id)
            await it.response.send_message("Đã bỏ trang phục theo kênh; đang dùng preset của bạn.", ephemeral=True)
            await _refresh_panel(it, self.message, self.uid, self.back_view, self.nsfw)
            return
        await reset(self.uid); await self._refresh_view(it)
    async def _close(self, it):
        if await _owner_ok(it, self.uid):
            await it.response.edit_message(content="Đã đóng tủ đồ.", embed=None, view=None)

async def send_panel(message):
    uid = message.author.id
    nsfw = _channel_nsfw(message.channel)
    await reset_nsfw_for_sfw(uid, nsfw)
    s = await get_state(uid); locks = await preset_lock_map(uid); v = OutfitView(uid, s, locks=locks, nsfw=nsfw, channel_id=message.channel.id)
    bond = float(affection.get_bond(int(uid)) or 0)
    v.message = await message.channel.send(embed=_panel_embed(s, await db.get_lust_level(uid), locks, bond, channel_id=message.channel.id), view=v)

async def open_panel(interaction, uid, back_view=None):
    nsfw = _channel_nsfw(getattr(interaction, "channel", None))
    await reset_nsfw_for_sfw(uid, nsfw)
    s = await get_state(uid); locks = await preset_lock_map(uid)
    v = OutfitView(uid, s, back_view=back_view, locks=locks, nsfw=nsfw, channel_id=getattr(getattr(interaction, "channel", None), "id", None))
    v.message = interaction.message
    bond = float(affection.get_bond(int(uid)) or 0)
    await interaction.response.edit_message(embed=_panel_embed(s, await db.get_lust_level(uid), locks, bond, channel_id=getattr(getattr(interaction, "channel", None), "id", None)), view=v)
    return v

async def handle(message, arg):
    arg = (arg or "").strip(); low = arg.lower(); uid = message.author.id
    nsfw = _channel_nsfw(message.channel)
    if not arg or low in ("menu","list","panel"): await send_panel(message); return
    if low == "ai" or low.startswith("ai "):
        await start_ai_draft(message, arg[3:].strip())
        return
    if low == "reset":
        await reset(uid)
        if getattr(message, "channel", None) is not None:
            await reset_scene_outfit(message.channel.id)
        default = PRESETS[DEFAULT_KEY]
        await message.channel.send(_outfit_status(default["name"], default["desc"], "Đã quay lại"))
        return
    if low.startswith("set "):
        result = await quick_set(uid, arg[4:])
        if result.startswith("Đã") and getattr(message, "channel", None) is not None:
            await reset_scene_outfit(message.channel.id)
        await message.channel.send(result); return
    key = find_preset(arg)
    if key:
        err, name = await set_preset(uid, key, nsfw=nsfw)
        if err:
            await message.channel.send(err); return
        if getattr(message, "channel", None) is not None:
            await reset_scene_outfit(message.channel.id)
        c = await get_current(uid)
        await message.channel.send(_outfit_status(name, c["desc"])); return
    item = find_custom(await get_state(uid), arg)
    if item:
        err = await set_custom(uid, item["id"])
        if err:
            await message.channel.send(err); return
        if getattr(message, "channel", None) is not None:
            await reset_scene_outfit(message.channel.id)
        await message.channel.send(_outfit_status(item["name"], item["desc"])); return
    await message.channel.send("Không rõ preset. Dùng '!outfit' để mở tủ đồ, hoặc '!outfit set <mô tả từ đầu đến chân: tóc, áo, váy/quần, tất/giày, phụ kiện, màu/chất liệu, lót>' để mặc đồ tự chọn.")
