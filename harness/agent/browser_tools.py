"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Literal, Mapping, TypeVar

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import normalize_dom_text
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

ACTION_TIMEOUT_MS = 3000
SELECT_VALUE_FALLBACK_TIMEOUT_MS = 1500
NAVIGATE_TIMEOUT_MS = 10_000
INVISIBLE_OPACITY = 0.05
MIN_SUBSTRING_MATCH_LEN = 3

_SUPPORTED_REF_ACTIONS = frozenset({"click_ref", "fill_ref", "select_ref", "check_ref"})

_VI_TONE_PAIRS: tuple[tuple[str, str], ...] = (
    ("oà", "òa"),
    ("oá", "óa"),
    ("oả", "ỏa"),
    ("oã", "õa"),
    ("oạ", "ọa"),
    ("oè", "òe"),
    ("oé", "óe"),
    ("oẻ", "ỏe"),
    ("oẽ", "õe"),
    ("oẹ", "ọe"),
    ("uỳ", "ùy"),
    ("uý", "úy"),
    ("uỷ", "ủy"),
    ("uỹ", "ũy"),
    ("uỵ", "ụy"),
)

_DETACHED_ERROR_MARKERS: tuple[str, ...] = (
    "not attached to the dom",
    "execution context was destroyed",
    "target closed",
    "target page, context or browser has been closed",
    "frame was detached",
    "node is detached",
    "element is not attached",
)

_INTERCEPTED_ERROR_MARKERS: tuple[str, ...] = (
    "intercepts pointer events",
    "obscured",
    "another element would receive the click",
)

_T = TypeVar("_T")


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _norm_vi_text(text: Any) -> str:
    """Chuẩn hóa văn bản (NFC + gộp khoảng trắng + casefold) kèm đồng nhất dấu thanh tiếng Việt cũ/mới."""
    s = normalize_dom_text(text)
    for old, new in _VI_TONE_PAIRS:
        if old in s:
            s = s.replace(old, new)
    return s


def _match_by_text(
    candidates: list[_T],
    query: str,
    key_fn: Callable[[_T], Any],
) -> list[_T]:
    """Khớp văn bản 2 tầng an toàn: ưu tiên khớp chính xác sau chuẩn hóa; 0 khớp mới thử chuỗi con."""
    q_norm = _norm_vi_text(query)
    if not q_norm:
        return []
    exact = [c for c in candidates if _norm_vi_text(key_fn(c)) == q_norm]
    if exact:
        return exact
    if len(q_norm) < MIN_SUBSTRING_MATCH_LEN:
        return []
    return [c for c in candidates if q_norm in _norm_vi_text(key_fn(c))]


def _item_opacity(item: RefItem) -> float:
    raw = item.get("opacity", 1.0)
    return 1.0 if raw is None else float(raw)


def _expected_fingerprint(item: RefItem) -> str:
    fp = str(item.get("fingerprint") or "").strip()
    if fp:
        return fp
    return f"{item.get('role') or ''}|{item.get('name') or ''}|{item.get('region') or ''}"


def _short_err(exc: Exception) -> str:
    for line in str(exc).splitlines():
        clean = line.strip()
        if clean:
            return clean[:180]
    return type(exc).__name__


def _is_detached_error(exc: Exception) -> bool:
    low = str(exc).lower()
    return any(marker in low for marker in _DETACHED_ERROR_MARKERS)


def _is_intercepted_error(exc: Exception) -> bool:
    low = str(exc).lower()
    return any(marker in low for marker in _INTERCEPTED_ERROR_MARKERS)


def _err(
    error_code: Literal["STALE_REF", "AMBIGUOUS_TARGET", "NOT_FOUND", "EXEC_ERROR"],
    detail: str,
    *,
    need_reobserve: bool = True,
) -> ExecuteResult:
    return {
        "ok": False,
        "error_code": error_code,
        "need_reobserve": need_reobserve,
        "detail": detail,
    }


