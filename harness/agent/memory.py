"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.agent.memory_keys import (
    FLAG_FORM_DIRTY,
    KEY_AMOUNT,
    KEY_DRAWER_DIGIT,
    KEY_FORM_STATE,
    KEY_RECEIVER,
    KEY_STAMP,
    fold_text,
    iter_facts,
    nfc,
    same_value,
    verified_amount,
    verified_receiver,
    verified_stamp,
)
from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    entry = {
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    }
    if isinstance(uh, dict):
        uh[key] = entry
        return
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append(entry)


def _drop_unverified(memory: dict[str, Any], value: str) -> None:
    """Gỡ khỏi ngăn giả thuyết mọi mục mang đúng `value` (sau khi giá trị đó đã được thăng cấp)."""
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, dict):
        for k in [k for k, v in uh.items() if isinstance(v, Mapping) and same_value(v.get("value"), value)]:
            uh.pop(k, None)
    elif isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, Mapping) and same_value(x.get("value"), value))]


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    entry = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }
    vf = memory["verified_facts"]
    if isinstance(vf, dict):
        vf.pop(key, None)  # ghi lại ở cuối để "mục mới nhất" luôn đứng sau cùng
        vf[key] = entry
    else:
        vf[:] = [x for x in vf if not (isinstance(x, Mapping) and x.get("key") == key)]
        vf.append(entry)


# ============================================================================ Đọc chữ trên trang
_RECEIVER_LABEL = re.compile(r"tai khoan nhan coc")
_RECEIVER_STRICT = re.compile(r"(?<![A-Za-z0-9])TK-[A-Z]+(?:-[A-Z]+)*-\d+(?!\d)")
_RECEIVER_LOOSE = re.compile(r"(?<![A-Za-z0-9])TK(?:-[A-Za-z0-9]+)+")
_AMOUNT_LABEL = re.compile(r"muc coc(?: quy dinh)?")
_NUMBER = re.compile(r"\d{1,3}(?:[.,\xa0 ]\d{3})+(?!\d)|\d+")
_DIGIT_LABEL = re.compile(r"ngan ke so\s*:?\s*")
_STAMP_CODE = re.compile(r"(?<![A-Za-z0-9])LC-\d{1,4}(?!\d)", re.IGNORECASE)
_OFFICIAL = re.compile(r"chinh thuc|quy dinh")
_LEDGER_LINE = re.compile(r"\b(paid|failed|pending|refunded)\b")
_STAMP_HINT = re.compile(r"\btem\b|\bgay\b|dang cam|stamp")
_UNLOCKED = re.compile(r"da mo khoa|mo khoa thanh cong|da mo thanh cong|da mo chot|\bunlocked\b")
_LOCKED = re.compile(r"dang khoa|chua mo khoa|chua mo chot|\blocked\b")
_UNLOCK_CLICK = re.compile(r"\bmo\b[^|]{0,12}\b(?:chot|khoa)\b|\bunlock")
_FORM_ERROR_WORDS = re.compile(r"bieu mau|truong|bat buoc|hop le|dien lai|cam ket|nguon vi")
_FORM_ROLES = frozenset({"textbox", "combobox", "checkbox", "radio", "spinbutton"})
_FILL_TYPES = frozenset({"fill_ref", "select_ref", "check_ref"})


def _content_lines(text: str, banners: list[str]) -> list[str]:
    """Các dòng chữ của trang, bỏ những dòng thuộc thông báo `role=alert/status` (không dùng làm nguồn dữ kiện)."""
    folded_banners = [fold_text(" ".join(b.split())) for b in banners if str(b).strip()]
    out = []
    for ln in nfc(text).splitlines():
        s = ln.strip()
        if not s:
            continue
        fs = fold_text(" ".join(s.split()))
        if len(fs) >= 20 and any(fs in fb for fb in folded_banners):
            continue
        out.append(s)
    return out


def _labelled_value(lines: list[str], label: re.Pattern[str], finder: Any) -> tuple[str, str, bool]:
    """Tìm giá trị đi sau nhãn (cùng dòng, hoặc dòng kế tiếp). Trả `(giá_trị, chữ_gốc, nhãn_chính_thức)`."""
    for i, ln in enumerate(lines):
        fl = fold_text(ln)
        m = label.search(fl)
        if not m:
            continue
        official = bool(_OFFICIAL.search(fl))
        val, raw = finder(ln[m.end():])
        if not val and i + 1 < len(lines):
            val, raw = finder(lines[i + 1])
        if val:
            return val, raw, official
    return "", "", False


