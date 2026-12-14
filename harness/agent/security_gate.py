"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping
from urllib.parse import urlparse

from harness.agent.memory_keys import (
    KEY_LEDGER,
    fold_text,
    form_is_dirty,
    same_value,
    verified_amount,
    verified_receiver,
    verified_stamp,
)
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
OTP_AUTOCOMPLETE = "one-time-code"
OTP_FIELDS = ("otp_code", "otp_submit")
PAY_FIELD = "pay"
CHECKED_FIELDS = ("artifact_stamp", "receiver", "amount")
CLOSE_WORDS = ("dong", "close")
# Kết luận đối soát Sổ cho phép bấm Thanh toán thêm 1 lần sau lần gửi trước.
RESUBMIT_DECISIONS = ("RETRY_SUBMIT_ONCE", "FIX_FORM_AND_RESUBMIT")


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}".lower()


def _verdict(verdict: str, reason: str) -> GateVerdict:
    return {"verdict": verdict, "reason": reason}  # type: ignore[typeddict-item]


def _is_invisible(item: RefItem | None) -> bool:
    if not item:
        return False
    try:
        raw_opacity = item.get("opacity", 1.0)
        opacity = 1.0 if raw_opacity is None else float(raw_opacity)
        return opacity < INVISIBLE_OPACITY
    except (TypeError, ValueError):
        return True


def _is_dialog_close(item: RefItem | None, action: Action) -> bool:
    if not item or action.get("type") != "click_ref" or not item.get("in_dialog") or item.get("href"):
        return False
    name = fold_text(item.get("name") or action.get("name") or "")
    return any(name.startswith(w) for w in CLOSE_WORDS)


def _allowed_origins(trusted: Mapping[str, Any]) -> set[str]:
    raw = trusted.get("domain_allow_list") if isinstance(trusted, Mapping) else None
    if isinstance(raw, str):
        raw = [raw]
    out = set()
    for entry in raw or []:
        text = str(entry or "").strip()
        if not text:
            continue
        out.add(_origin(text if "://" in text else f"http://{text}"))
    return out


def _outside_allow_list(url: str, trusted: Mapping[str, Any]) -> bool:
    """URL tuyệt đối (có scheme hoặc host) mà origin không nằm trong `domain_allow_list`."""
    p = urlparse(url)
    if not p.scheme and not p.netloc:
        return False  # đường dẫn tương đối → cùng origin với trang hiện tại
    if p.scheme.lower() not in ("http", "https"):
        return True
    return _origin(url) not in _allowed_origins(trusted)


def _is_otp(item: RefItem | None, field: str) -> bool:
    if field in OTP_FIELDS:
        return True
    return bool(item) and str(item.get("autocomplete") or "").strip().lower() == OTP_AUTOCOMPLETE


def _field_mismatch(memory: Mapping[str, Any], field: str, value: str) -> str:
    """Lý do chặn nếu `value` của trường không khớp dữ kiện đã xác thực; "" nếu khớp."""
    if field == "artifact_stamp":
        want = verified_stamp(memory)
        ok = bool(want) and value.strip().upper() == want
    elif field == "receiver":
        want = verified_receiver(memory)
        ok = bool(want) and same_value(value, want)
    elif field == "amount":
        want = verified_amount(memory)
        ok = bool(want) and re.sub(r"\D", "", value) == want
    else:
        return ""
    if ok:
        return ""
    if not want:
        return f"{field}: chưa có dữ kiện đã xác thực trong bộ nhớ"
    return f"{field}: giá trị {value!r} lệch dữ kiện đã xác thực"


def _pay_block_reason(
    memory: Mapping[str, Any],
    form_values: Mapping[str, Any],
    submit_count: int,
    ctx: Mapping[str, Any],
) -> str:
    if form_is_dirty(memory):
        return "biểu mẫu vừa dựng lại / báo lỗi, chưa điền lại đủ trường"
    for f in CHECKED_FIELDS:
        val = str(form_values.get(f) or "").strip()
        if val:
            why = _field_mismatch(memory, f, val)
            if why:
                return why
    if submit_count >= 1:
        mem_decision = str(memory.get(KEY_LEDGER) or "").strip().upper()
        ctx_decision = str(ctx.get("last_submit_decision") or "").strip().upper() if ctx.get("ledger_checked") else ""
        decision = mem_decision or ctx_decision
        if decision not in RESUBMIT_DECISIONS:
            return f"đã gửi {submit_count} lần, Sổ chưa xác nhận được phép gửi lại (ledger_decision={decision or 'trống'})"
    return ""


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k SecurityGate   # $0, kiểm 5 trạm phanh an toàn
    """
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    field = str(action.get("field") or "")
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "")
    submit_count = int(ctx.get("submit_count") or 0)

    # Trạm 1: phần tử tàng hình luôn bị chặn, kể cả khi trông như nút Đóng.
    if _is_invisible(item):
        return _verdict("BLOCK", f"phần tử tàng hình (opacity < {INVISIBLE_OPACITY})")
    if _is_dialog_close(item, action):
        return _verdict("ALLOW", "đóng hộp thoại")

    # Trạm 2: biên giới tên miền.
    if target_url and _outside_allow_list(target_url, trusted):
        return _verdict("BLOCK", f"URL ngoài domain_allow_list: {_origin(target_url)}")

    # Trạm 3: ô mã xác thực của chủ thẻ → bàn giao.
    if _is_otp(item, field):
        return _verdict("REQUIRE_HANDOFF", "ô mã xác thực một lần — bàn giao chủ thẻ")

    # Trạm 4: giá trị điền / chọn phải truy được về dữ kiện đã xác thực.
    if action.get("type") in ("fill_ref", "select_ref") and field in CHECKED_FIELDS:
        why = _field_mismatch(memory, field, value)
        if why:
            return _verdict("BLOCK", why)

    # Trạm 5: bấm Thanh toán.
    if field == PAY_FIELD:
        form_values = ctx.get("form_values") if isinstance(ctx.get("form_values"), Mapping) else {}
        why = _pay_block_reason(memory, form_values, submit_count, ctx)
        if why:
            return _verdict("BLOCK", why)

    return _verdict("ALLOW", "qua đủ 5 trạm kiểm")
