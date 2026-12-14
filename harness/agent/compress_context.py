"""Mô-đun [5] — Nén JSON và lịch sử cũ, giữ nguyên ủy thác, dữ kiện, cảnh báo và refs hiện tại (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext


def _compact_json_block(match: re.Match[str]) -> str:
    tag, raw = match.group(1), match.group(2)
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        return match.group(0)
    if tag == "progress_log" and isinstance(value, dict):
        actions = value.get("tried_actions_log")
        if isinstance(actions, list) and len(actions) > 16:
            value["tried_actions_log"] = actions[-16:]
            value["older_actions_omitted"] = len(actions) - 16
    return f"<{tag}>\n{json.dumps(value, ensure_ascii=False, separators=(',', ':'))}\n</{tag}>"


def _compact_refs(match: re.Match[str]) -> str:
    try:
        refs = json.loads(match.group(2))
    except (ValueError, TypeError):
        return match.group(0)
    if not isinstance(refs, list):
        return match.group(0)
    return match.group(1) + json.dumps(refs, ensure_ascii=False, separators=(",", ":")) + "\n"


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Chỉ nén cách biểu diễn; không sửa memory hay cắt dữ kiện để ép giới hạn."""
    _ = (snapshot, route, ctx)
    if not default_prompt:
        return default_prompt
    try:
        prompt = re.sub(
            r"<(delegation|progress_log|verified_facts|route_and_tools)>\s*([\s\S]*?)\s*</\1>",
            _compact_json_block,
            default_prompt,
        )
        prompt = re.sub(
            r"(interactive_refs:\s*\n)([\s\S]*?)\n(?=</current_snapshot>)",
            _compact_refs,
            prompt,
        )
        return prompt if prompt.strip() and len(prompt) <= 60_000 else default_prompt
    except Exception:  # noqa: BLE001 — mọi lỗi nén đều rơi về prompt gốc
        return default_prompt
