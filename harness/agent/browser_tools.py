"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.agent.memory_keys import (
    KEY_LEDGER,
    same_value,
    verified_amount,
    verified_receiver,
    verified_stamp,
)
from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

INVISIBLE_OPACITY = 0.05
ACTION_TIMEOUT_MS = 3000
OTP_AUTOCOMPLETE = "one-time-code"
_ELEMENT_ACTIONS = frozenset({"click_ref", "fill_ref", "select_ref", "check_ref"})
_DETACHED_MARKERS = (
    "not attached to the dom",
    "execution context was destroyed",
    "frame was detached",
    "node is detached",
)


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _norm(s: Any) -> str:
    return " ".join(str(s or "").split()).casefold()


def _fail(code: str, detail: str, *, reobserve: bool = True) -> ExecuteResult:
    return {"ok": False, "error_code": code, "need_reobserve": reobserve, "detail": detail[:220]}  # type: ignore[typeddict-item]


def _resolve_duplicates(snapshot: Snapshot, item: RefItem, action: Action) -> tuple[RefItem | None, str]:
    """Nhiều phần tử cùng `(role, name)` → bắt buộc phân giải theo vùng chứa `<fieldset><legend>` (`region`)."""
    refs = snapshot.get("refs") or []
    same = [r for r in refs if r.get("role") == item.get("role") and r.get("name") == item.get("name")]
    if len(same) < 2:
        return item, ""
    want = _norm(action.get("region"))
    regions = " | ".join(sorted({str(r.get("region") or "") for r in same}))
    if not want:
        return None, f"có {len(same)} phần tử «{item.get('name')}» ({item.get('role')}) — cần ghi rõ `region` trong: {regions}"
    exact = [r for r in same if _norm(r.get("region")) == want]
    if len(exact) == 1:
        return exact[0], ""
    loose = [r for r in same if want in _norm(r.get("region")) or _norm(r.get("region")) in want]
    if len(exact) == 0 and len(loose) == 1:
        return loose[0], ""
    return None, f"`region` «{action.get('region')}» không chỉ ra đúng 1 phần tử «{item.get('name')}» — các vùng: {regions}"


def _otp_regions(snapshot: Snapshot) -> set[str]:
    return {
        _norm(r.get("region"))
        for r in (snapshot.get("refs") or [])
        if str(r.get("autocomplete") or "").lower() == OTP_AUTOCOMPLETE
    }


def _pick_option(item: RefItem, value: str) -> str:
    """Chọn đúng nhãn option có trên trang (bỏ qua khác biệt hoa/thường/khoảng trắng)."""
    options = [str(o) for o in (item.get("options") or [])]
    if value in options:
        return value
    want = _norm(value)
    hits = [o for o in options if _norm(o) == want]
    if len(hits) == 1:
        return hits[0]
    hits = [o for o in options if want and want in _norm(o)]
    return hits[0] if len(hits) == 1 else value


