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


def reference_names(references, limit=12):
    """Lấy tên preset/custom từ catalog text để hiện trong status."""
    names = []
    for line in str(references or "").splitlines():
        line = line.strip()
        if not line.startswith("- ["):
            continue
        rest = line.split("]", 1)[1].strip() if "]" in line else ""
        name, sep, tail = rest.rpartition(" (")
        if not sep or "):" not in tail:
            name = rest.split(":", 1)[0].strip()
        name = name.strip()
        if name and name not in names:
            names.append(name)
    if not names:
        return "không có preset"
    shown = names[:limit]
    suffix = f", ... (+{len(names) - limit})" if len(names) > limit else ""
    return ", ".join(shown) + suffix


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


def _tool_calls_from_chunks(chunks):
    calls = []
    for idx, entry in sorted((chunks or {}).items()):
        name = entry.get("name") or ""
        if not name:
            continue
        calls.append(
            {
                "id": entry.get("id") or f"call_{idx}",
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": entry.get("arguments") or "{}",
                },
            }
        )
    return calls


async def _stream_completion(
    messages,
    *,
    status_cb,
    max_tokens,
    temperature,
    model,
    tools,
    generate_detail,
):
    kwargs = dict(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=180,
        reasoning_effort="minimal",
        stream=True,
    )
    if tools:
        kwargs.update(tools=tools, tool_choice="auto")
    stream = await client_ai.chat.completions.create(**kwargs)
    content_buf = ""
    tool_chunks = {}
    content_started = False
    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        for tc_delta in getattr(delta, "tool_calls", None) or []:
            idx = getattr(tc_delta, "index", 0) or 0
            entry = tool_chunks.setdefault(idx, {"id": None, "name": None, "arguments": ""})
            if getattr(tc_delta, "id", None):
                entry["id"] = tc_delta.id
            fn = getattr(tc_delta, "function", None)
            if fn is not None:
                if getattr(fn, "name", None):
                    entry["name"] = fn.name
                if getattr(fn, "arguments", None):
                    entry["arguments"] += fn.arguments
        text = getattr(delta, "content", None) or ""
        if text:
            if not content_started:
                content_started = True
                await _status(status_cb, "generate", generate_detail)
            content_buf += text
    return content_buf.strip(), _tool_calls_from_chunks(tool_chunks)


async def _nonstream_completion(
    messages,
    *,
    max_tokens,
    temperature,
    model,
    tools,
):
    kwargs = dict(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=180,
        reasoning_effort="minimal",
    )
    if tools:
        kwargs.update(tools=tools, tool_choice="auto")
    resp = await client_ai.chat.completions.create(**kwargs)
    message = resp.choices[0].message
    calls = _assistant_tool_message(message)["tool_calls"]
    return (getattr(message, "content", None) or "").strip(), calls


async def _request_completion(
    messages,
    *,
    status_cb,
    max_tokens,
    temperature,
    model,
    tools,
    think_detail,
    generate_detail,
):
    await _status(status_cb, "think", think_detail)
    try:
        return await _stream_completion(
            messages,
            status_cb=status_cb,
            max_tokens=max_tokens,
            temperature=temperature,
            model=model,
            tools=tools,
            generate_detail=generate_detail,
        )
    except Exception:
        logger.exception("AI draft stream lỗi, thử lại không stream")
        try:
            return await _nonstream_completion(
                messages,
                max_tokens=max_tokens,
                temperature=temperature,
                model=model,
                tools=tools,
            )
        except Exception:
            logger.exception("AI draft không stream + tools lỗi, thử không tools")
            return await _nonstream_completion(
                messages,
                max_tokens=max_tokens,
                temperature=temperature,
                model=model,
                tools=None,
            )


async def complete_with_web(
    messages,
    *,
    status_cb=None,
    max_tokens=8192,
    temperature=0.8,
    model=None,
    max_tool_rounds=3,
    references="",
    tool_references="",
    tools_allowed=True,
    think_detail="Đang suy nghĩ...",
    generate_detail="Đang viết draft...",
):
    """Gọi model dạng stream, cho phép search/fetch, trả về content cuối cùng.

    Trạng thái "thinking" được báo trước khi mở API call; khi token nội dung đầu
    tiên về tới mới chuyển sang "đang viết draft". Nếu endpoint không hỗ trợ
    stream/tools thì fallback non-stream để không chặn tính năng tạo draft.
    """
    model = model or config.MODEL_NAME
    tool_references = tool_references or references
    tools = list(WEB_TOOLS) if tools_allowed else []
    if references and tools_allowed:
        tools.append(READ_PRESETS_TOOL)

    for round_idx in range(max_tool_rounds):
        content, tool_calls = await _request_completion(
            messages,
            status_cb=status_cb,
            max_tokens=max_tokens,
            temperature=temperature,
            model=model,
            tools=tools,
            think_detail=think_detail if round_idx == 0 else "Đang suy nghĩ tiếp...",
            generate_detail=generate_detail,
        )
        if not tool_calls:
            return content

        messages.append(
            {
                "role": "assistant",
                "content": content,
                "tool_calls": tool_calls,
            }
        )
        for tc in tool_calls:
            fn = tc.get("function") or {}
            name = fn.get("name") or ""
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except Exception:
                args = {}
            if name == "web_search":
                await _status(status_cb, "search", f"Đang search: {args.get('query', '')}")
            elif name == "web_fetch":
                await _status(status_cb, "fetch", f"Đang fetch (Jina): {args.get('url', '')}")
            elif name == "read_presets":
                await _status(status_cb, "preset", f"Đang đọc preset đầy đủ: {reference_names(tool_references)}")
            result = await _run_tool(name, args, tool_references)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id") or "",
                    "content": str(result)[:6000],
                }
            )

    # Hết vòng tool mà model vẫn chưa chốt: gọi lần cuối không tools.
    content, _calls = await _request_completion(
        messages,
        status_cb=status_cb,
        max_tokens=max_tokens,
        temperature=temperature,
        model=model,
        tools=None,
        think_detail="Đang chốt draft...",
        generate_detail=generate_detail,
    )
    return content
