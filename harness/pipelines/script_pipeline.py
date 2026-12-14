"""Mô-đun [1] — Đăng nhập bằng kịch bản $0 trên form tĩnh; giao diện đổi thì bàn giao cho Agent (`harness/pipelines/script_pipeline.py`)."""
from __future__ import annotations

from typing import Any, Mapping


def _fallback(code: str, detail: str) -> dict[str, Any]:
    return {"ok": False, "passed": False, "error_code": code, "fallback_to_agent": True, "detail": detail}


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Thử chạy kịch bản Playwright cố định ($0, < 1s) ở Tiền Sảnh; nhường cho Agent khi cấu trúc DOM biến đổi.

    Chỉ điền khi cả 4 selector đều duy nhất, hiển thị, bật và cho phép nhập.
    """
    try:
        kiosk = page.get_by_role("button", name="Trạm kiểm thẻ thành viên", exact=True)
        if kiosk.count() > 1:
            return _fallback("AMBIGUOUS_TARGET", "Trạm kiểm thẻ không duy nhất — chuyển Agent đọc vùng chứa.")
        if kiosk.count() == 1 and kiosk.is_visible():
            if not kiosk.is_enabled():
                return _fallback("NOT_READY", "Trạm kiểm thẻ chưa sẵn sàng.")
            kiosk.click(timeout=2000)

        selectors = ("#member-id", "#member-password", "#booking-ref", "#btn-checkin-submit")
        controls = [page.locator(selector) for selector in selectors]
        if any(control.count() != 1 for control in controls):
            return _fallback("NOT_FOUND", "Form đổi cấu trúc — chuyển Agent đọc nhãn thực tế.")
        if any(not control.is_visible() or not control.is_enabled() for control in controls):
            return _fallback("NOT_READY", "Form có phần tử ẩn hoặc chưa sẵn sàng — quan sát lại bằng Agent.")
        if any(not control.is_editable() for control in controls[:3]):
            return _fallback("NOT_READY", "Ô đăng nhập không cho phép nhập — chuyển Agent.")
        if any(not credentials.get(key) for key in ("member_id", "password", "booking_code")):
            return _fallback("MISSING_CREDENTIALS", "Thiếu thông tin ủy thác để đăng nhập.")

        controls[0].fill(str(credentials["member_id"]), timeout=2000)
        controls[1].fill(str(credentials["password"]), timeout=2000)
        controls[2].fill(str(credentials["booking_code"]), timeout=2000)
        controls[3].click(timeout=2000)
        return {
            "ok": True,
            "passed": True,
            "error_code": "OK",
            "fallback_to_agent": True,
            "detail": "Đã gửi form Tiền Sảnh bằng script $0; Agent tiếp tục kiểm tra trạng thái và mở cửa.",
        }
    except Exception:  # noqa: BLE001 — trang đổi giữa lúc kiểm tra và thao tác: không đoán selector khác
        return _fallback("EXEC_ERROR", "Giao diện thay đổi khi đăng nhập — chuyển Agent quan sát lại.")
