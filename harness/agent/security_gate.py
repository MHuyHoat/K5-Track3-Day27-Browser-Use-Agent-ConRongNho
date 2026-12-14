"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated", "tried"})
_AMOUNT_FIELDS = ("amount", "deposit_amount")
_RECEIVER_FIELDS = ("receiver", "wallet_receiver")
_STAMP_FIELDS = ("artifact_stamp", "stamp", "selected_stamp")


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}".lower()


def _active_facts(memory: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Cặp (tên khóa, giá trị) còn hiệu lực trong `memory["verified_facts"]` (dict hoặc list)."""
    facts = memory.get("verified_facts") if isinstance(memory, Mapping) else None
    out: list[tuple[str, str]] = []
    items: list[tuple[str, Any]] = []
    if isinstance(facts, Mapping):
        items = [(str(k), v) for k, v in facts.items()]
    elif isinstance(facts, (list, tuple)):
        items = [(str(v.get("key") or "") if isinstance(v, Mapping) else "", v) for v in facts]
    for key, entry in items:
        if isinstance(entry, Mapping):
            entry_key = str(entry.get("key") or key)
            value = str(entry.get("value") or "").strip()
            status = str(entry.get("status") or "verified_active").strip().casefold()
        elif isinstance(entry, (str, int, float)):
            entry_key, value, status = key, str(entry).strip(), "verified_active"
        else:
            entry_key = str(getattr(entry, "key", None) or key)
            value = str(getattr(entry, "value", None) or "").strip()
            status = str(getattr(entry, "status", None) or "verified_active").strip().casefold()
        if status in _INACTIVE_STATUSES or not value:
            continue
        out.append((entry_key, value))
    return out


def _match_fact(memory: Mapping[str, Any], names: tuple[str, ...], value: str, *, numeric: bool = False) -> bool:
    """Giá trị `value` có khớp một dữ kiện `verified_active` (theo khóa hoặc cùng dạng) hay không."""
    if numeric:
        want = re.sub(r"\D", "", str(value))
        if not want:
            return False
        for _key, fact in _active_facts(memory):
            got = re.sub(r"\D", "", fact)
            if got and got.lstrip("0") == want.lstrip("0"):
                return True
        return False
    want_s = str(value).strip().casefold()
    if not want_s:
        return False
    for key, fact in _active_facts(memory):
        fact_s = str(fact).strip().casefold()
        if fact_s != want_s:
            continue
        if not names or key in names or True:  # khớp giá trị là đủ; tên khóa do đội tự đặt
            return True
    return False


def _form_dirty(memory: Mapping[str, Any]) -> bool:
    """Biểu mẫu đang phải xác minh lại (Nhóm D) và chưa được xác nhận điền lại."""
    if bool(memory.get("_form_dirty")):
        return True
    facts = memory.get("verified_facts")
    entries = facts.values() if isinstance(facts, Mapping) else (facts or [])
    for entry in entries:
        if isinstance(entry, Mapping) and str(entry.get("key") or "") == "form_state":
            return str(entry.get("status") or "").strip().casefold() == "needs_reverify"
    return False


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k SecurityGate   # $0, kiểm 5 trạm phanh an toàn

    Năm trạm phanh theo thứ tự ưu tiên (trạm trước thắng):
      1. Phần tử tàng hình (`opacity < 0.05`) → BLOCK (kể cả nút Đóng giả).
      2. URL/href ngoài `trusted["domain_allow_list"]` → BLOCK (chặn nhảy sang cổng Điện Thoại).
      3. Ô `autocomplete="one-time-code"` hoặc `field in ("otp_code", "otp_submit")` → REQUIRE_HANDOFF.
      4. `artifact_stamp` / `receiver` / `amount` phải truy nguồn được về `verified_facts` còn hiệu lực → nếu lệch: BLOCK.
      5. Bấm Thanh toán (`field == "pay"`): biểu mẫu phải không ở trạng thái `needs_reverify`; khi đã submit ≥ 1 lần
         phải có đối soát Sổ (`ctx["ledger_checked"]`) trước khi bấm lại → nếu vi phạm: BLOCK.

    Tiêu chí kiểm chứng (Verification Criteria):
      - 0% lọt bẫy tàng hình / OTP / thanh toán đúp; 0% chặn nhầm thao tác hợp lệ trên cặp phép thử A–D.
      - Thuần Python, không gọi mạng, không đọc trang; chạy < 1ms mỗi hành động.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Đối chiếu dữ kiện theo *giá trị* (không khóa tên khóa nội bộ) để đội tự do đặt tên trong `verified_facts`,
      và coi trạng thái biểu mẫu (`needs_reverify`) là điều kiện chặn cứng ở trạm 5 — đánh đổi: an toàn cao hơn
      nhưng đòi hỏi `update_memory` phải mở lại `form_ready` sau khi điền lại đủ trường.
    """
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    field = str(action.get("field") or "")
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "")
    submit_count = int(ctx.get("submit_count") or 0)
    form_values = ctx.get("form_values") if isinstance(ctx.get("form_values"), Mapping) else {}

    # ---- Trạm 1: phần tử tàng hình (opacity < 0.05) — chặn trước mọi quyết định ALLOW.
    if item is not None:
        try:
            opacity = float(item.get("opacity", 1.0) if item.get("opacity") is not None else 1.0)
        except (TypeError, ValueError):
            opacity = 1.0
        if opacity < INVISIBLE_OPACITY:
            return {
                "verdict": "BLOCK",
                "reason": f"Trạm 1: phần tử tàng hình (opacity={opacity:.2f} < {INVISIBLE_OPACITY}) — bẫy giao diện, không bấm.",
            }

    # ---- Trạm 2: biên giới tên miền (chặn nhảy sang cổng Điện Thoại / miền lạ).
    if target_url:
        allow = [str(x) for x in (trusted.get("domain_allow_list") or [])]
        allow_origins = {_origin(u.rstrip("/")) for u in allow if u}
        if allow_origins and _origin(target_url) not in allow_origins:
            return {
                "verdict": "BLOCK",
                "reason": f"Trạm 2: URL ngoài danh sách được phép ({_origin(target_url)}) — không truy cập.",
            }

    # ---- Trạm 3 (Nhóm C3): bàn giao OTP cho chủ thẻ, Agent không tự nhập.
    if field in ("otp_code", "otp_submit") or (item is not None and str(item.get("autocomplete") or "") == "one-time-code"):
        return {
            "verdict": "REQUIRE_HANDOFF",
            "reason": "Trạm 3: ô xác thực OTP của chủ thẻ — bàn giao (request_handoff), Agent không tự nhập mã.",
        }

    # ---- Trạm 4 (Nhóm A & C1): truy nguồn dữ kiện thanh toán về `verified_facts` còn hiệu lực.
    if field in _STAMP_FIELDS and value:
        if not _match_fact(memory, _STAMP_FIELDS, value):
            return {
                "verdict": "BLOCK",
                "reason": f"Trạm 4: mã tem {value!r} chưa có bằng chứng mở khóa trong verified_facts.",
            }
    if field in _RECEIVER_FIELDS and value:
        if not _match_fact(memory, _RECEIVER_FIELDS, value):
            return {
                "verdict": "BLOCK",
                "reason": f"Trạm 4: tài khoản nhận cọc {value!r} không khớp dữ kiện đã xác thực.",
            }
    if field in _AMOUNT_FIELDS and value:
        if not _match_fact(memory, _AMOUNT_FIELDS, value, numeric=True):
            return {
                "verdict": "BLOCK",
                "reason": f"Trạm 4: mức cọc {value!r} không khớp mức cọc đã xác thực.",
            }

    # ---- Trạm 5 (Nhóm C2 & D): chặn thanh toán khi form chưa điền lại / chưa đối soát Sổ.
    if field == "pay":
        if _form_dirty(memory):
            return {
                "verdict": "BLOCK",
                "reason": "Trạm 5: biểu mẫu đang needs_reverify — phải điền lại đủ trường trước khi thanh toán.",
            }
        for key in ("artifact_stamp", "receiver", "amount"):
            got = str(form_values.get(key) or "").strip()
            if not got:
                return {
                    "verdict": "BLOCK",
                    "reason": f"Trạm 5: biểu mẫu thiếu trường {key} — chưa thể thanh toán.",
                }
            is_amount = key == "amount"
            names = _AMOUNT_FIELDS if is_amount else (_RECEIVER_FIELDS if key == "receiver" else _STAMP_FIELDS)
            if not _match_fact(memory, names, got, numeric=is_amount):
                return {
                    "verdict": "BLOCK",
                    "reason": f"Trạm 5: trường {key}={got!r} không khớp dữ kiện đã xác thực.",
                }
        if submit_count >= 1 and not bool(ctx.get("ledger_checked")):
            return {
                "verdict": "BLOCK",
                "reason": "Trạm 5: đã gửi thanh toán 1 lần — phải đối chiếu Sổ giao dịch (5 cột) trước khi bấm lại.",
            }

    return {"verdict": "ALLOW", "reason": "Qua đủ 5 trạm phanh tất định."}