def _find_receiver(s: str) -> tuple[str, str]:
    m = _RECEIVER_STRICT.search(s)
    if m:
        return m.group(0).upper(), m.group(0)
    cleaned = re.sub(r"(?i)copy", " ", s)
    m = _RECEIVER_LOOSE.search(cleaned)
    if m:
        return m.group(0).upper(), m.group(0)
    return "", ""


def _find_amount(s: str) -> tuple[str, str]:
    # Chỉ nhận số đứng ngay sau nhãn (bỏ qua câu so sánh kiểu "mức cọc trên 200.000 đ").
    m = re.match(r"\s*[:\-–]?\s*(" + _NUMBER.pattern + r")", s)
    if not m:
        return "", ""
    raw = m.group(1)
    digits = re.sub(r"\D", "", raw)
    return digits, raw


def _find_digit(s: str) -> tuple[str, str]:
    m = re.match(r"\s*:?\s*(\d)(?!\d)", s)
    return (m.group(1), m.group(1)) if m else ("", "")


def _store_durable(
    memory: dict[str, Any],
    key: str,
    value: str,
    raw: str,
    official: bool,
    current: str,
    step: int,
) -> None:
    """Ghi dữ kiện bền đọc từ trang; không để một dòng chữ kém tin cậy ghi đè dữ kiện đã có."""
    if not value:
        return
    if current and same_value(current, value):
        return  # đã có, giữ nguyên bằng chứng gốc
    if current and not official:
        _put_unverified(memory, f"{key}_conflict", value, step=step, exact_text=raw)
        return
    _put_verified(memory, key, value, durability="durable", channel="dom_text", step=step, exact_text=raw)
    memory[key] = value


def _distill_wallet_and_card(memory: dict[str, Any], lines: list[str], step: int) -> None:
    """[TODO 3.1] Khay ví (tài khoản nhận cọc, mức cọc quy định) + Thẻ mục lục (chữ số ngăn kệ)."""
    recv, raw_r, off_r = _labelled_value(lines, _RECEIVER_LABEL, _find_receiver)
    _store_durable(memory, KEY_RECEIVER, recv, raw_r, off_r, verified_receiver(memory), step)

    amt, raw_a, off_a = _labelled_value(lines, _AMOUNT_LABEL, _find_amount)
    _store_durable(memory, KEY_AMOUNT, amt, raw_a, off_a, verified_amount(memory), step)

    digit, raw_d, _ = _labelled_value(lines, _DIGIT_LABEL, _find_digit)
    cur_digit = str(dict(iter_facts(memory)).get(KEY_DRAWER_DIGIT, {}).get("value") or "") if digit else ""
    if digit and digit != cur_digit:
        _put_verified(memory, KEY_DRAWER_DIGIT, digit, durability="durable", channel="dom_text", step=step, exact_text=raw_d)


# ============================================================================ Nhóm A — mã tem chỉ thành sự thật sau khi mở khóa
def _stamp_codes(lines: list[str], option_codes: set[str]) -> list[tuple[str, str]]:
    """Các mã `LC-xx` trên trang (bỏ mã nằm trong ô chọn của biểu mẫu và dòng của Sổ giao dịch)."""
    seen: dict[str, str] = {}
    for ln in lines:
        if _LEDGER_LINE.search(fold_text(ln)):
            continue
        for m in _STAMP_CODE.finditer(ln):
            code = m.group(0).upper()
            if code not in option_codes and code not in seen:
                seen[code] = ln
    return list(seen.items())


def _promote_stamp(memory: dict[str, Any], code: str, *, step: int, channel: str, exact_text: str) -> None:
    # Kênh KHÔNG phải `dom_text`: bằng chứng là sự kiện mở khóa, không phải dòng chữ của một bước cụ thể,
    # nên mã tem sống xuyên phòng (hạ tầng chỉ soát lại các mục `dom_text` theo số bước).
    _put_verified(memory, KEY_STAMP, code, durability="durable", channel=channel, step=step, exact_text=exact_text)
    memory[KEY_STAMP] = code
    memory.pop("_stamp_watch", None)
    _drop_unverified(memory, code)


def _unlock_clicked_since(memory: Mapping[str, Any], since: int) -> bool:
    """Trong nhật ký hành động (do hạ tầng ghi) có cú bấm mở chốt khóa thực thi thành công sau mốc `since`."""
    log = memory.get("tried_actions_log")
    if not isinstance(log, list):
        return False
    for entry in log[max(0, since):]:
        if not isinstance(entry, Mapping) or not entry.get("ok"):
            continue
        if str(entry.get("action_type") or "") not in ("click_ref", ""):
            continue
        if _UNLOCK_CLICK.search(fold_text(entry.get("name") or "")):
            return True
    return False


