"""Milestones, birthday countdown, treasure log, and promise tracker.

All helpers are lazy: no scheduler and no extra model call. SQLite is the source of truth.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta, timezone

import config
from logger import logger

BIRTHDAY_SETTING = "birthday_mmdd"
RESET_SETTING = "memories_reset_at"
FIRST_MEET_KEY = "first_meet"
FIRST_MESSAGE_AT_SETTING = "first_message_at"
AFTERGLOW_UNTIL_SETTING = "first_afterglow_until"
AFTERGLOW_KEYS_SETTING = "first_afterglow_keys"
_CACHE_SECONDS = 60
_CACHE: dict[int, float] = {}

_ACTUAL_INTIMACY_ACTS = ("sex", "job", "toy", "finger", "oral", "grope")
_FIRST_ACT_KEYS = {
    "sex": ("first_sex", "Lần đầu sex"),
    "job": ("first_job", "Lần đầu job"),
    "toy": ("first_toy", "Lần đầu dùng toy"),
    "finger": ("first_finger", "Lần đầu dùng ngón tay"),
    "oral": ("first_oral", "Lần đầu oral"),
    "show": ("first_show", "Lần đầu show hàng"),
    "kiss": ("first_kiss", "Lần đầu hôn"),
    "hug": ("first_hug", "Lần đầu ôm"),
    "hand": ("first_hand", "Lần đầu nắm tay"),
    "cuddle": ("first_cuddle", "Lần đầu âu yếm"),
    "sleep": ("first_sleep", "Lần đầu ngủ chung"),
    "bathe": ("first_bathe", "Lần đầu tắm chung"),
    "grope": ("first_grope", "Lần đầu bị sờ mó"),
}
_KEY_TO_ACT = {key: act for act, (key, _title) in _FIRST_ACT_KEYS.items()}
_KEY_TITLES = {key: title for _act, (key, title) in _FIRST_ACT_KEYS.items()}
_FIRST_DISPLAY_VI = {
    "sex": "sex", "job": "job", "toy": "toy", "finger": "finger", "oral": "oral",
    "show": "show body", "kiss": "hôn", "hug": "ôm", "hand": "nắm tay",
    "cuddle": "âu yếm", "sleep": "ngủ chung", "bathe": "tắm chung", "grope": "sờ mó",
}
_BOND_MILESTONES = (
    (50, "bond_50", "Bond 50 — thân thiết hơn"),
    (75, "bond_75", "Bond 75 — rất thân"),
    (90, "bond_90", "Bond 90 — gần như tri kỷ"),
    (100, "bond_100", "Bond 100 — Sensei của Hoshino"),
)
_TITLES = {
    "first_meet": "Lần đầu gặp nhau",
    "first_gift": "Món quà đầu tiên",
    "first_treasure": "Kỷ niệm đầu tiên",
    "first_intimacy": "Lần đầu thân mật",
    "first_finish": "Lần đầu xuất tinh",
    "first_creampie": "Lần đầu xuất trong",
    "first_mouth": "Lần đầu xuất vào miệng",
    "first_show": "Lần đầu show hàng",
    "first_confession": "Lần đầu tỏ tình",
    "first_lover": "Thành người yêu",
    "first_date": "Lần đầu hẹn hò",
    "first_kiss": "Lần đầu hôn",
    "first_hug": "Lần đầu ôm",
    "first_hand": "Lần đầu nắm tay",
    "first_cuddle": "Lần đầu âu yếm",
    "first_sleep": "Lần đầu ngủ chung",
    "first_bathe": "Lần đầu tắm chung",
    "first_grope": "Lần đầu bị sờ mó",
    "first_special": "Quan hệ đặc biệt",
    "ring_given": "Được Sensei tặng nhẫn",
}
NSFW_MILESTONE_KEYS = {
    "first_intimacy", "first_sex", "first_oral", "first_toy", "first_finger",
    "first_job", "first_finish", "first_creampie", "first_mouth", "first_show",
    "first_grope", "first_bathe", "first_sleep",
}
_CONFESSION_RE = re.compile(r"(tỏ\s*tình|to\s*tinh|confess(?:ion|ed)?)", re.IGNORECASE)
_LOVER_RE = re.compile(
    r"(người\s*yêu|nguoi\s*yeu|lover|boyfriend|girlfriend|yêu\s*nhau|anh\s*yêu|em\s*yêu)",
    re.IGNORECASE,
)
_MILESTONE_TAG_RE = re.compile(r"<milestone\b[^>]*?/?>", re.IGNORECASE)
_MILESTONE_KEY_RE = re.compile(r"key\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE)
_MILESTONE_KEY_MAP = {
    "confession": "first_confession",
    "first_confession": "first_confession",
    "lover": "first_lover",
    "first_lover": "first_lover",
    "date": "first_date",
    "first_date": "first_date",
    "kiss": "first_kiss",
    "first_kiss": "first_kiss",
    "ring": "ring_given",
    "first_ring": "ring_given",
    "ring_given": "ring_given",
    "special": "first_special",
    "first_special": "first_special",
}


def _db():
    from client import db
    return db


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _iso_datetime(value) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value or "").strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _to_utc_iso(value) -> str:
    parsed = _iso_datetime(value)
    return parsed.isoformat() if parsed else _now_iso()


def _is_earlier_iso(left, right) -> bool:
    left_dt = _iso_datetime(left)
    right_dt = _iso_datetime(right)
    return bool(left_dt and right_dt and left_dt < right_dt)


def _today() -> date:
    return datetime.now(config.GMT7).date()


def _local_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(config.GMT7).date()


def parse_birthday_full(text: str) -> tuple[int | None, int, int] | None:
    """Accept DD/MM[/YYYY] (or -, .); return (year, month, day)."""
    match = re.fullmatch(
        r"\s*(\d{1,2})\s*[/\-.]\s*(\d{1,2})(?:\s*[/\-.]\s*(\d{4}))?\s*",
        text or "",
    )
    if not match:
        return None
    day, month = int(match.group(1)), int(match.group(2))
    year = int(match.group(3)) if match.group(3) else None
    try:
        if year is not None:
            date(year, month, day)
        else:
            date(2000, month, day)  # leap year accepts 29/02
    except ValueError:
        return None
    return year, month, day


def parse_birthday(text: str) -> tuple[int, int] | None:
    """Backward-compatible parser returning (month, day)."""
    parsed = parse_birthday_full(text)
    if not parsed:
        return None
    _year, month, day = parsed
    return month, day


def _stored_birthday_full(value: str | None) -> tuple[int | None, int, int] | None:
    match = re.fullmatch(r"(?:(\d{4})-)?(\d{2})-(\d{2})", (value or "").strip())
    if not match:
        return None
    year = int(match.group(1)) if match.group(1) else None
    month, day = int(match.group(2)), int(match.group(3))
    try:
        if year is not None:
            date(year, month, day)
        else:
            date(2000, month, day)
    except ValueError:
        return None
    return year, month, day


def _stored_birthday(value: str | None) -> tuple[int, int] | None:
    parsed = _stored_birthday_full(value)
    if not parsed:
        return None
    _year, month, day = parsed
    return month, day


def _next_birthday(month: int, day: int, today: date | None = None) -> date | None:
    today = today or _today()
    for year in (today.year, today.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            if month == 2 and day == 29:
                candidate = date(year, 2, 28)
            else:
                return None
        if candidate >= today:
            return candidate
    return None


def _clean_detail(text: str, limit: int = 160) -> str:
    return " ".join(str(text or "").split())[:limit]


def _milestone_who(display_name: str | None) -> str:
    return " ".join(str(display_name or "").split()).strip() or "người ấy"


def _localize_sensei_text(text: str, who: str) -> str:
    value = str(text or "")
    if not value:
        return value
    value = re.sub(
        r"\bSensei\s+của\s+(Hina|Hoshino|Kei)\b",
        r"Tri kỷ của \1",
        value,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\bSensei\b", lambda _m: who, value, flags=re.IGNORECASE)


def localize_milestone_text(
    title, detail: str = "", *, display_name: str | None = None, is_sensei: bool = True
) -> tuple[str, str]:
    title_text = str(title or "")
    detail_text = str(detail or "")
    if is_sensei:
        return title_text, detail_text
    who = _milestone_who(display_name)
    return _localize_sensei_text(title_text, who), _localize_sensei_text(detail_text, who)


def localize_milestone_event(
    row: dict, *, display_name: str | None = None, is_sensei: bool = True
) -> tuple[str, str]:
    return localize_milestone_text(
        row.get("title"), row.get("detail"), display_name=display_name, is_sensei=is_sensei
    )


def _parse_expiry(value) -> date | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            return parsed.astimezone(config.GMT7).date()
        return parsed.date()
    except (TypeError, ValueError):
        pass
    try:
        return date.fromisoformat(text[:10])
    except (TypeError, ValueError):
        return None


async def record_milestone(
    user_id: int,
    event_key: str,
    title: str | None = None,
    detail: str = "",
    created_at: str | None = None,
    announced: bool = False,
    source: str = "auto",
) -> bool:
    db = _db()
    inserted = await db.record_memory_event(
        int(user_id),
        "milestone",
        event_key,
        title or _TITLES.get(event_key, event_key),
        detail=_clean_detail(detail),
        source=source,
        created_at=created_at,
        announced_at=_now_iso() if announced else None,
    )
    if inserted:
        logger.info("[memories] milestone user=%s key=%s", user_id, event_key)
    return inserted


async def sync_bond_milestones(user_id: int, bond: float) -> None:
    for threshold, event_key, title in _BOND_MILESTONES:
        if float(bond or 0) >= threshold:
            await record_milestone(int(user_id), event_key, title=title)


async def sync_intimacy_milestones(user_id: int, since: str | None = None) -> list[str]:
    """Ghi các 'lần đầu' mới; trả về event_key vừa tạo để thưởng/afterglow."""
    db = _db()
    uid = int(user_id)
    if since is None:
        since = await db.get_user_setting(uid, RESET_SETTING)
    firsts = await db.get_intimacy_firsts(uid, since=since)
    acts = firsts.get("acts") or {}
    cums = firsts.get("cums") or {}
    new_keys: list[str] = []

    async def _rec(event_key: str, title: str | None = None, created_at: str | None = None):
        if await record_milestone(uid, event_key, title=title, created_at=created_at):
            new_keys.append(event_key)

    actual = {act: at for act, at in acts.items() if act in _ACTUAL_INTIMACY_ACTS and at}
    if actual or cums:
        first_at = min(list(actual.values()) + list(cums.values()))
        await _rec("first_intimacy", created_at=first_at)

    for act, (event_key, title) in _FIRST_ACT_KEYS.items():
        if acts.get(act):
            await _rec(event_key, title=title, created_at=acts[act])

    if cums:
        await _rec("first_finish", created_at=min(cums.values()))
    if cums.get("inside"):
        await _rec("first_creampie", created_at=cums["inside"])
    if cums.get("mouth"):
        await _rec("first_mouth", created_at=cums["mouth"])
    return new_keys


async def _sync_first_meet_time(db, uid: int, first_at: str | None) -> None:
    if not first_at:
        return
    try:
        first = await db.get_memory_event(uid, FIRST_MEET_KEY)
        if not first or not _is_earlier_iso(first_at, first.get("created_at")):
            return
        updater = getattr(db, "update_memory_event_created_at", None)
        if updater:
            await updater(uid, FIRST_MEET_KEY, _to_utc_iso(first_at))
            _CACHE.pop(uid, None)
    except Exception:
        logger.exception("Không cập nhật được first_meet cho user=%s", uid)


async def record_first_message(user_id: int, at=None) -> str | None:
    """Lưu mốc tin nhắn thật đầu tiên, không phụ thuộc global_history bị trim."""
    uid = int(user_id)
    db = _db()
    first_at = _to_utc_iso(at) if at is not None else _now_iso()
    existing = await db.get_user_setting(uid, FIRST_MESSAGE_AT_SETTING)
    if existing:
        await _sync_first_meet_time(db, uid, existing)
        return existing
    try:
        history_first = await db.get_first_history_at(uid)
    except Exception:
        history_first = None
    if history_first and _is_earlier_iso(history_first, first_at):
        first_at = _to_utc_iso(history_first)
    setter = getattr(db, "set_user_setting_if_absent", None)
    if setter:
        await setter(uid, FIRST_MESSAGE_AT_SETTING, first_at)
        stored = await db.get_user_setting(uid, FIRST_MESSAGE_AT_SETTING)
        if stored:
            first_at = stored
    else:
        await db.set_user_setting(uid, FIRST_MESSAGE_AT_SETTING, first_at)
    await _sync_first_meet_time(db, uid, first_at)
    return first_at


async def ensure_milestones(user_id: int, bond: float | None = None, force: bool = False) -> None:
    """Create due milestones lazily. Cached briefly to keep per-message DB work tiny."""
    uid = int(user_id)
    now = time.monotonic()
    if not force and now - _CACHE.get(uid, 0.0) < _CACHE_SECONDS:
        return
    db = _db()
    try:
        reset_at = await db.get_user_setting(uid, RESET_SETTING)
        first_at = await db.get_user_setting(uid, FIRST_MESSAGE_AT_SETTING)
        if first_at and reset_at and _is_earlier_iso(first_at, reset_at):
            first_at = None
        first = await db.get_memory_event(uid, FIRST_MEET_KEY)
        if not first:
            first_at = (
                first_at
                or await db.get_first_history_at(uid, since=reset_at)
                or reset_at
                or _now_iso()
            )
            await record_milestone(
                uid, FIRST_MEET_KEY, created_at=first_at, announced=True
            )
            first = await db.get_memory_event(uid, FIRST_MEET_KEY)
        elif first_at and _is_earlier_iso(first_at, first.get("created_at")):
            updater = getattr(db, "update_memory_event_created_at", None)
            if updater:
                await updater(uid, FIRST_MEET_KEY, _to_utc_iso(first_at))
                first = await db.get_memory_event(uid, FIRST_MEET_KEY)

        if bond is None:
            try:
                from affection import affection
                bond = affection.get_bond(uid)
            except Exception:
                bond = 0.0
        await sync_bond_milestones(uid, bond or 0.0)

        first_at = first.get("created_at") if first else None
        first_date = _local_date(first_at)
        today = _today()
        days = max(0, (today - first_date).days) if first_date else 0
        if days >= 100:
            await record_milestone(
                uid, "anniversary_100d", title="100 ngày bên nhau",
                detail="Mốc 100 ngày kể từ lần đầu gặp.",
            )
        if days >= 365:
            await record_milestone(
                uid, "anniversary_365d", title="1 năm bên nhau",
                detail="Mốc một năm kể từ lần đầu gặp.",
            )

        birthday = _stored_birthday(await db.get_user_setting(uid, BIRTHDAY_SETTING))
        if birthday and (today.month, today.day) == birthday:
            await record_milestone(
                uid,
                f"birthday:{today.year}",
                title=f"Sinh nhật Sensei ({today.year})",
                detail="Hôm nay là sinh nhật của Sensei.",
            )

        await sync_intimacy_milestones(uid, since=reset_at)
        await sync_memory_milestones(uid)
        _CACHE[uid] = time.monotonic()
    except Exception:
        logger.exception("[memories] ensure failed user=%s", uid)


async def pending_prompt_line(
    user_id: int,
    bond: float | None = None,
    nsfw: bool = False,
    is_sensei: bool = True,
    display_name: str | None = None,
) -> str:
    """Return at most one short, unannounced milestone line for the next prompt."""
    uid = int(user_id)
    await ensure_milestones(uid, bond=bond)
    row = await _db().get_pending_milestone(
        uid, exclude_keys=None if nsfw else NSFW_MILESTONE_KEYS
    )
    if not row:
        return ""
    await _db().mark_memory_event_announced(row["id"])
    title, detail = localize_milestone_event(
        row, display_name=display_name, is_sensei=is_sensei
    )
    title = _clean_detail(title, 90)
    detail = _clean_detail(detail, 80)
    text = f"{title} — {detail}" if detail and detail.lower() not in title.lower() else title
    return f"[Cột mốc mới: {text[:180]}]"


def first_time_title(event_key: str) -> str:
    return _TITLES.get(event_key) or _KEY_TITLES.get(event_key) or event_key


def first_time_rewards(event_keys) -> tuple[float, float]:
    bond = 0.0
    exp = 0.0
    for key in event_keys or ():
        act = _KEY_TO_ACT.get(key)
        if not act:
            continue
        bond += float(config.FIRST_BOND_BONUS_BY_ACT.get(act, 0.0))
        exp += float(config.FIRST_EXP_BONUS_BY_ACT.get(act, 0.0))
    return bond, exp


async def mark_firsts_announced(user_id: int, event_keys) -> None:
    keys = [k for k in (event_keys or []) if k]
    if keys:
        await _db().mark_milestones_announced(int(user_id), keys)


async def mark_afterglow(user_id: int, event_keys) -> None:
    keys = [k for k in (event_keys or []) if k]
    if not keys:
        return
    db = _db()
    until = datetime.now(timezone.utc) + timedelta(
        minutes=max(1, int(getattr(config, "FIRST_AFTERGLOW_MINUTES", 30)))
    )
    await db.set_user_setting(int(user_id), AFTERGLOW_UNTIL_SETTING, until.isoformat())
    await db.set_user_setting(int(user_id), AFTERGLOW_KEYS_SETTING, ",".join(keys))


async def afterglow_prompt_line(
    user_id: int, is_sensei: bool = True, display_name: str | None = None
) -> str:
    db = _db()
    uid = int(user_id)
    until_raw = await db.get_user_setting(uid, AFTERGLOW_UNTIL_SETTING)
    keys_raw = await db.get_user_setting(uid, AFTERGLOW_KEYS_SETTING)
    if not until_raw or not keys_raw:
        return ""
    try:
        until = datetime.fromisoformat(str(until_raw))
    except (TypeError, ValueError):
        until = None
    if until is not None and until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    if until is None or datetime.now(timezone.utc) >= until:
        await db.delete_setting(uid, AFTERGLOW_UNTIL_SETTING)
        await db.delete_setting(uid, AFTERGLOW_KEYS_SETTING)
        return ""
    titles = ", ".join(first_time_title(k) for k in str(keys_raw).split(",") if k)
    if not titles:
        return ""
    focus = "bám Sensei hơn" if is_sensei else f"gần gũi hơn với {_milestone_who(display_name)}"
    return (
        f"[Afterglow lần đầu: {titles} — vừa xong nên dịu và {focus}, "
        "có thể nhắc nhẹ đúng 1 lần, không phô trương.]"
    )


async def pending_firsts_prompt_line(user_id: int, nsfw: bool = False) -> str:
    if not nsfw:
        return ""
    existing = await _db().get_milestone_keys(int(user_id))
    remaining = [
        _FIRST_DISPLAY_VI.get(act, act)
        for act, (key, _title) in _FIRST_ACT_KEYS.items()
        if key not in existing
    ]
    if not remaining:
        return ""
    return (
        "[Lần đầu còn trống: " + ", ".join(remaining) +
        ". Nếu lượt này THẬT SỰ là lần đầu, gắn đúng tag tương ứng; "
        "phản ứng rõ hơn (ngại, chậm, khắc sâu khoảnh khắc). Đã có rồi thì không gắn lại.]"
    )


async def record_gift(user_id: int, gift_name: str = "") -> bool:
    detail = f"Sensei tặng {_clean_detail(gift_name, 60)}" if gift_name else ""
    return await record_milestone(int(user_id), "first_gift", detail=detail)


async def record_first_date(user_id: int, detail: str = "Buổi hẹn hò đầu tiên") -> bool:
    return await record_milestone(int(user_id), "first_date", detail=detail)


async def record_ring_given(user_id: int, gift_name: str = "") -> bool:
    detail = f"Sensei tặng {_clean_detail(gift_name, 60)}" if gift_name else "Sensei trao nhẫn"
    return await record_milestone(int(user_id), "ring_given", detail=detail)


def parse_milestone_tags(text: str) -> list[str]:
    keys: list[str] = []
    for match in _MILESTONE_TAG_RE.finditer(text or ""):
        key_match = _MILESTONE_KEY_RE.search(match.group(0))
        if not key_match:
            continue
        event_key = _MILESTONE_KEY_MAP.get(key_match.group(1).strip().lower())
        if event_key and event_key not in keys:
            keys.append(event_key)
    return keys


def strip_tags(text: str) -> str:
    return _MILESTONE_TAG_RE.sub("", text or "").strip()


async def record_tags(user_id: int, text: str, source: str = "main") -> list[str]:
    inserted = []
    for event_key in parse_milestone_tags(text):
        detail = {
            "first_confession": "Sensei đã tỏ tình",
            "first_lover": "Hai người chính thức thành đôi",
            "first_date": "Buổi hẹn hò đầu tiên",
            "first_kiss": "Nụ hôn đầu tiên",
            "ring_given": "Sensei trao nhẫn",
        }.get(event_key, "")
        if await record_milestone(int(user_id), event_key, detail=detail, source=source):
            inserted.append(event_key)
    return inserted


async def sync_memory_milestones(user_id: int) -> None:
    """Hook the existing confession/lover/special-relationship features into the log."""
    uid = int(user_id)
    db = _db()
    text = await db.get_memory(uid) or ""
    if _CONFESSION_RE.search(text):
        await record_milestone(uid, "first_confession", detail="Sensei đã tỏ tình")
    if _LOVER_RE.search(text):
        await record_milestone(uid, "first_lover", detail="Hai người chính thức thành đôi")

    try:
        from affection import special
        info = special.get(uid)
    except Exception:
        info = None
    if info:
        label = _clean_detail(info.get("label"), 60)
        desc = _clean_detail(info.get("desc"), 80)
        await record_milestone(uid, "first_special", detail=label or desc)
        if _LOVER_RE.search(f"{label} {desc}"):
            await record_milestone(uid, "first_lover", detail=label or desc)


async def record_treasure(
    user_id: int,
    amount: float,
    reply_text: str,
    turn_id: int | None = None,
    source: str = "main",
) -> bool:
    if float(amount or 0) <= 0:
        return False
    snippet = _clean_detail(reply_text, 160)
    if not snippet or snippet in ("...", "…"):
        return False
    db = _db()
    inserted = await db.record_memory_event(
        int(user_id),
        "treasure",
        "treasure",
        "Kỷ niệm",
        detail=snippet,
        amount=float(amount),
        source=source,
        turn_id=turn_id,
        created_at=_now_iso(),
    )
    if inserted:
        logger.info("[memories] treasure user=%s amount=%+g", user_id, amount)
        await record_milestone(
            int(user_id), "first_treasure", detail=snippet[:100]
        )
    return inserted


async def upcoming_dates(user_id: int) -> dict:
    uid = int(user_id)
    await ensure_milestones(uid)
    db = _db()
    first = await db.get_memory_event(uid, FIRST_MEET_KEY)
    first_date = _local_date(first.get("created_at") if first else None)
    today = _today()
    days = max(0, (today - first_date).days) if first_date else 0

    if days <= 0:
        next_100 = 100
    else:
        next_100 = days if days % 100 == 0 else ((days // 100) + 1) * 100
    if days <= 0:
        next_365 = 365
    else:
        next_365 = days if days % 365 == 0 else ((days // 365) + 1) * 365

    birthday = _stored_birthday_full(await db.get_user_setting(uid, BIRTHDAY_SETTING))
    if birthday:
        bday_year, bday_month, bday_day = birthday
        bday_next = _next_birthday(bday_month, bday_day, today=today)
    else:
        bday_year = bday_month = bday_day = None
        bday_next = None
    return {
        "days_together": days,
        "first_meet_at": first.get("created_at") if first else None,
        "birthday": (
            {
                "year": bday_year,
                "month": bday_month,
                "day": bday_day,
                "next": bday_next,
                "days_left": (bday_next - today).days if bday_next else None,
            }
            if birthday else None
        ),
        "next_100": {"days": next_100, "days_left": max(0, next_100 - days)},
        "next_365": {"days": next_365, "days_left": max(0, next_365 - days)},
    }


async def get_treasures(user_id: int, limit: int = 10) -> list[dict]:
    return await _db().get_memory_events(int(user_id), kind="treasure", limit=limit)


async def get_milestones(user_id: int, limit: int = 12) -> list[dict]:
    return await _db().get_memory_events(int(user_id), kind="milestone", limit=limit)


async def get_promises(user_id: int, limit: int = 5) -> list[dict]:
    """Read promises from the latest daily summary and latest compaction; no model call."""
    db = _db()
    rows: list[dict] = []
    seen: set[str] = set()
    today = _today()
    for source, row in (
        ("summary", await db.get_latest_daily_summary(int(user_id))),
        ("compaction", await db.get_latest_daily_compaction(int(user_id))),
    ):
        if not row:
            continue
        try:
            payload = json.loads(row.get("summary_json") or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        values = payload.get("promises")
        if not isinstance(values, list):
            continue
        for item in values:
            if isinstance(item, dict):
                text = str(item.get("value") or "").strip()
                expires = _parse_expiry(item.get("expires_at"))
            else:
                text = str(item or "").strip()
                expires = None
            if not text or (expires and expires < today):
                continue
            key = re.sub(r"\s+", " ", text).lower()
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                "text": _clean_detail(text, 300),
                "expires_at": expires.isoformat() if expires else None,
                "source": source,
            })
            if len(rows) >= int(limit):
                return rows
    return rows


async def birthday_status(user_id: int) -> dict | None:
    uid = int(user_id)
    birthday = _stored_birthday_full(await _db().get_user_setting(uid, BIRTHDAY_SETTING))
    if not birthday:
        return None
    year, month, day = birthday
    today = _today()
    nxt = _next_birthday(month, day, today=today)
    text = f"{day:02d}/{month:02d}" + (f"/{year:04d}" if year is not None else "")
    return {
        "year": year,
        "month": month,
        "day": day,
        "text": text,
        "next": nxt,
        "days_left": (nxt - today).days if nxt else None,
    }


async def set_birthday(user_id: int, text: str) -> str | None:
    parsed = parse_birthday_full(text)
    if not parsed:
        return None
    year, month, day = parsed
    value = (
        f"{year:04d}-{month:02d}-{day:02d}"
        if year is not None
        else f"{month:02d}-{day:02d}"
    )
    await _db().set_user_setting(int(user_id), BIRTHDAY_SETTING, value)
    _CACHE.pop(int(user_id), None)
    return f"{day:02d}/{month:02d}" + (f"/{year:04d}" if year is not None else "")


async def clear_birthday(user_id: int) -> None:
    await _db().delete_setting(int(user_id), BIRTHDAY_SETTING)
    _CACHE.pop(int(user_id), None)


async def forget(user_id: int) -> None:
    """Clear event-derived memories and remember the reset point for backfill guards."""
    uid = int(user_id)
    await _db().clear_memory_events(uid)
    await _db().delete_setting(uid, BIRTHDAY_SETTING)
    await _db().delete_setting(uid, FIRST_MESSAGE_AT_SETTING)
    await _db().delete_setting(uid, AFTERGLOW_UNTIL_SETTING)
    await _db().delete_setting(uid, AFTERGLOW_KEYS_SETTING)
    await _db().set_setting(uid, RESET_SETTING, _now_iso())
    _CACHE.pop(uid, None)
