from __future__ import annotations

import json
import logging
import os
from time import perf_counter
from typing import Any, Dict, Iterator, Optional, Protocol

from ..agents_v2.base import LLMAgent
from .logging import (
    chunk_text,
    estimate_output_size,
    extract_mcp_text,
    get_item_attr,
    get_logger,
    iter_sse_events,
    last_message_previews,
    log_with_cid,
    new_cid,
    normalize_chat_output,
    parse_total_from_text,
    single_line,
    truncate,
)


class ToolBackend(Protocol):
    def tool_schemas(self) -> list[dict[str, Any]]: ...

    def execute(self, tool_name: str, args: Dict[str, Any] | None = None) -> Dict[str, Any]: ...


class ChatEngine:
    """Provider/tool-loop orchestration and SSE streaming for v2 chat."""

    def __init__(
        self,
        agent: LLMAgent,
        museum: ToolBackend,
        logger: logging.Logger | None = None,
    ) -> None:
        self.agent = agent
        self.museum = museum
        self.logger = logger or get_logger()

    def run_sse(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float,
        max_iters: int,
        debug_traces: bool | None = None,
        chunk_size: int = 500,
    ) -> Iterator[str]:
        cid = new_cid()
        trace_flag = (
            debug_traces
            if debug_traces is not None
            else (os.getenv("NOI_CHAT_DEBUG_TRACES", "") == "1")
        )

        def _log(level: int, msg: str, *args: Any) -> None:
            log_with_cid(self.logger, cid, level, msg, *args)

        last_user = ""
        for msg in reversed(messages):
            if isinstance(msg, dict) and msg.get("role") == "user":
                content = msg.get("content")
                if isinstance(content, str):
                    last_user = content
                break

        _log(
            logging.INFO,
            "Inbound request model=%s temperature=%s max_iters=%s messages=%s last_user=%s",
            model,
            temperature,
            max_iters,
            len(messages),
            single_line(truncate(last_user, 200)) if last_user else "<none>",
        )

        input_list: list[Any] = list(messages)
        provider_tools = self.agent.provider_tools(self.museum.tool_schemas())

        try:
            last_msgs = last_message_previews(input_list, 2)
            _log(
                logging.INFO,
                "OpenAI call idx=%s input_items=%s last_messages=%s",
                0,
                len(input_list),
                " | ".join(last_msgs) if last_msgs else "<none>",
            )
            resp = self.agent.create_response(
                model=model,
                tools=provider_tools,
                input_items=input_list,
                temperature=temperature,
            )
        except Exception as exc:
            _log(logging.ERROR, "Provider call failed idx=0 error=%s", exc)
            yield f"data: [error] Provider error: {exc}\n\n"
            yield "data: [DONE]\n\n"
            return

        resp_id = get_item_attr(resp, "id")
        output_items = list(get_item_attr(resp, "output", []) or [])
        _log(
            logging.INFO,
            "OpenAI response idx=%s resp_id=%s output_items=%s",
            0,
            resp_id,
            len(output_items),
        )
        for i, item in enumerate(output_items):
            item_type = get_item_attr(item, "type")
            if item_type == "function_call":
                name = get_item_attr(item, "name")
                args = get_item_attr(item, "arguments") or ""
                _log(
                    logging.INFO,
                    "OpenAI output item[%s] type=%s name=%s args=%s",
                    i,
                    item_type,
                    name,
                    single_line(truncate(args, 200)),
                )
            else:
                _log(logging.INFO, "OpenAI output item[%s] type=%s", i, item_type)

        output_text = get_item_attr(resp, "output_text", "") or ""
        _log(
            logging.INFO,
            "OpenAI output_text len=%s preview=%s",
            len(output_text),
            single_line(truncate(output_text, 200)),
        )

        input_list += output_items

        iteration = 0
        termination_reason: Optional[str] = None
        tool_call_count = 0
        tool_zero_results = 0
        tool_nonzero_results = 0

        while iteration < max_iters:
            iteration += 1
            calls = [
                item for item in output_items if get_item_attr(item, "type") == "function_call"
            ]
            if not calls:
                termination_reason = "no function_call items"
                break

            for call in calls:
                tool_call_count += 1
                name = str(get_item_attr(call, "name") or "")
                raw_args = get_item_attr(call, "arguments") or "{}"

                try:
                    args = json.loads(raw_args)
                    if not isinstance(args, dict):
                        args = {}
                except Exception:
                    args = {}
                    _log(
                        logging.WARNING,
                        "Tool args parse failed name=%s raw_args=%s",
                        name,
                        single_line(truncate(raw_args, 200)),
                    )

                args_preview = single_line(
                    truncate(json.dumps(args, ensure_ascii=True, default=str), 300)
                )
                _log(logging.INFO, "Tool call name=%s args=%s", name, args_preview)
                if trace_flag:
                    yield f"data: [tool_call] name={name} args={args_preview}\n\n"

                started = perf_counter()
                result: Dict[str, Any] = self.museum.execute(name, args)
                elapsed_ms = (perf_counter() - started) * 1000.0

                mcp_text = extract_mcp_text(result)
                total = parse_total_from_text(mcp_text) if mcp_text else None
                if total is not None:
                    if total == 0:
                        tool_zero_results += 1
                    elif total > 0:
                        tool_nonzero_results += 1

                preview_source = (
                    mcp_text if mcp_text else json.dumps(result, ensure_ascii=True, default=str)
                )
                preview = single_line(truncate(preview_source, 400))
                output_size = estimate_output_size(result)

                _log(
                    logging.INFO,
                    "Tool result name=%s elapsed_ms=%.2f output_size=%s total=%s preview=%s",
                    name,
                    elapsed_ms,
                    output_size,
                    total if total is not None else "<n/a>",
                    preview,
                )
                if trace_flag:
                    yield f"data: [tool_output] preview={preview}\n\n"

                input_list.append(
                    {
                        "type": "function_call_output",
                        "call_id": get_item_attr(call, "call_id"),
                        "output": json.dumps(result),
                    }
                )

            try:
                last_msgs = last_message_previews(input_list, 2)
                _log(
                    logging.INFO,
                    "OpenAI call idx=%s input_items=%s last_messages=%s",
                    iteration,
                    len(input_list),
                    " | ".join(last_msgs) if last_msgs else "<none>",
                )
                resp = self.agent.create_response(
                    model=model,
                    tools=provider_tools,
                    input_items=input_list,
                    temperature=temperature,
                )
            except Exception as exc:
                _log(logging.ERROR, "Provider call failed idx=%s error=%s", iteration, exc)
                yield f"data: [error] Provider error: {exc}\n\n"
                yield "data: [DONE]\n\n"
                return

            resp_id = get_item_attr(resp, "id")
            output_items = list(get_item_attr(resp, "output", []) or [])
            _log(
                logging.INFO,
                "OpenAI response idx=%s resp_id=%s output_items=%s",
                iteration,
                resp_id,
                len(output_items),
            )
            for i, item in enumerate(output_items):
                item_type = get_item_attr(item, "type")
                if item_type == "function_call":
                    name = get_item_attr(item, "name")
                    args = get_item_attr(item, "arguments") or ""
                    _log(
                        logging.INFO,
                        "OpenAI output item[%s] type=%s name=%s args=%s",
                        i,
                        item_type,
                        name,
                        single_line(truncate(args, 200)),
                    )
                else:
                    _log(logging.INFO, "OpenAI output item[%s] type=%s", i, item_type)

            output_text = get_item_attr(resp, "output_text", "") or ""
            _log(
                logging.INFO,
                "OpenAI output_text len=%s preview=%s",
                len(output_text),
                single_line(truncate(output_text, 200)),
            )
            input_list += output_items

        if termination_reason is None:
            if iteration >= max_iters:
                termination_reason = "max_iters reached"
            else:
                termination_reason = "loop ended"

        out_text = get_item_attr(resp, "output_text", "") or ""
        output_text_empty = not bool(out_text)
        if output_text_empty:
            out_text = "[error] No final assistant output."

        out_text = normalize_chat_output(out_text)
        chunks = chunk_text(out_text, max(50, int(chunk_size)))

        _log(
            logging.INFO,
            "Termination reason=%s output_text_empty=%s tool_calls=%s tool_zero_results=%s tool_nonzero_results=%s final_output_text_len=%s final_output_preview=%s chunks=%s",
            termination_reason,
            output_text_empty,
            tool_call_count,
            tool_zero_results,
            tool_nonzero_results,
            len(out_text),
            single_line(truncate(out_text, 400)),
            len(chunks),
        )
        if output_text_empty:
            _log(logging.WARNING, "Empty output_text from provider response")

        if trace_flag:
            yield f"data: [debug] final_len={len(out_text)}\n\n"
            yield f"data: [debug] chunks={len(chunks)}\n\n"

        for event in iter_sse_events(chunks):
            yield event
        yield "data: [DONE]\n\n"
