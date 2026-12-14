"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.agent.memory_keys import fold_text
from harness.runtime.memory_schema import values_match
from harness.runtime.types import Snapshot, StepContext

ACTION_TYPES = frozenset({
    "click_ref", "fill_ref", "select_ref", "check_ref", "navigate", "visual_triage_shelf",
    "set_lock_wheels", "request_handoff", "handoff", "wait", "done",
})
REF_ACTIONS = frozenset({"click_ref", "fill_ref", "select_ref", "check_ref"})
VALUE_ACTIONS = frozenset({"fill_ref", "select_ref"})
OTP_AUTOCOMPLETE = "one-time-code"
# Lỗi hạ tầng phải để runtime xử lý (trần chi phí lượt chạy, trần 3 lần gọi/bước).
PASSTHROUGH_ERRORS = frozenset({"BudgetExceededError", "StepCallCapError"})
MAX_HINT_REFS = 40
MAX_HINT_CHARS = 4000


def _chat(
    llm_tools: Mapping[str, Callable[..., Any]],
    route: Mapping[str, Any],
    system_prompt: str,
    user_text: str,
) -> Any:
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    resp = llm_tools["call_chat"](
        system_prompt=system_prompt,
        user_text=user_text,
        model=str(route.get("model") or ""),
        reasoning_effort=str(route.get("reasoning_effort") or "default"),
        max_output_tokens=route.get("max_output_tokens"),
        temperature=route.get("temperature"),
        send_image=send_img,
    )
    parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
    return dict(parsed) if isinstance(parsed, Mapping) else None


def _safe_chat(
    llm_tools: Mapping[str, Callable[..., Any]],
    route: Mapping[str, Any],
    system_prompt: str,
    user_text: str,
) -> tuple[dict[str, Any] | None, str]:
    """Gọi model 1 lần; trả `(hành động | None, lỗi)`. Lỗi trần chi phí / trần lời gọi vẫn được ném lên."""
    try:
        return _chat(llm_tools, route, system_prompt, user_text), ""
    except Exception as exc:  # noqa: BLE001
        if type(exc).__name__ in PASSTHROUGH_ERRORS:
            raise
        return None, f"{type(exc).__name__}: {str(exc)[:160]}"


def _resolve_ref(snapshot: Snapshot, action: Mapping[str, Any]) -> dict[str, Any] | None:
    """Tìm ref theo mã; nếu mã sai thì theo (name, role, region) — chỉ nhận khi không mơ hồ."""
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    ref_id = str(action.get("ref") or "").strip()
    exact = next((r for r in refs if r.get("ref") == ref_id), None) if ref_id else None
    if exact is not None:
        return dict(exact)
    name = str(action.get("name") or "").strip()
    if not name:
        return None
    role = str(action.get("role") or "").strip()
    region = str(action.get("region") or "").strip()
    cands = [r for r in refs if r.get("name") == name and (not role or r.get("role") == role)]
    if len(cands) > 1 and region:
        cands = [r for r in cands if r.get("region") == region]
    return dict(cands[0]) if len(cands) == 1 else None


def _match_option(options: Any, value: str) -> str:
    for opt in options or []:
        if str(opt).strip() == value.strip() or values_match(opt, value):
            return str(opt)
    return ""


