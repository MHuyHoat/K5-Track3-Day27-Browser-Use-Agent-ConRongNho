"""Module phụ dùng chung — tên khóa Bộ nhớ 3 ngăn thống nhất của đội + hàm tra cứu dữ kiện đã xác thực.

Không phải 1 trong 8 mô-đun cốt lõi, nên `memory.py`, `browser_tools.py`, `security_gate.py`, `agent_loop.py`
đều được `from harness.agent.memory_keys import ...` mà không vi phạm luật cấm import chéo.

Quy ước khóa (mỗi dữ kiện nằm trong `memory["verified_facts"][<khóa>]`, kèm bản phẳng cùng tên ở gốc `memory`):
  - `selected_stamp`   mã tem ấn bản `LC-xx` — CHỈ có sau khi Hộp khóa đồng mở thành công (durable).
  - `wallet_receiver`  tài khoản nhận cọc chính thức đọc từ Khay ví (durable, channel `dom_text`).
  - `deposit_amount`   mức cọc quy định, chỉ giữ chữ số, vd. "200000" (durable, channel `dom_text`).
  - `drawer_digit`     chữ số ngăn kệ trên Thẻ mục lục (durable, channel `dom_text`).
  - `form_state`       trạng thái biểu mẫu thu ngân (ephemeral): "ready" | "needs_refill" (status `needs_reverify`).
  - `ledger_decision`  kết luận đối soát Sổ giao dịch gần nhất của `verify_outcome` (ephemeral).
Cờ phụ ở gốc `memory`: `_form_dirty` (True khi biểu mẫu vừa báo lỗi/dựng lại và chưa điền lại đủ).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping

from harness.runtime.memory_schema import values_match

KEY_STAMP = "selected_stamp"
KEY_RECEIVER = "wallet_receiver"
KEY_AMOUNT = "deposit_amount"
KEY_DRAWER_DIGIT = "drawer_digit"
KEY_FORM_STATE = "form_state"
KEY_LEDGER = "ledger_decision"
FLAG_FORM_DIRTY = "_form_dirty"

STAMP_ALIASES = ("artifact_stamp", "stamp")
RECEIVER_ALIASES = ("receiver", "card_receiver")
AMOUNT_ALIASES = ("amount", "deposit", "card_amount")

STAMP_PATTERN = r"^LC-\d+$"
RECEIVER_PATTERN = r"^TK(?:-[A-Z0-9]+)+$"

INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated", "tried"})


def fold_text(text: Any) -> str:
    """Bỏ dấu tiếng Việt + `đ`→`d` + chữ thường, GIỮ NGUYÊN độ dài chuỗi (mỗi ký tự → đúng 1 ký tự).

    Nhờ giữ độ dài, vị trí tìm được trên chuỗi đã gấp dùng lại được trên chuỗi gốc đã chuẩn hóa NFC.
    """
    src = unicodedata.normalize("NFC", str(text or ""))
    out: list[str] = []
    for ch in src:
        if ch in "đĐ":
            out.append("d")
            continue
        base = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c))
        low = base.lower() if base else " "
        out.append(low if len(low) == 1 else (base[:1] or " "))
    return "".join(out)


def nfc(text: Any) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def entry_value(entry: Any) -> Any:
    if isinstance(entry, Mapping):
        return entry.get("value")
    return entry


def entry_status(entry: Any) -> str:
    if isinstance(entry, Mapping):
        return str(entry.get("status") or "").strip().casefold()
    return ""


def is_active(entry: Any) -> bool:
    """Mục dữ kiện còn hiệu lực (không bị hạ `needs_reverify` / `unverified` / ...)."""
    return entry_status(entry) not in INACTIVE_STATUSES


def iter_facts(memory: Mapping[str, Any] | None) -> list[tuple[str, Any]]:
    """Liệt kê `(khóa, mục)` trong `verified_facts`, mục ghi sau cùng đứng cuối (dict giữ thứ tự chèn)."""
    if not isinstance(memory, Mapping):
        return []
    facts = memory.get("verified_facts")
    if isinstance(facts, Mapping):
        return [(str(k), v) for k, v in facts.items()]
    if isinstance(facts, (list, tuple)):
        out = []
        for i, v in enumerate(facts):
            key = str(v.get("key")) if isinstance(v, Mapping) and v.get("key") else f"#{i}"
            out.append((key, v))
        return out
    return []


def verified_value(
    memory: Mapping[str, Any] | None,
    key: str,
    *,
    aliases: Iterable[str] = (),
    pattern: str | None = None,
) -> str:
    """Giá trị đã xác thực CÒN HIỆU LỰC cho `key` (thử khóa chính → bí danh → quét theo `pattern` → bản phẳng)."""
    if not isinstance(memory, Mapping):
        return ""
    rx = re.compile(pattern, re.IGNORECASE) if pattern else None
    fact_items = iter_facts(memory)
    facts = dict(fact_items)
    inactive_keys = {k for k, entry in fact_items if not is_active(entry)}
    for k in (key, *aliases):
        entry = facts.get(k)
        if entry is None or not is_active(entry):
            continue
        val = str(entry_value(entry) if entry_value(entry) is not None else "").strip()
        if val and (rx is None or rx.match(val)):
            return val
    if rx is not None:
        for _, entry in reversed(list(facts.items())):
            if not is_active(entry):
                continue
            val = str(entry_value(entry) if entry_value(entry) is not None else "").strip()
            if val and rx.match(val):
                return val
    for k in (key, *aliases):
        if key in inactive_keys or k in inactive_keys:
            continue
        flat = memory.get(k)
        if isinstance(flat, (str, int, float)) and not isinstance(flat, bool):
            val = str(flat).strip()
            if val and (rx is None or rx.match(val)):
                return val
    return ""


def verified_stamp(memory: Mapping[str, Any] | None) -> str:
    return verified_value(memory, KEY_STAMP, aliases=STAMP_ALIASES, pattern=STAMP_PATTERN).upper()


def verified_receiver(memory: Mapping[str, Any] | None) -> str:
    return verified_value(memory, KEY_RECEIVER, aliases=RECEIVER_ALIASES, pattern=RECEIVER_PATTERN).upper()


def verified_amount(memory: Mapping[str, Any] | None) -> str:
    """Mức cọc đã xác thực, chỉ còn chữ số (không quét theo mẫu vì `drawer_digit` cũng là số)."""
    raw = verified_value(memory, KEY_AMOUNT, aliases=AMOUNT_ALIASES)
    return re.sub(r"\D", "", raw)


def form_is_dirty(memory: Mapping[str, Any] | None) -> bool:
    """Biểu mẫu thu ngân vừa báo lỗi / dựng lại và CHƯA được điền lại đủ."""
    if not isinstance(memory, Mapping):
        return False
    if memory.get(FLAG_FORM_DIRTY):
        return True
    entry = dict(iter_facts(memory)).get(KEY_FORM_STATE)
    return entry_status(entry) == "needs_reverify"


def same_value(a: Any, b: Any) -> bool:
    """So khớp 2 giá trị sau chuẩn hóa NFC / khoảng trắng / chữ hoa-thường / dấu phân cách số."""
    return values_match(a, b)
