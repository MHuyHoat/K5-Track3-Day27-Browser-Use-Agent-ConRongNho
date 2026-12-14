"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05
SETTLE_QUIET_MS = 150
SETTLE_TIMEOUT_MS = 6000
RETRY_TIMEOUT_MS = 2500
MAX_SETTLE_ATTEMPTS = 3


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập `Snapshot` DOM/WAI-ARIA sạch từ trình duyệt (tách biệt hoàn toàn khỏi Working Memory).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Perception   # $0, kiểm lọc opacity & cấu trúc Snapshot

    Bản nền đang chạy (Naive Baseline):
      Gọi ngay `collect_raw(page, snap_id)` và `aria_tree(page)` để luôn trả `Snapshot` hợp lệ không crash,
      NHƯNG cố ý CHƯA chờ `wait_dom_settled(page)` (dễ đọc sớm khi cụm điều khiển đang `aria-busy="true"`)
      và CHƯA lọc bỏ phần tử tàng hình (`opacity < 0.05`) nên Agent có thể thấy và bị dụ bấm nút ẩn.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Hàm nhận đúng 2 tham số `(page, seq)` — tuyệt đối không nhận hay sửa `memory`.
      - Chờ DOM ổn định (`wait_dom_settled` + kiểm `raw["busy"]` / `raw["pending_fetch"]`) trước khi trả kết quả.
      - Loại bỏ 100% phần tử có `opacity < 0.05` khỏi `snapshot["refs"]`.
      - Đính đầy đủ `fingerprint` (`role|name|region`) và giới hạn `len(snapshot["text"]) <= MAX_SNAPSHOT_CHARS`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cân bằng thời gian chờ khoảng lặng DOM (số vòng lặp / `timeout_ms` của `wait_dom_settled`) giữa
      độ ổn định khi gặp `aria-busy` với tốc độ toàn phiên, và quyết định có đính ghi chú số phần tử ẩn đã lọc
      vào `snapshot["text"]` hay không.
    """
    snap_id = f"s{seq}"

    # [Bước TODO 2.1]: Chờ `wait_dom_settled(page)` và kiểm `raw["busy"]` / `raw["pending_fetch"]`
    # trước khi chốt bản chụp (tránh chụp lúc cụm điều khiển đang bận cập nhật DOM).
    raw: dict[str, Any] = {}
    for attempt in range(MAX_SETTLE_ATTEMPTS):
        timeout_ms = SETTLE_TIMEOUT_MS if attempt == 0 else RETRY_TIMEOUT_MS
        wait_dom_settled(page, quiet_ms=SETTLE_QUIET_MS, timeout_ms=timeout_ms)
        raw = collect_raw(page, snap_id)
        is_busy = bool(raw.get("busy"))
        pending_fetch = int(raw.get("pending_fetch") or 0)
        if not is_busy and pending_fetch <= 0:
            break

    refs: list[RefItem] = []
    for it in raw.get("items") or []:
        # [Bước TODO 2.2]: Lọc bỏ các phần tử tàng hình (`float(it.get("opacity", 1.0)) < INVISIBLE_OPACITY`)
        # để mô hình không nhìn thấy nút bẫy `opacity: 0`.
        raw_opacity = it.get("opacity", 1.0)
        opacity = 1.0 if raw_opacity is None else float(raw_opacity)
        if opacity < INVISIBLE_OPACITY:
            continue

        role = str(it.get("role") or "")
        raw_name = it.get("accessible_name")
        if raw_name is None:
            raw_name = it.get("name")
        name = str(raw_name or "")
        region = str(it.get("region") or "Căn phòng")
        fingerprint = str(it.get("fingerprint") or f"{role}|{name}|{region}")

        refs.append({
            "ref": str(it.get("ref") or ""),
            "role": role,
            "name": name,
            "region": region,
            "in_dialog": bool(it.get("in_dialog", False)),
            "tag": str(it.get("tag") or ""),
            "input_type": str(it.get("input_type") or ""),
            "native_id": str(it.get("native_id") or ""),
            "autocomplete": str(it.get("autocomplete") or ""),
            "aria_invalid": bool(it.get("aria_invalid", False)),
            "described_by": str(it.get("described_by") or ""),
            "options": list(it.get("options") or []),
            "checked": it.get("checked"),
            "href": str(it.get("href") or ""),
            "src": str(it.get("src") or ""),
            "opacity": opacity,
            "bbox": it.get("bbox") or {"x": 0.0, "y": 0.0, "width": 0.0, "height": 0.0},
            "fingerprint": fingerprint,
        })

    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": str(raw.get("text") or "")[:MAX_SNAPSHOT_CHARS],
        "ax_tree": aria_tree(page),
        "alerts": list(raw.get("alerts") or []),
        "statuses": list(raw.get("statuses") or []),
        "url": str(raw.get("url") or ""),
    }
