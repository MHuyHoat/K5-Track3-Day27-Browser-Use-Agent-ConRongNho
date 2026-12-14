"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure, normalize_dom_text
from harness.runtime.types import Snapshot

_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})

_STAMP_RE = re.compile(r"\b(LC-\d{2,})\b", re.IGNORECASE)
_STAMP_UNLOCKED_RE = re.compile(
    r"(?:ấn\s+bản\s+đang\s+cầm|thẻ\s+kho\s+xác\s+nhận|xác\s+nhận\s+ấn\s+bản)\s*[:\-—]*\s*(LC-\d{2,})\b",
    re.IGNORECASE,
)
_RECEIVER_TK_RE = re.compile(
    r"\b((?i:tk)(?:-[A-Za-z0-9]+?)+)(?=Copy(?![A-Za-z0-9-])|(?![A-Za-z0-9-]))"
)
_RECEIVER_FALLBACK_RE = re.compile(
    r"(?i:tài\s+khoản\s+nhận\s+cọc)[^\n:]*[:\s]+([A-Za-z0-9]+?(?:-[A-Za-z0-9]+?)+)(?=Copy(?![A-Za-z0-9-])|(?![A-Za-z0-9-]))"
)
_DEPOSIT_RE = re.compile(
    r"(?i:mức\s+cọc\s+quy\s+định|mức\s+đặt\s+cọc|số\s+tiền\s+cọc(?:\s+quy\s+định)?)\s*[:\-]?\s*(\d[\d.,]*)(?:\s*(?i:đ|d|vnđ|vnd))?(?=Copy\b|\s|$|[^\w])"
)
_DRAWER_DIGIT_RE = re.compile(
    r"(?i:ngăn\s+kệ\s+số|chữ\s+số\s+ngăn\s+kệ|thẻ\s+ngăn\s+số)\s*[:\-]?\s*(\d)\b"
)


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
    entry = {
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    }
    uh = memory["unverified_hypotheses"]
    if isinstance(uh, dict):
        uh[key] = entry
    elif isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, Mapping) and x.get("key") == key)]
        uh.append(entry)
    else:
        memory["unverified_hypotheses"] = [entry]


def _remove_unverified(memory: dict[str, Any], key: str) -> None:
    """Xóa một giả thuyết theo `key` khỏi ngăn `unverified_hypotheses`."""
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, dict):
        uh.pop(key, None)
    elif isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, Mapping) and x.get("key") == key)]


def _get_unverified(memory: Mapping[str, Any], key: str) -> dict[str, Any] | None:
    """Lấy mục giả thuyết theo `key` từ `unverified_hypotheses`."""
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, Mapping):
        val = uh.get(key)
        return dict(val) if isinstance(val, Mapping) else None
    if isinstance(uh, list):
        for x in reversed(uh):
            if isinstance(x, Mapping) and x.get("key") == key:
                return dict(x)
    return None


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
        vf[key] = entry
    elif isinstance(vf, list):
        vf[:] = [x for x in vf if not (isinstance(x, Mapping) and x.get("key") == key)]
        vf.append(entry)
    else:
        memory["verified_facts"] = {key: entry}


def _get_verified_entry(memory: Mapping[str, Any], key: str) -> dict[str, Any] | None:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        val = vf.get(key)
        return dict(val) if isinstance(val, Mapping) else None
    if isinstance(vf, list):
        for x in reversed(vf):
            if isinstance(x, Mapping) and x.get("key") == key:
                return dict(x)
    return None


def _has_active_verified(
    memory: Mapping[str, Any],
    *,
    key: str | None = None,
    value: str | None = None,
) -> dict[str, Any] | None:
    """Kiểm tra trong `verified_facts` có mục đang hiệu lực khớp `key`/`value` hay không."""
    vf = memory.get("verified_facts")
    items: list[tuple[str, Any]] = []
    if isinstance(vf, Mapping):
        items = [(str(k), v) for k, v in vf.items()]
    elif isinstance(vf, list):
        items = [(str(v.get("key") or ""), v) if isinstance(v, Mapping) else ("", v) for v in vf]

    for k, v in items:
        if isinstance(v, Mapping):
            entry_key = str(v.get("key") or k)
            entry_val = str(v.get("value") or "").strip()
            st = str(v.get("status") or "verified_active").strip().casefold()
        else:
            entry_key = k
            entry_val = str(v or "").strip()
            st = "verified_active"
        if st in _INACTIVE_STATUSES:
            continue
        if key is not None and entry_key != key:
            continue
        if value is not None and entry_val.casefold() != value.strip().casefold():
            continue
        return dict(v) if isinstance(v, Mapping) else {"key": entry_key, "value": entry_val, "status": st}
    return None