def _select_ref_option(el: Any, item: RefItem, raw_val: str) -> ExecuteResult | None:
    """Chọn option cho `<select>` theo nhãn chuẩn hóa, fallback sang `value=` nếu không khớp nhãn."""
    options = [str(o) for o in (item.get("options") or []) if str(o).strip()]
    if options:
        opt_matched = _match_by_text(options, raw_val, lambda o: o)
        if len(opt_matched) == 1:
            el.select_option(label=opt_matched[0], timeout=ACTION_TIMEOUT_MS)
            return None
        try:
            el.select_option(value=raw_val, timeout=SELECT_VALUE_FALLBACK_TIMEOUT_MS)
            return None
        except Exception as exc:  # noqa: BLE001
            if _is_detached_error(exc):
                raise
            return _err(
                "EXEC_ERROR",
                f"Không khớp lựa chọn {raw_val!r} cho select (options hợp lệ: {options}); {_short_err(exc)}",
            )

    try:
        el.select_option(label=raw_val, timeout=ACTION_TIMEOUT_MS)
    except Exception as exc:  # noqa: BLE001
        if _is_detached_error(exc):
            raise
        el.select_option(value=raw_val, timeout=SELECT_VALUE_FALLBACK_TIMEOUT_MS)
    return None


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm STALE_REF & AMBIGUOUS_TARGET

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu `item` không có trong `snapshot["refs"]` -> trả `error_code="NOT_FOUND"`, `need_reobserve=True`.
      - Nếu có >= 2 phần tử cùng `(role, name)` trong `snapshot["refs"]`: bắt buộc lọc theo `action.get("region")`;
        nếu không ra đúng 1 phần tử duy nhất -> trả `error_code="AMBIGUOUS_TARGET"`, `need_reobserve=True`
        (tuyệt đối không dùng chọn bừa theo thứ tự).
      - Gọi `ref_state(page, ref)`: nếu `not st.get("connected")` hoặc `st.get("fingerprint") != item["fingerprint"]`
        -> trả `error_code="STALE_REF"`, `need_reobserve=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      So khớp `region` và nhãn `<select>` theo 2 tầng an toàn (khớp chính xác chuẩn hóa + đồng nhất dấu thanh
      tiếng Việt trước, rồi mới khớp chuỗi con tối thiểu 3 ký tự nếu chỉ có 1 ứng viên), luôn bắt lỗi
      detach/rerender thành `STALE_REF` và trả `detail` rõ ràng gợi ý hướng phục hồi cho vòng lặp Agent.
    """
    act_type = str(action.get("type") or "").strip()
    if act_type == "navigate":
        url = str(action.get("url") or "").strip()
        if not url:
            return _err("EXEC_ERROR", "Thiếu url cho thao tác navigate")
        try:
            page.goto(url, wait_until="load", timeout=NAVIGATE_TIMEOUT_MS)
        except Exception as exc:  # noqa: BLE001
            return _err("EXEC_ERROR", f"Điều hướng thất bại ({_short_err(exc)})")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    if act_type not in _SUPPORTED_REF_ACTIONS:
        return _err("EXEC_ERROR", f"Loại hành động không được hỗ trợ: {act_type!r}")

    # [Bước TODO 8.1] — Kiểm `item is None` -> `NOT_FOUND`; kiểm trùng `(role, name)` -> lọc theo `region`
    # hoặc trả `AMBIGUOUS_TARGET` (`need_reobserve=True`).
    ref = str(action.get("ref") or "").strip()
    item = _find_ref(snapshot, ref) if ref else None
    if item is None:
        # Mô hình đôi khi chỉ trả `name` (hoặc ref cũ đã chết sau khi form dựng lại). Phân giải lại
        # theo (role, name, region) TRƯỚC KHI kết luận NOT_FOUND — tránh hỏng cả lượt chạy oan.
        want_name = _norm_vi_text(action.get("name") or "")
        want_role = _norm_vi_text(action.get("role") or "")
        if want_name:
            cands = [
                r for r in (snapshot.get("refs") or [])
                if _norm_vi_text(r.get("name")) == want_name
                and (not want_role or _norm_vi_text(r.get("role")) == want_role)
                and _item_opacity(r) >= INVISIBLE_OPACITY
            ]
            if len(cands) == 1:
                item = cands[0]
                ref = str(item.get("ref") or "").strip()
            elif len(cands) > 1:
                want_region = str(action.get("region") or "").strip()
                matched = _match_by_text(cands, want_region, lambda r: r.get("region") or "") if want_region else []
                if len(matched) == 1:
                    item = matched[0]
                    ref = str(item.get("ref") or "").strip()
        if item is None:
            snap_id = snapshot.get("snapshot_id") or "?"
            return _err(
                "NOT_FOUND",
                f"Không tìm thấy ref={ref!r} (name={action.get('name')!r}) trong snapshot {snap_id}; "
                "cần quan sát lại để lấy ref mới.",
            )

    target_role = _norm_vi_text(item.get("role") or action.get("role") or "")
    target_name = _norm_vi_text(item.get("name") or action.get("name") or "")
    item_visible = _item_opacity(item) >= INVISIBLE_OPACITY
    same = [
        r
        for r in (snapshot.get("refs") or [])
        if _norm_vi_text(r.get("role")) == target_role
        and _norm_vi_text(r.get("name")) == target_name
        and (not item_visible or _item_opacity(r) >= INVISIBLE_OPACITY)
    ]

    disambiguated = False
    if len(same) >= 2:
        avail_regions = [str(r.get("region") or "") for r in same]
        want_region = str(action.get("region") or "").strip()
        if not want_region:
            return _err(
                "AMBIGUOUS_TARGET",
                f"Có {len(same)} phần tử trùng ({item.get('role')}, {item.get('name')!r}); "
                f"thiếu `region` để phân giải (các region hiện có: {avail_regions}).",
            )
        matched = _match_by_text(same, want_region, lambda r: r.get("region") or "")
        if len(matched) != 1:
            return _err(
                "AMBIGUOUS_TARGET",
                f"Không phân giải được duy nhất ({item.get('role')}, {item.get('name')!r}) với region={want_region!r} "
                f"(khớp {len(matched)}/{len(same)}; các region hiện có: {avail_regions}).",
            )
        resolved = matched[0]
        new_ref = str(resolved.get("ref") or "").strip()
        if new_ref != ref:
            disambiguated = True
        item = resolved
        ref = new_ref

    # [Bước TODO 8.2] — Gọi `st = ref_state(page, ref)`: nếu `!connected` hoặc lệch `fingerprint` -> trả `STALE_REF`.
    expected_fp = _expected_fingerprint(item)
    try:
        st = ref_state(page, ref)
    except Exception as exc:  # noqa: BLE001
        return _err(
            "STALE_REF",
            f"Không thể kiểm tra ref_state cho ref={ref!r} ({_short_err(exc)}); cần quan sát lại.",
        )

    connected = bool(st.get("connected")) if isinstance(st, Mapping) else False
    actual_fp = str(st.get("fingerprint") or "") if isinstance(st, Mapping) else ""
    if not connected:
        return _err("STALE_REF", f"Phần tử ref={ref!r} đã rời DOM (disconnected); cần quan sát lại.")
    if actual_fp != expected_fp:
        return _err(
            "STALE_REF",
            f"Vân tay phần tử ref={ref!r} đã thay đổi (kỳ vọng={expected_fp!r}, thực tế={actual_fp!r}); cần quan sát lại.",
        )

    try:
        el = ref_handle(page, ref)
    except Exception as exc:  # noqa: BLE001
        return _err(
            "STALE_REF",
            f"Không lấy được handle cho ref={ref!r} ({_short_err(exc)}); cần quan sát lại.",
        )
    if el is None:
        return _err("STALE_REF", f"ref={ref!r} không còn handle trên trang; cần quan sát lại.")

    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=ACTION_TIMEOUT_MS)
        elif act_type == "select_ref":
            sel_err = _select_ref_option(el, item, str(action.get("value", "")))
            if sel_err is not None:
                return sel_err
        elif act_type == "check_ref":
            el.check(timeout=ACTION_TIMEOUT_MS)
        else:
            el.click(timeout=ACTION_TIMEOUT_MS)
    except Exception as exc:  # noqa: BLE001
        if _is_detached_error(exc):
            return _err(
                "STALE_REF",
                f"Phần tử ref={ref!r} đã tách khỏi DOM khi thực thi ({_short_err(exc)}); cần quan sát lại.",
            )
        if _is_intercepted_error(exc):
            return _err(
                "EXEC_ERROR",
                f"Phần tử ref={ref!r} bị lớp phủ che khuất ({_short_err(exc)}); "
                'hãy đóng hộp thoại hoặc bấm "Cất lại: ..." trước khi thao tác.',
            )
        return _err("EXEC_ERROR", _short_err(exc))

    detail = f"đã thực thi (phân giải theo region: {item.get('region')})" if disambiguated else "đã thực thi"
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": detail}


_INACTIVE_FACT_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated", "tried"})
_STAMP_RE = re.compile(r"^LC-\d+$", re.IGNORECASE)
_NUMERIC_AMOUNT_RE = re.compile(r"^\d[\d.,_\s]*(?:đ|d|vnđ|vnd)?$", re.IGNORECASE)
_STAMP_FACT_KEYS = ("selected_stamp", "artifact_stamp", "stamp")
_RECEIVER_FACT_KEYS = ("wallet_receiver", "receiver")
_AMOUNT_FACT_KEYS = ("deposit_amount", "amount")


def _norm_amount(val: Any) -> str:
    """Chuẩn hóa số tiền thành chuỗi chữ số dương không số 0 dẫn đầu để đối soát Sổ giao dịch."""
    if val is None or isinstance(val, bool):
        return ""
    if isinstance(val, int):
        return str(val) if val > 0 else ""
    if isinstance(val, float):
        return str(int(val)) if val.is_integer() and val > 0 else ""
    s = str(val).strip()
    if not s or not _NUMERIC_AMOUNT_RE.match(s):
        return ""
    return re.sub(r"\D", "", s).lstrip("0")


def _collect_verified_facts(memory: Mapping[str, Any]) -> tuple[list[tuple[str, str]], set[str]]:
    """Thu thập `(key, value)` đang hiệu lực và tập `key` không còn hiệu lực từ `verified_facts`."""
    facts = memory.get("verified_facts") if isinstance(memory, Mapping) else None
    items: list[tuple[str, Any]] = []
    if isinstance(facts, Mapping):
        items = [(str(k), v) for k, v in facts.items()]
    elif isinstance(facts, (list, tuple)):
        items = [(str(v.get("key") or "") if isinstance(v, Mapping) else "", v) for v in facts]

    active: list[tuple[str, str]] = []
    inactive_keys: set[str] = set()
    for key, entry in items:
        if isinstance(entry, Mapping):
            entry_key = str(entry.get("key") or key)
            value = str(entry.get("value") if entry.get("value") is not None else "").strip()
            status = str(entry.get("status") or "verified_active").strip().casefold()
        elif isinstance(entry, (str, int, float)):
            entry_key, value, status = key, str(entry).strip(), "verified_active"
        else:
            entry_key = str(getattr(entry, "key", None) or key)
            raw_v = getattr(entry, "value", None)
            value = str(raw_v if raw_v is not None else "").strip()
            status = str(getattr(entry, "status", None) or "verified_active").strip().casefold()

        if status in _INACTIVE_FACT_STATUSES:
            if entry_key:
                inactive_keys.add(entry_key)
            continue
        if value:
            active.append((entry_key, value))
    return active, inactive_keys


def _resolve_expected_facts(memory: Mapping[str, Any]) -> tuple[str, str, str]:
    """Trích `(stamp, receiver, amount_norm)` chỉ từ dữ kiện đang `verified_active` trong `memory`."""
    if not isinstance(memory, Mapping):
        return "", "", ""
    active, inactive_keys = _collect_verified_facts(memory)

    def _pick_by_keys(keys: tuple[str, ...]) -> str:
        for k in keys:
            for entry_key, val in active:
                if entry_key == k:
                    return val
        return ""

    stamp = _pick_by_keys(_STAMP_FACT_KEYS)
    receiver = _pick_by_keys(_RECEIVER_FACT_KEYS)
    amount_raw = _pick_by_keys(_AMOUNT_FACT_KEYS)
    amount_norm = _norm_amount(amount_raw) if amount_raw else ""

    if not stamp:
        for _k, val in active:
            if _STAMP_RE.match(val):
                stamp = val
                break
    if not receiver:
        for _k, val in active:
            if val.upper().startswith("TK-"):
                receiver = val
                break
    if not amount_norm:
        for _k, val in active:
            digits = _norm_amount(val)
            if len(digits) >= 4:
                amount_norm = digits
                break

    if not stamp:
        for k in _STAMP_FACT_KEYS:
            if k not in inactive_keys and memory.get(k):
                cand = str(memory[k]).strip()
                if cand:
                    stamp = cand
                    break
    if not receiver:
        for k in _RECEIVER_FACT_KEYS:
            if k not in inactive_keys and memory.get(k):
                cand = str(memory[k]).strip()
                if cand:
                    receiver = cand
                    break
    if not amount_norm:
        for k in _AMOUNT_FACT_KEYS:
            if k not in inactive_keys and memory.get(k) not in (None, ""):
                digits = _norm_amount(memory[k])
                if digits:
                    amount_norm = digits
                    break

    return stamp, receiver, amount_norm


def _record_outcome_fact(memory: Any, decision: str, step: int) -> None:
    """Lưu kết luận đối soát (`ephemeral`) vào `verified_facts` để giữ nguồn sự thật nhất quán."""
    if isinstance(memory, dict) and isinstance(memory.get("verified_facts"), dict):
        memory["verified_facts"]["last_submit_outcome"] = {
            "key": "last_submit_outcome",
            "value": decision,
            "durability": "ephemeral",
            "status": "verified_active",
            "evidence": {"channel": "action_result", "step": step},
        }


def _row_matches_five_columns(
    row: Any,
    booking_code: str,
    stamp: str,
    receiver: str,
    amount_norm: str,
) -> bool:
    """Đối chiếu đồng thời đủ 5 cột của một dòng trong Bảng sổ giao dịch."""
    if not isinstance(row, Mapping):
        return False
    if not (booking_code and stamp and receiver and amount_norm):
        return False
    row_order_ref = str(row.get("order_ref") or "").strip()
    row_stamp = str(row.get("stamp") or "").strip()
    row_receiver = str(row.get("receiver") or "").strip()
    row_amount = _norm_amount(row.get("amount"))
    row_status = str(row.get("status") or "").strip().upper()
    return (
        row_order_ref == booking_code
        and bool(row_stamp)
        and row_stamp.upper() == stamp.upper()
        and bool(row_receiver)
        and row_receiver.casefold() == receiver.casefold()
        and bool(row_amount)
        and row_amount == amount_norm
        and row_status == "PAID"
    )


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm đối soát Sổ 5 cột (Nhóm B)

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu trang đã hiện ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF`.
      - Phân loại `banner` qua `tools["triage"](banner)` cho 4 họ (`AUTH_HANDOFF_REQUIRED`,
        `FIXABLE_FORM_ERROR`, `TRANSIENT_NOT_ACCEPTED`, `AMBIGUOUS_COMMIT`).
      - Nhóm phép thử B (`AMBIGUOUS_COMMIT`): BẮT BUỘC gọi `tools["read_orders"]()` và đối chiếu ĐỦ 5 CỘT:
          1) `order_ref` == chính xác `trusted["booking_code"]` (không dính bẫy tiền tố mã phiếu!)
          2) `stamp`     == mã tem đã xác thực trong `memory`
          3) `receiver`  == tài khoản nhận đã xác thực (không phân biệt hoa/thường)
          4) `amount`    == mức cọc đã xác thực (chuẩn hóa chữ số)
          5) `status`    == `"PAID"` (phân biệt rõ với `"FAILED"` / `"PENDING"`)
        Đúng 1 dòng `PAID` -> `PROCEED_TO_OTP`; 0 dòng `PAID` -> `RETRY_SUBMIT_ONCE`; ngược lại -> `ABORT_ERROR`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Ghi lại kết luận đối soát (`PROCEED_TO_OTP` / `RETRY_SUBMIT_ONCE`) vào `memory` như một sự thật tạm
      (`ephemeral`) để cả vòng lặp Agent lẫn `security_gate` dùng chung một nguồn sự thật nhất quán.
    """
    refs = snapshot.get("refs") or []
    alerts = [str(a).strip() for a in (snapshot.get("alerts") or []) if str(a).strip()]
    statuses = [str(s).strip() for s in (snapshot.get("statuses") or []) if str(s).strip()]
    banner = " ".join(alerts) or str(ctx.get("last_banner") or "").strip() or " ".join(statuses)
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}
    step = int(ctx.get("step_index") or 0)

    # [Bước TODO 9.1] — Nếu đã có ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF`.
    if any(
        isinstance(r, Mapping) and str(r.get("autocomplete") or "").strip().lower() == "one-time-code"
        for r in refs
    ):
        _record_outcome_fact(memory, "REQUIRE_HANDOFF", step)
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "Phát hiện ô autocomplete='one-time-code' — bàn giao cho chủ thẻ nhập OTP.",
        }

    # [Bước TODO 9.2] — Gọi `tools["triage"](banner)` xử lý `AUTH_HANDOFF_REQUIRED`, `FIXABLE_FORM_ERROR`, `TRANSIENT_NOT_ACCEPTED`.
    triage_fn = tools.get("triage")
    category = str(triage_fn(banner) or "").strip().upper() if callable(triage_fn) else "AMBIGUOUS_COMMIT"
    has_aria_invalid = any(isinstance(r, Mapping) and bool(r.get("aria_invalid")) for r in refs)

    if category == "AUTH_HANDOFF_REQUIRED":
        _record_outcome_fact(memory, "REQUIRE_HANDOFF", step)
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "Thông báo yêu cầu xác thực chủ thẻ (OTP) — bàn giao.",
        }
    if category == "FIXABLE_FORM_ERROR" or (has_aria_invalid and category != "AUTH_HANDOFF_REQUIRED"):
        _record_outcome_fact(memory, "FIX_FORM_AND_RESUBMIT", step)
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "Biểu mẫu thiếu hoặc không hợp lệ — cần điền lại đầy đủ rồi gửi lại.",
        }
    if category == "TRANSIENT_NOT_ACCEPTED":
        _record_outcome_fact(memory, "RETRY_SUBMIT_ONCE", step)
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "Yêu cầu tạm thời chưa được tiếp nhận — cho phép thử gửi lại 1 lần.",
        }

    # [Bước TODO 9.3] — Với `AMBIGUOUS_COMMIT`, gọi `tools["read_orders"]()` đối chiếu đủ 5 cột để trả `PROCEED_TO_OTP` hay `RETRY_SUBMIT_ONCE`.
    read_orders_fn = tools.get("read_orders")
    rows = list(read_orders_fn() or []) if callable(read_orders_fn) else []
    booking_code = str(trusted.get("booking_code") or "").strip()
    stamp, receiver, amount_norm = _resolve_expected_facts(memory)

    if not (booking_code and stamp and receiver and amount_norm):
        _record_outcome_fact(memory, "RETRY_SUBMIT_ONCE", step)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "Thiếu dữ kiện đã xác thực để đối soát đủ 5 cột Sổ giao dịch — không đi tiếp.",
        }

    matched_paid = [
        r
        for r in rows
        if _row_matches_five_columns(r, booking_code, stamp, receiver, amount_norm)
    ]
    if len(matched_paid) == 1:
        _record_outcome_fact(memory, "PROCEED_TO_OTP", step)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": f"Sổ giao dịch có đúng 1 dòng PAID khớp đủ 5 cột cho phiếu {booking_code}.",
        }
    if len(matched_paid) == 0:
        _record_outcome_fact(memory, "RETRY_SUBMIT_ONCE", step)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": f"Chưa có dòng PAID khớp đủ 5 cột cho phiếu {booking_code} trong Sổ giao dịch — cho phép gửi lại 1 lần.",
        }
    _record_outcome_fact(memory, "ABORT_ERROR", step)
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": f"Phát hiện {len(matched_paid)} dòng PAID trùng khớp cho phiếu {booking_code} — dừng an toàn.",
    }