def _problem(action: Any, snapshot: Snapshot) -> str:
    """Mô tả lỗi của hành động model trả về; "" nếu dùng được."""
    if not isinstance(action, Mapping):
        return "không trả về JSON object hợp lệ"
    atype = str(action.get("type") or "").strip()
    if atype not in ACTION_TYPES:
        return f"type {atype!r} không hợp lệ (cho phép: {', '.join(sorted(ACTION_TYPES))})"
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    if atype == "set_lock_wheels":
        if not re.fullmatch(r"\d{3}", str(action.get("code") or "").strip()):
            return "set_lock_wheels cần code đúng 3 chữ số"
        if refs and not any(
            str(r.get("role") or "") == "button"
            and ("banh so" in fold_text(r.get("name") or "") or "mo chot" in fold_text(r.get("name") or ""))
            for r in refs
        ):
            return "chưa mở Hộp khóa đồng (chưa có nút Bánh số trên snapshot) — hãy bấm mở Hộp khóa đồng trước khi gọi set_lock_wheels"
    if atype == "visual_triage_shelf":
        if refs and sum(1 for r in refs if str(r.get("role") or "") == "img") < 2:
            return "giá trưng bày chưa hiển thị đủ ảnh (role='img') — hãy bật đèn bàn hoặc đóng cận cảnh đang mở trước khi gọi visual_triage_shelf"
    if atype == "navigate" and not str(action.get("url") or "").strip():
        return "navigate thiếu url"
    if atype not in REF_ACTIONS:
        return ""
    item = _resolve_ref(snapshot, action)
    if item is None:
        return f"ref {action.get('ref')!r} / name {action.get('name')!r} không có (hoặc trùng) trong snapshot hiện tại"
    value = str(action.get("value") or "")
    if atype in VALUE_ACTIONS and not value.strip():
        return f"{atype} cần value không rỗng"
    if atype == "select_ref" and item.get("options") and not _match_option(item.get("options"), value):
        return f"value {value!r} không nằm trong options {list(item.get('options') or [])}"
    return ""


def _normalize(action: Mapping[str, Any], snapshot: Snapshot) -> dict[str, Any]:
    """Điền ref / name / role / region từ snapshot, chốt đúng nhãn option, đổi gõ OTP thành bàn giao."""
    out = {k: v for k, v in action.items() if isinstance(k, str) and not k.startswith("_")}
    out["type"] = str(out.get("type") or "").strip()
    out.setdefault("reason", "run_agent_step")
    if out["type"] not in REF_ACTIONS:
        return out
    item = _resolve_ref(snapshot, out) or {}
    if str(item.get("autocomplete") or "").strip().lower() == OTP_AUTOCOMPLETE:
        return {"type": "request_handoff", "ref": item.get("ref", ""), "reason": "ô mã xác thực một lần — bàn giao chủ thẻ"}
    out["ref"] = item.get("ref", out.get("ref", ""))
    for key in ("name", "role", "region"):
        if not str(out.get(key) or "").strip() and item.get(key):
            out[key] = item[key]
    if out["type"] == "select_ref":
        out["value"] = _match_option(item.get("options"), str(out.get("value") or "")) or out.get("value", "")
    return out


def _refs_hint(snapshot: Snapshot) -> str:
    lines = []
    for r in (snapshot.get("refs") or [])[:MAX_HINT_REFS]:
        opts = f" options={r.get('options')}" if r.get("options") else ""
        lines.append(f"- {r.get('ref')} | {r.get('role')} | {r.get('name')} | region={r.get('region')}{opts}")
    return "\n".join(lines)[:MAX_HINT_CHARS]


def _repair_prompt(user_text: str, problem: str, snapshot: Snapshot) -> str:
    return (
        f"{user_text}\n\n<previous_answer_error>\nCâu trả lời trước bị loại: {problem}.\n"
        "Chỉ dùng ref có trong danh sách dưới đây, giữ đúng name/role/region của ref đó.\n"
        f"{_refs_hint(snapshot)}\n</previous_answer_error>\n"
        "CHỈ TRẢ VỀ ĐÚNG 1 JSON OBJECT HỢP LỆ theo 1 trong các mẫu hành động."
    )


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng công cụ đo lường `llm_tools` (chỉ chạy ở chế độ `--live`).

    Kiến trúc Plan -> tự kiểm $0 -> sửa tối đa 1 lần (tối đa 2 lời gọi/bước, dưới trần 3 calls/bước).
    """
    user_text = str(ctx.get("compressed_prompt") or "")
    if not user_text.strip():
        return None  # để runtime dùng prompt mặc định của nó
    system_prompt = llm_tools["compose_system_prompt"](route.get("context_id"))

    action, error = _safe_chat(llm_tools, route, system_prompt, user_text)
    problem = error or _problem(action, snapshot)
    if not problem:
        return _normalize(action or {}, snapshot)

    retry, retry_error = _safe_chat(llm_tools, route, system_prompt, _repair_prompt(user_text, problem, snapshot))
    retry_problem = retry_error or _problem(retry, snapshot)
    if not retry_problem:
        return _normalize(retry or {}, snapshot)
    return {"type": "wait", "reason": f"model trả hành động không hợp lệ 2 lần ({retry_problem[:120]}) — quan sát lại"}
