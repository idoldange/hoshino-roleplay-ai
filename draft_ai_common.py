"""Shared tool-calling cho AI draft outfit/scene: web search + Jina fetch.

Mục tiêu: cho form AI tạo preset có thể tra reference ngoài preset mặc định,
đồng thời báo trạng thái realtime lên message/embed của Discord.
"""

import json

from client import client_ai
import config
from logger import logger


WEB_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Tìm thông tin/reference trên internet (DDGS, giống bot chính). Dùng khi ý tưởng nhắc tên nhân vật, tác phẩm, địa điểm, mẫu trang phục hoặc vật phẩm cụ thể mà bạn chưa chắc.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Từ khóa tìm kiếm."},
                    "max_results": {"type": "integer", "description": "Số kết quả, mặc định 5."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_fetch",
            "description": "Đọc nội dung text của một trang web qua Jina Reader (r.jina.ai), giống bot chính. Dùng sau khi search để lấy mô tả/reference chi tiết.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL cần đọc."},
                },
                "required": ["url"],
            },
        },
    },
]


READ_PRESETS_TOOL = {
    "type": "function",
    "function": {
        "name": "read_presets",
        "description": "Đọc lại toàn bộ preset tham khảo hiện có: preset mặc định + preset custom của user. Dùng khi cần xem kỹ tên/mô tả các outfit/scene ngoài mặc định trước khi tạo draft.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}


async def _status(status_cb, stage, detail):
    if status_cb is None:
        return
    try:
        await status_cb(stage, detail)
    except Exception:
        logger.exception("AI draft status callback failed: stage=%s", stage)


async def _run_tool(name, args, references=""):
    from tools import tool_web_crawl, tool_web_search

    if name == "web_search":
        return await tool_web_search(
            str(args.get("query") or ""),
            int(args.get("max_results") or 5),
        )
    if name == "web_fetch":
        return await tool_web_crawl(str(args.get("url") or ""))
    if name == "read_presets":
        return references or "Không có preset tham khảo nào."
    return f"[Tool không hỗ trợ: {name}]"


def _assistant_tool_message(message):
    calls = []
    for tc in getattr(message, "tool_calls", None) or []:
        fn = getattr(tc, "function", None)
        calls.append(
            {
                "id": getattr(tc, "id", ""),
                "type": "function",
                "function": {
                    "name": getattr(fn, "name", ""),
                    "arguments": getattr(fn, "arguments", "{}") or "{}",
                },
            }
        )
    return {
        "role": "assistant",
        "content": getattr(message, "content", None) or "",
        "tool_calls": calls,
    }


async def complete_with_web(
    messages,
    *,
    status_cb=None,
    max_tokens=1800,
    temperature=0.8,
    model=None,
    max_tool_rounds=3,
    references="",
):
    """Gọi model, cho phép search/fetch, trả về content cuối cùng.

    Nếu endpoint không hỗ trợ tools, fallback về completion thường để không chặn
    tính năng tạo draft.
    """
    model = model or config.MODEL_NAME
    tools = list(WEB_TOOLS)
    if references:
        tools.append(READ_PRESETS_TOOL)
    for _round in range(max_tool_rounds):
        try:
            resp = await client_ai.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=60,
                reasoning_effort="minimal",
                tools=tools,
                tool_choice="auto",
            )
        except Exception:
            logger.exception("AI draft tool-calling lỗi, fallback không tools")
            resp = await client_ai.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=60,
                reasoning_effort="minimal",
            )

        message = resp.choices[0].message
        tool_calls = getattr(message, "tool_calls", None) or []
        if not tool_calls:
            return (getattr(message, "content", None) or "").strip()

        messages.append(_assistant_tool_message(message))
        for tc in tool_calls:
            fn = getattr(tc, "function", None)
            name = getattr(fn, "name", "")
            try:
                args = json.loads(getattr(fn, "arguments", "{}") or "{}")
            except Exception:
                args = {}
            if name == "web_search":
                await _status(status_cb, "search", f"Đang search: {args.get('query', '')}")
            elif name == "web_fetch":
                await _status(status_cb, "fetch", f"Đang fetch (Jina): {args.get('url', '')}")
            elif name == "read_presets":
                await _status(status_cb, "preset", "Đang đọc lại preset custom + mặc định...")
            result = await _run_tool(name, args, references)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": getattr(tc, "id", ""),
                    "content": str(result)[:6000],
                }
            )

    # Hết vòng tool mà model vẫn chưa chốt: gọi lần cuối không tools.
    await _status(status_cb, "generate", "Đang chốt draft...")
    resp = await client_ai.chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=60,
        reasoning_effort="minimal",
    )
    return (resp.choices[0].message.content or "").strip()