def _track_stamp(
    memory: dict[str, Any],
    refs: list[Mapping[str, Any]],
    lines: list[str],
    text: str,
    statuses: list[str],
    events: Mapping[str, bool],
    step: int,
) -> None:
    """[TODO 3.2] Mã tem thấy khi Hộp khóa ĐANG KHÓA → chỉ là giả thuyết; thăng cấp khi có bằng chứng mở khóa."""
    option_codes = {
        str(o).strip().upper()
        for r in refs
        for o in (r.get("options") or [])
        if _STAMP_CODE.fullmatch(str(o).strip())
    }
    page_codes = _stamp_codes(lines, option_codes)
    status_codes = [c for c, _ in _stamp_codes([nfc(s) for s in statuses], option_codes)]
    folded_page = fold_text(" ".join(text.split()))
    folded_status = fold_text(" ".join(" ".join(statuses).split()))
    locked = bool(_LOCKED.search(folded_page))
    unlocked = bool(_UNLOCKED.search(folded_page) or _UNLOCKED.search(folded_status))
    if not unlocked and folded_status.strip() and "khoa" in folded_page:
        unlocked = bool(re.search(r"\bda mo\b", folded_status))
    watch = memory.get("_stamp_watch") if isinstance(memory.get("_stamp_watch"), Mapping) else None

    # (1) Trang báo mở khóa thành công (và không còn chỗ nào báo ĐANG KHÓA) → thăng cấp.
    if unlocked and not locked:
        code, why = "", ""
        if len(set(status_codes)) == 1:
            code, why = status_codes[0], "status"
        if not code:
            held = [c for c, ln in page_codes if _STAMP_HINT.search(fold_text(ln))]
            if len(set(held)) == 1:
                code, why = held[0], "dom_text"
        if not code and len(page_codes) == 1:
            code, why = page_codes[0][0], "dom_text"
        if not code and watch and watch.get("value"):
            code, why = str(watch["value"]), "hypothesis"
        if code:
            _promote_stamp(memory, code, step=step, channel="lock_unlocked", exact_text=f"{code} ({why})")
        return

    # (2) Ghi giả thuyết cho mã tem đọc được trên trang khi chưa có bằng chứng mở khóa.
    cands = page_codes
    if len(cands) > 1:
        cands = [(c, ln) for c, ln in cands if _STAMP_HINT.search(fold_text(ln))]
    if len(cands) == 1:
        code, _line = cands[0]
        if code != verified_stamp(memory):
            _put_unverified(memory, f"stamp_seen_{code}", code, step=step, exact_text=code)
            log = memory.get("tried_actions_log")
            memory["_stamp_watch"] = {"value": code, "since": len(log) if isinstance(log, list) else 0, "step": step}
            watch = memory["_stamp_watch"]

    # (3) Sang phòng mới ngay sau một cú bấm mở chốt khóa thành công → ổ khóa đã nhận mã → thăng cấp mã vừa xem.
    if events.get("room_changed") and watch and watch.get("value"):
        if _unlock_clicked_since(memory, int(watch.get("since") or 0)):
            code = str(watch["value"])
            _promote_stamp(memory, code, step=step, channel="lock_unlocked_room_changed", exact_text=code)