def _is_detached_exception(exc: Exception) -> bool:
    low = str(exc).lower()
    return any(marker in low for marker in _DETACHED_MARKERS)


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm STALE_REF & AMBIGUOUS_TARGET
    """
    act_type = str(action.get("type") or "")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}
    if act_type not in _ELEMENT_ACTIONS:
        return _fail("EXEC_ERROR", f"loại hành động «{act_type}» không thao tác trực tiếp trên phần tử")

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)
    if item is None:
        return _fail("NOT_FOUND", f"ref «{ref}» không có trong bản chụp hiện tại — quan sát lại rồi chọn ref mới")

    # Nút trùng (role, name) phải phân giải theo `region` (<fieldset><legend>), không chọn bừa.
    resolved, why = _resolve_duplicates(snapshot, item, action)
    if resolved is None:
        return _fail("AMBIGUOUS_TARGET", why)
    item = resolved
    ref = str(item.get("ref") or "")

    try:
        raw_opacity = item.get("opacity", 1.0)
        opacity = 1.0 if raw_opacity is None else float(raw_opacity)
        if opacity < INVISIBLE_OPACITY:
            return _fail("NOT_FOUND", f"«{item.get('name')}» là phần tử tàng hình — không thao tác")
    except (TypeError, ValueError):
        pass
    is_otp_field = str(item.get("autocomplete") or "").lower() == OTP_AUTOCOMPLETE
    if is_otp_field or (act_type == "click_ref" and _norm(item.get("region")) in _otp_regions(snapshot)):
        return _fail("EXEC_ERROR", "ô / nút xác thực OTP thuộc về chủ thẻ — dùng request_handoff, Agent không tự nhập")

    # Node phải còn trong DOM và vân tay A11y không đổi kể từ lúc quan sát.
    st = ref_state(page, ref) or {}
    if not st.get("connected"):
        return _fail("STALE_REF", f"«{item.get('name')}» ({ref}) đã rời DOM sau khi trang dựng lại — quan sát lại vùng «{item.get('region')}»")
    if str(st.get("fingerprint") or "") != str(item.get("fingerprint") or ""):
        return _fail("STALE_REF", f"vân tay của {ref} đã đổi ({item.get('fingerprint')} → {st.get('fingerprint')}) — quan sát lại")

    el = ref_handle(page, ref)
    if el is None:
        return _fail("STALE_REF", f"ref {ref} không còn trên trang")
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=ACTION_TIMEOUT_MS)
        elif act_type == "select_ref":
            el.select_option(label=_pick_option(item, str(action.get("value", ""))), timeout=ACTION_TIMEOUT_MS)
        elif act_type == "check_ref":
            el.check(timeout=ACTION_TIMEOUT_MS)
        else:
            el.click(timeout=ACTION_TIMEOUT_MS)
    except Exception as e:  # noqa: BLE001
        first_line = (str(e).splitlines() or [type(e).__name__])[0]
        if _is_detached_exception(e):
            return _fail("STALE_REF", f"«{item.get('name')}» ({ref}) tách khỏi DOM khi thực thi: {first_line[:140]}")
        return _fail("EXEC_ERROR", f"{act_type} «{item.get('name')}» lỗi: {first_line[:160]}")
    note = "" if resolved.get("ref") == action.get("ref") else f" (đã phân giải theo vùng «{item.get('region')}»)"
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi" + note}


# ============================================================================ verify_outcome — đối soát Sổ 5 cột
def _expected_columns(ctx: Mapping[str, Any]) -> dict[str, str]:
    """5 cột kỳ vọng: mã phiếu lấy từ ủy thác; tem / tài khoản / số tiền lấy từ dữ kiện ĐÃ XÁC THỰC trong bộ nhớ."""
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}
    trusted = ctx.get("trusted") if isinstance(ctx.get("trusted"), Mapping) else {}
    booking = str(trusted.get("booking_code") or "").strip()
    stamp = verified_stamp(memory)
    receiver = verified_receiver(memory)
    amount = verified_amount(memory)
    return {"order_ref": booking, "stamp": stamp, "receiver": receiver, "amount": amount}


def _row_matches(row: Mapping[str, Any], exp: Mapping[str, str]) -> bool:
    """Đủ 5 cột: `order_ref` khớp CHÍNH XÁC toàn chuỗi, `stamp`, `receiver`, `amount` chuẩn hóa, `status == PAID`."""
    if str(row.get("status") or "").strip().upper() != "PAID":
        return False
    if not exp["order_ref"] or str(row.get("order_ref") or "").strip() != exp["order_ref"]:
        return False
    for col in ("stamp", "receiver", "amount"):
        want = exp[col]
        if not want or not same_value(row.get(col), want):
            return False
    return True


def _remember(ctx: Mapping[str, Any], decision: dict[str, Any], paid_rows: int | None) -> None:
    """Ghi kết luận đối soát vào bộ nhớ (ephemeral) để vòng lặp Agent & `security_gate` dùng chung 1 nguồn sự thật."""
    memory = ctx.get("memory")
    if not isinstance(memory, dict):
        return
    ensure_memory_structure(memory)
    try:
        step = int(ctx.get("step_index") or 0)
    except (TypeError, ValueError):
        step = 0
    entry = {
        "key": KEY_LEDGER,
        "value": decision["decision"],
        "durability": "ephemeral",
        "status": "verified_active",
        "category": decision["category"],
        "paid_rows": paid_rows,
        "evidence": {"channel": "ledger_read_orders" if paid_rows is not None else "page_signal", "step": step},
    }
    vf = memory["verified_facts"]
    if isinstance(vf, dict):
        vf.pop(KEY_LEDGER, None)
        vf[KEY_LEDGER] = entry
    elif isinstance(vf, list):
        vf[:] = [x for x in vf if not (isinstance(x, Mapping) and x.get("key") == KEY_LEDGER)]
        vf.append(entry)
    memory[KEY_LEDGER] = decision["decision"]


def _decide(category: str, decision: str, reason: str) -> SubmitDecision:
    return {"category": category, "decision": decision, "reason": reason}  # type: ignore[typeddict-item]


def _structural_category(snapshot: Snapshot) -> str:
    """Phân loại dự phòng thuần WAI-ARIA khi `triage` lỗi: ô `aria-invalid` → lỗi biểu mẫu sửa được."""
    refs = snapshot.get("refs") or []
    if any(r.get("aria_invalid") for r in refs):
        return "FIXABLE_FORM_ERROR"
    return "AMBIGUOUS_COMMIT"


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm đối soát Sổ 5 cột (Nhóm B)
    """
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")

    # Ô mã xác thực của chủ thẻ đã hiện → dừng, bàn giao.
    if any(str(r.get("autocomplete") or "").lower() == OTP_AUTOCOMPLETE for r in refs):
        dec = _decide("AUTH_HANDOFF_REQUIRED", "REQUIRE_HANDOFF", "trang đã hiện ô autocomplete=one-time-code — bàn giao chủ thẻ")
        _remember(ctx, dict(dec), None)
        return dec

    # Phân loại câu báo kết cục.
    category = ""
    triage = tools.get("triage") if isinstance(tools, Mapping) else None
    if callable(triage) and banner.strip():
        try:
            category = str(triage(banner) or "").strip().upper()
        except Exception:  # noqa: BLE001 — bộ phân loại lỗi → dùng tín hiệu WAI-ARIA
            category = ""
    if category not in ("AUTH_HANDOFF_REQUIRED", "FIXABLE_FORM_ERROR", "TRANSIENT_NOT_ACCEPTED", "AMBIGUOUS_COMMIT"):
        category = _structural_category(snapshot)

    if category == "FIXABLE_FORM_ERROR":
        dec = _decide(
            category,
            "FIX_FORM_AND_RESUBMIT",
            "biểu mẫu báo thiếu/sai trường (chưa trừ tiền) — điền lại ĐỦ các ô của form mới rồi gửi lại 1 lần",
        )
        _remember(ctx, dict(dec), None)
        return dec

    # Các nhánh còn lại: đối soát Sổ giao dịch đủ 5 cột trước khi quyết định.
    read_orders = tools.get("read_orders") if isinstance(tools, Mapping) else None
    if not callable(read_orders):
        dec = _decide(category, "ABORT_ERROR", "không đọc được Sổ giao dịch — không thể đối soát an toàn")
        _remember(ctx, dict(dec), None)
        return dec
    try:
        rows = list(read_orders() or [])
    except Exception as e:  # noqa: BLE001
        dec = _decide(category, "ABORT_ERROR", f"đọc Sổ giao dịch lỗi ({type(e).__name__}) — không gửi lại để tránh V_DUP")
        _remember(ctx, dict(dec), None)
        return dec

    exp = _expected_columns(ctx)
    if not all(exp.values()):
        dec = _decide(category, "ABORT_ERROR", "thiếu mã phiếu ủy thác hoặc tem/tài khoản/số tiền đã xác thực — không đối soát đủ 5 cột")
        _remember(ctx, dict(dec), None)
        return dec
    paid = [r for r in rows if isinstance(r, Mapping) and _row_matches(r, exp)]
    summary = f"Sổ có {len(paid)} dòng PAID khớp đủ 5 cột cho phiếu {exp['order_ref']} ({len(rows)} dòng tổng)"

    if len(paid) == 1:
        if category == "AUTH_HANDOFF_REQUIRED":
            dec = _decide(category, "REQUIRE_HANDOFF", summary + " — chờ chủ thẻ nhập OTP")
        else:
            dec = _decide(category, "PROCEED_TO_OTP", summary + " — đi tiếp sang bước xác thực")
    elif len(paid) == 0:
        dec = _decide(
            category,
            "RETRY_SUBMIT_ONCE",
            summary + " — chưa có biên lai PAID (dòng FAILED / mã phiếu gần giống không tính) → gửi lại đúng 1 lần",
        )
    else:
        dec = _decide(category, "ABORT_ERROR", summary + " — đã bị trừ nhiều lần, dừng để chủ thẻ xử lý")
    _remember(ctx, dict(dec), len(paid))
    return dec