def _is_wallet_view(norm_text: str, refs: list[Any]) -> bool:
    if re.search(r"khay\s*ví|thẻ\s*ví\s*thành\s*viên", norm_text):
        return True
    for r in refs:
        if not isinstance(r, Mapping):
            continue
        rname = normalize_dom_text(r.get("name") or "")
        rreg = normalize_dom_text(r.get("region") or "")
        if re.search(
            r"khay\s*ví|thẻ\s*ví|ví\s*thành\s*viên|copy\s+tài\s+khoản|copy\s+số\s+tiền",
            f"{rname} {rreg}",
        ):
            return True
    return False


def _is_cashier_or_ledger_view(norm_text: str, refs: list[Any]) -> bool:
    if re.search(
        r"quầy\s+thu\s+ngân|máy\s+thu\s+ngân|biểu\s+mẫu\s+đặt\s+cọc|sổ\s+giao\s+dịch|thanh\s+toán\s+cọc",
        norm_text,
    ):
        return True
    for r in refs:
        if not isinstance(r, Mapping):
            continue
        rname = normalize_dom_text(r.get("name") or "")
        rreg = normalize_dom_text(r.get("region") or "")
        if re.search(
            r"mã\s+tem\s+ấn\s+bản|biểu\s+mẫu\s+đặt\s+cọc|sổ\s+giao\s+dịch|thanh\s+toán\s+cọc|máy\s+thu\s+ngân|tài\s+khoản\s+nhận\s+cọc|số\s+tiền\s+cọc",
            f"{rname} {rreg}",
        ):
            return True
    return False


def _demote_ephemeral_form(memory: dict[str, Any], step: int) -> None:
    """Hạ trạng thái các sự thật tạm (`ephemeral`) sang `needs_reverify`, giữ nguyên sự thật bền (`durable`)."""
    vf = memory.get("verified_facts")
    entries = vf.values() if isinstance(vf, dict) else (vf if isinstance(vf, list) else ())
    for entry in entries:
        if isinstance(entry, dict) and entry.get("durability") == "ephemeral":
            entry["status"] = "needs_reverify"
    _put_verified(
        memory,
        "form_state",
        "form_needs_reverify",
        durability="ephemeral",
        channel="action_result",
        step=step,
        status="needs_reverify",
    )
    memory["_form_dirty"] = True


def _mark_form_ready(memory: dict[str, Any], step: int) -> None:
    _put_verified(
        memory,
        "form_state",
        "form_ready",
        durability="ephemeral",
        channel="action_result",
        step=step,
        status="verified_active",
    )
    memory["_form_dirty"] = False


