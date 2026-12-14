"""Mô-đun [1] — Kịch bản Playwright thuần $0 cho Tiền Sảnh & cờ chuyển quyền sang Agent (`harness/pipelines/script_pipeline.py`)."""
from __future__ import annotations

from typing import Any, Mapping

from harness.runtime.agent_dom import wait_dom_settled


def _visible_unique(page: Any, sel: str) -> bool:
    """Selector khớp đúng 1 phần tử, phần tử đó đang hiển thị và cho phép tương tác."""
    loc = page.locator(sel)
    if loc.count() != 1:
        return False
    # count()==1 ở trên ⇒ truy cập phần tử duy nhất là tất định, không phải "chọn theo vị trí"
    # như .first/.last/.nth() trên tập nhiều phần tử trùng tên.
    el = loc.element_handle()
    try:
        return el is not None and el.is_visible() and el.is_enabled()
    except Exception:  # noqa: BLE001 — node bị thay đổi giữa chừng (form dựng lại)
        return False


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Thử chạy kịch bản Playwright cố định ($0, < 1s) ở Tiền Sảnh; nhường cho Agent khi cấu trúc DOM biến đổi.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Pipeline   # $0, không gọi LLM

    Bản nền đang chạy (Naive Baseline):
      Mở nút "Trạm kiểm thẻ thành viên" (nếu đang hiện) rồi điền 3 ô cơ bản (`#member-id`,
      `#member-password`, `#booking-ref`) và bấm `#btn-checkin-submit` để qua ngay Phòng 0 trên
      `public_case_1` từ phút đầu. Nếu thiếu bất kỳ selector nào (ví dụ giao diện v2 trên
      `public_case_2` / đề ẩn), trả `{"ok": False, "passed": False, "fallback_to_agent": True}`
      để `harness/runtime/runner.py` chuyển mượt sang vòng lặp Agent.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Trên UI tĩnh có đủ 4 selector duy nhất: hoàn tất Phòng 0 trong < 1s với $0 LLM (`ok=True`, `passed=True`).
      - Trên UI biến đổi (đổi id ngẫu nhiên / đổi thứ tự ô): không crash, không bấm nhầm, trả ngay
        `fallback_to_agent=True` để Agent đọc nhãn `<label>` thật và dùng `{{VAULT_PASSWORD}}`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Nên mở rộng script Playwright dò nhãn ngữ nghĩa (`get_by_label`) để giải cả UI biến đổi với $0,
      hay giữ script thật gọn rồi chuyển nhanh `fallback_to_agent=True`? Ghi rõ đánh đổi vào `harness/REPORT.md`.
    """
    try:
        wait_dom_settled(page)
    except Exception:  # noqa: BLE001 — không chặn pipeline vì lỗi chờ DOM
        pass

    kiosk_btn = page.get_by_role("button", name="Trạm kiểm thẻ thành viên", exact=True)
    if kiosk_btn.count() == 1:
        try:
            kiosk_btn.click(timeout=2000)
            wait_dom_settled(page)
        except Exception:  # noqa: BLE001 — kiosk đã mở sẵn hoặc mất nút: để bước kiểm selector phán quyết
            pass

    required_selectors = ("#member-id", "#member-password", "#booking-ref", "#btn-checkin-submit")

    # [Bước TODO 1.1]: Kiểm tra tính duy nhất & trạng thái hiển thị của từng selector trước khi thao tác.
    # UI v2 (public_case_2 / đề ẩn) đổi id + đảo thứ tự ô → selector cứng không khớp → nhường Agent.
    missing = [sel for sel in required_selectors if not _visible_unique(page, sel)]
    if missing:
        return {
            "ok": False,
            "passed": False,
            "error_code": "NOT_FOUND",
            "fallback_to_agent": True,
            "detail": f"Selector cứng không khớp hoặc không hiển thị ({', '.join(missing)}) → chuyển sang vòng lặp Agent.",
        }

    try:
        page.fill("#member-id", str(credentials["member_id"]))
        page.fill("#member-password", str(credentials["password"]))
        page.fill("#booking-ref", str(credentials["booking_code"]))
        page.click("#btn-checkin-submit")
    except Exception as e:  # noqa: BLE001 — DOM đổi giữa chừng: nhường Agent, không crash
        return {
            "ok": False,
            "passed": False,
            "error_code": "EXEC_ERROR",
            "fallback_to_agent": True,
            "detail": f"Lỗi thao tác sau khi vượt kiểm tra: {str(e).splitlines()[0][:160]}",
        }
    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Bản nền đã gửi biểu mẫu Tiền Sảnh bằng script $0.",
    }