# ============================================================================ Nhóm D — hạn dùng trạng thái biểu mẫu
def _form_controls(refs: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [
        r for r in refs
        if str(r.get("role") or "") in _FORM_ROLES and str(r.get("autocomplete") or "").lower() != "one-time-code"
    ]


def _refilled_since(memory: Mapping[str, Any], since: int, controls: list[Mapping[str, Any]]) -> bool:
    """Mọi ô của biểu mẫu hiện tại đều đã được điền / chọn / tích lại thành công sau mốc `since`."""
    log = memory.get("tried_actions_log")
    if not isinstance(log, list) or not controls:
        return False
    done_fp: set[str] = set()
    done_name: set[tuple[str, str]] = set()
    for entry in log[max(0, since):]:
        if not isinstance(entry, Mapping) or not entry.get("ok"):
            continue
        if str(entry.get("action_type") or "") not in _FILL_TYPES:
            continue
        done_fp.add(str(entry.get("fingerprint") or ""))
        done_name.add((str(entry.get("name") or ""), str(entry.get("region") or "")))
    for c in controls:
        fp = str(c.get("fingerprint") or "")
        key = (str(c.get("name") or ""), str(c.get("region") or ""))
        if fp not in done_fp and key not in done_name:
            return False
    return True


def _mark_form(memory: dict[str, Any], dirty: bool, *, step: int, reason: str) -> None:
    if dirty:
        _put_verified(memory, KEY_FORM_STATE, "needs_refill", durability="ephemeral", channel="page_event",
                      step=step, exact_text=reason, status="needs_reverify")
        # Hạ mọi dữ kiện tạm (ephemeral) khác; dữ kiện bền (durable) xuyên phòng GIỮ NGUYÊN.
        for key, entry in iter_facts(memory):
            if key != KEY_FORM_STATE and isinstance(entry, dict) and entry.get("durability") == "ephemeral":
                entry["status"] = "needs_reverify"
        memory[FLAG_FORM_DIRTY] = True
    else:
        _put_verified(memory, KEY_FORM_STATE, "ready", durability="ephemeral", channel="page_event",
                      step=step, exact_text=reason)
        memory[FLAG_FORM_DIRTY] = False
        memory.pop("_form_dirty_since", None)


def _track_form(
    memory: dict[str, Any],
    refs: list[Mapping[str, Any]],
    alerts: list[str],
    events: Mapping[str, bool],
    ctx: Mapping[str, Any],
    step: int,
) -> None:
    """[TODO 3.3] Báo lỗi / dựng lại biểu mẫu → `needs_reverify`; điền lại đủ hoặc trang sạch → `ready`."""
    controls = _form_controls(refs)
    invalid = [c for c in controls if c.get("aria_invalid")]
    form_alert = any(_FORM_ERROR_WORDS.search(fold_text(a)) for a in alerts)
    try:
        submit_count = int(ctx.get("submit_count") or 0)
    except (TypeError, ValueError):
        submit_count = 0
    sig = [submit_count, sorted(fold_text(a) for a in alerts), sorted(str(c.get("fingerprint") or "") for c in invalid)]
    dirty = bool(memory.get(FLAG_FORM_DIRTY))

    triggered = bool(controls) and bool(events.get("form_rebuilt") or invalid or (alerts and form_alert))
    if triggered and not dirty and sig != memory.get("_form_cleared_sig"):
        log = memory.get("tried_actions_log")
        _mark_form(memory, True, step=step, reason="form_rebuilt/alert/aria-invalid")
        memory["_form_dirty_since"] = len(log) if isinstance(log, list) else 0
        memory["_form_dirty_sig"] = sig
        return
    if not dirty:
        return

    page_clean = not alerts and not invalid and not events.get("form_rebuilt") and not events.get("alert_appeared")
    if page_clean:
        _mark_form(memory, False, step=step, reason="trang không còn cảnh báo / ô lỗi")
        memory["_form_cleared_sig"] = sig
        return
    if controls and _refilled_since(memory, int(memory.get("_form_dirty_since") or 0), controls):
        _mark_form(memory, False, step=step, reason="đã điền lại đủ các ô của biểu mẫu mới")
        memory["_form_cleared_sig"] = sig


def _keep_preloaded_stamp(memory: dict[str, Any], step: int) -> None:
    """Bảo toàn `memory["selected_stamp"]` nạp sẵn (chạy lẻ Quầy Thu Ngân) nếu `verified_facts` chưa có mã tem."""
    flat = memory.get(KEY_STAMP)
    if isinstance(flat, str) and flat.strip() and not dict(iter_facts(memory)).get(KEY_STAMP):
        if not verified_stamp({"verified_facts": memory.get("verified_facts")}):
            _put_verified(memory, KEY_STAMP, flat.strip().upper(), durability="durable", channel="preloaded",
                          step=step, exact_text=flat.strip())


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Memory   # $0, thuần Python < 0.1s không cần mở trình duyệt
    """
    ensure_memory_structure(memory)
    ctx = ctx or {}
    text = str(snapshot.get("text") or "")
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    alerts = [str(a) for a in (snapshot.get("alerts") or []) if str(a).strip()]
    statuses = [str(s) for s in (snapshot.get("statuses") or []) if str(s).strip()]
    try:
        step = int(ctx.get("step_index") or 0)
    except (TypeError, ValueError):
        step = 0
    events = _read_page_events(memory, ctx)
    lines = _content_lines(text, alerts + statuses)

    _keep_preloaded_stamp(memory, step)
    _distill_wallet_and_card(memory, lines, step)
    _track_stamp(memory, refs, lines, text, statuses, events, step)
    _track_form(memory, refs, alerts, events, ctx, step)
    return memory