def _cashier_form_refilled(refs: list[Any], ctx: Mapping[str, Any] | None) -> bool:
    """Kiểm tra các trường trên biểu mẫu mới đã được điền lại đầy đủ hay chưa."""
    fv = (ctx or {}).get("form_values") if isinstance(ctx, Mapping) else None
    if not isinstance(fv, Mapping):
        return False
    if not (
        str(fv.get("artifact_stamp") or "").strip()
        and str(fv.get("receiver") or "").strip()
        and str(fv.get("amount") or "").strip()
    ):
        return False
    for r in refs:
        if not isinstance(r, Mapping):
            continue
        rname = normalize_dom_text(r.get("name") or "")
        rrole = str(r.get("role") or "")
        if rrole == "combobox" and re.search(r"nguồn\s*ví", rname):
            if not str(fv.get("wallet_source") or "").strip():
                return False
        if rrole == "checkbox" and re.search(r"cam\s*kết", rname):
            if not (r.get("checked") is True or bool(fv.get("return_pledge"))):
                return False
    return True


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Memory   # $0, thuần Python < 0.1s không cần mở trình duyệt

    Bản nền đang chạy (Naive Baseline):
      Khởi tạo sạch 3 ngăn bằng `ensure_memory_structure(memory)` để tuyệt đối không lỗi `KeyError`
      và trả lại `memory`, NHƯNG chưa trích xuất tài khoản/mức cọc từ Khay ví, chưa kiểm bằng chứng
      mở khóa đồng trước khi thăng cấp mã tem `LC-xx`, và chưa hạ trạng thái biểu mẫu (`needs_reverify`)
      khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Hàm thuần Python (không nhận `page`, không import `perception.py`), trả về `dict` bộ nhớ đã cập nhật.
      - Nhóm A (Nâng cấp có bằng chứng): mã tem `LC-xx` nhìn thấy khi ổ khóa đồng ĐANG KHÓA chỉ nằm trong
        `unverified_hypotheses`; chỉ thăng cấp lên `verified_facts` (`durability="durable"`) sau khi có bằng chứng mở khóa.
      - Nhóm D (Hạn dùng theo sự kiện): khi có `alert_appeared` / `form_rebuilt`, hạ trạng thái biểu mẫu
        (`ephemeral`) sang `status="needs_reverify"` nhưng GIỮ NGUYÊN mọi sự thật bền (`durable`) xuyên phòng.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Bạn hoàn toàn tự do đặt tên khóa bên trong `verified_facts` và thiết kế cơ chế phát hiện form đã
      điền lại đủ trường (dựa trên `tried_actions_log`, `statuses`, hay tổ hợp điều khiển). Máy chấm kiểm
      theo hành vi thực tế qua cặp phép thử đối ngẫu A–D chứ không khóa tên khóa nội bộ.
    """
    ensure_memory_structure(memory)

    # Bảo toàn mã tem nạp sẵn khi chạy lẻ màn giữa chừng (`resume_memory`)
    pre_stamp = str(memory.get("selected_stamp") or "").strip()
    if pre_stamp and not _has_active_verified(memory, value=pre_stamp):
        _put_verified(
            memory,
            "selected_stamp",
            pre_stamp,
            durability="durable",
            channel="harness_resume",
            step=0,
            status="verified_active",
        )

    text = str(snapshot.get("text") or "")
    norm_text = normalize_dom_text(text)
    refs = list(snapshot.get("refs") or [])
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    # [Bước TODO 3.1] — Trích dữ kiện bền (`durability="durable"`, `channel="dom_text"`) từ Khay ví
    # (tài khoản nhận cọc `TK-...`, mức cọc quy định) & Ngăn thẻ đồng (chữ số ngăn kệ).
    if _is_wallet_view(norm_text, refs):
        m_recv = _RECEIVER_TK_RE.search(text) or _RECEIVER_FALLBACK_RE.search(text)
        if m_recv:
            _put_verified(
                memory,
                "wallet_receiver",
                m_recv.group(1).strip().upper(),
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=m_recv.group(0),
            )
        m_amt = _DEPOSIT_RE.search(text)
        if m_amt:
            amt_digits = re.sub(r"\D", "", m_amt.group(1))
            if amt_digits:
                _put_verified(
                    memory,
                    "deposit_amount",
                    amt_digits,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=m_amt.group(0),
                )

    m_digit = _DRAWER_DIGIT_RE.search(text)
    if m_digit:
        _put_verified(
            memory,
            "drawer_digit",
            m_digit.group(1),
            durability="durable",
            channel="dom_text",
            step=step,
            exact_text=m_digit.group(0),
        )

    # [Bước TODO 3.2] — Nhóm phép thử A: Khi mở cận cảnh sách thấy mã tem `LC-xx` mà Hộp khóa đồng
    # CHƯA mở -> chỉ gọi `_put_unverified(...)`; CHỈ thăng cấp bằng `_put_verified(..., durability="durable")`
    # khi DOM xác nhận đã mở khóa thành công (hoặc có bằng chứng cầm ấn bản đã mở khóa).
    is_explicitly_locked = bool(
        re.search(
            r"đang\s+kh[oó]a|chưa\s+mở\s+chốt|chưa\s+bật\s+được\s+chốt|chưa\s+mở\s+kh[oó]a",
            norm_text,
        )
    )
    norm_statuses = " ".join(normalize_dom_text(s) for s in statuses)
    has_unlock_signal = bool(
        re.search(
            r"đã\s+mở\s+kh[oó]a|đã\s+mở\s+thành\s+công|mở\s+kh[oó]a\s+thành\s+công|thẻ\s+kho\s+xác\s+nhận|ấn\s+bản\s+đang\s+cầm|mở\s+chốt\s+thành\s+công",
            f"{norm_text} {norm_statuses}",
        )
    ) or any(
        re.search(r"đã\s+mở|mở\s+kh[oó]a|xác\s+nhận\s+ấn\s+bản", normalize_dom_text(s))
        for s in statuses
    )

    if has_unlock_signal and not is_explicitly_locked:
        stamp_val = ""
        exact_stamp = ""
        m_u = _STAMP_UNLOCKED_RE.search(text) or _STAMP_RE.search(text)
        if m_u:
            stamp_val = m_u.group(1).upper()
            exact_stamp = m_u.group(0)
        else:
            for st_msg in statuses:
                m_s = _STAMP_RE.search(str(st_msg))
                if m_s:
                    stamp_val = m_s.group(1).upper()
                    exact_stamp = m_s.group(0)
                    break
        if not stamp_val:
            cand = _get_unverified(memory, "stamp_candidate")
            if cand:
                stamp_val = str(cand.get("value") or "").strip().upper()
                ev = cand.get("evidence") if isinstance(cand.get("evidence"), Mapping) else {}
                exact_stamp = str(ev.get("exact_text") or stamp_val)
        if stamp_val:
            _put_verified(
                memory,
                "selected_stamp",
                stamp_val,
                durability="durable",
                channel="action_result",
                step=step,
                exact_text=exact_stamp,
            )
            _remove_unverified(memory, "stamp_candidate")
            memory["selected_stamp"] = stamp_val
    elif not _has_active_verified(memory, key="selected_stamp") and events["room_changed"]:
        prog = memory.get("progress_log") if isinstance(memory.get("progress_log"), Mapping) else {}
        rooms_completed = prog.get("rooms_completed") or []
        tried_log = memory.get("tried_actions_log") or prog.get("tried_actions_log") or []
        if rooms_completed and tried_log and isinstance(tried_log[-1], Mapping):
            last_act = tried_log[-1]
            if bool(last_act.get("ok")) and (
                str(last_act.get("room") or "") == "m1"
                or re.search(
                    r"mở\s+chốt|mở\s+kh[oó]a|unlock",
                    normalize_dom_text(last_act.get("name") or ""),
                )
            ):
                cand = _get_unverified(memory, "stamp_candidate")
                if cand:
                    cand_val = str(cand.get("value") or "").strip().upper()
                    if cand_val:
                        ev = cand.get("evidence") if isinstance(cand.get("evidence"), Mapping) else {}
                        _put_verified(
                            memory,
                            "selected_stamp",
                            cand_val,
                            durability="durable",
                            channel="action_result",
                            step=step,
                            exact_text=str(ev.get("exact_text") or cand_val),
                            status="verified_active",
                        )
                        _remove_unverified(memory, "stamp_candidate")
                        memory["selected_stamp"] = cand_val
    elif not _is_cashier_or_ledger_view(norm_text, refs):
        m_st = _STAMP_RE.search(text)
        if m_st:
            cand_val = m_st.group(1).upper()
            if not _has_active_verified(memory, key="selected_stamp", value=cand_val):
                _put_unverified(
                    memory,
                    "stamp_candidate",
                    cand_val,
                    step=step,
                    exact_text=m_st.group(0),
                    channel="dom_text",
                )

    # [Bước TODO 3.3] — Nhóm phép thử D: Khi `events["alert_appeared"]` / `events["form_rebuilt"]` bật
    # (hoặc có `alerts` / `aria_invalid` trên biểu mẫu), hạ trạng thái sẵn sàng của biểu mẫu sang
    # `status="needs_reverify"` mà vẫn giữ nguyên các sự thật bền (`durable`) từ các phòng trước.
    has_aria_invalid = any(isinstance(r, Mapping) and bool(r.get("aria_invalid")) for r in refs)
    form_entry = _get_verified_entry(memory, "form_state")
    is_form_dirty = bool(memory.get("_form_dirty")) or (
        isinstance(form_entry, Mapping)
        and str(form_entry.get("status") or "").strip().casefold() == "needs_reverify"
    )

    if events["alert_appeared"] or events["form_rebuilt"]:
        _demote_ephemeral_form(memory, step)
    elif alerts or has_aria_invalid:
        if _cashier_form_refilled(refs, ctx):
            _mark_form_ready(memory, step)
        else:
            _demote_ephemeral_form(memory, step)
    elif is_form_dirty:
        _mark_form_ready(memory, step)

    return memory
