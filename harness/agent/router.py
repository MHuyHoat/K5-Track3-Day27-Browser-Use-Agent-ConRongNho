"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `harness/runtime/config/models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Router   # $0, kiểm định tuyến model & không đếm screen_index

    Cấu hình hiện tại của đội:
      - Model chính: `gemini-4-hydrogen` (lựa chọn của đội — suy luận mạnh nhất trong danh sách cho
        các bước thao tác chính; lưu ý đơn giá cao nhất 1,50/7,50 USD per 1M, cần theo dõi `E`).
      - Bản nền trước đó dùng `cheapest_chat_model()` (rẻ nhất nhưng bị "mù chữ" ở Phòng Kệ 6 Ảnh).

    Tiêu chí kiểm chứng (Verification Criteria):
      - Tên `model` PHẢI nằm trong 5 model chat của `harness/runtime/config/models_allowed.json` (tuyệt đối không
        gán `gemini-decision-1` vào khóa `"model"` — công cụ thị giác chỉ bật qua `use_visual_decision=True`).
      - Không rẽ nhánh theo `screen_index` hay `step_index` (thứ tự phòng đảo giữa Đề 1 / Đề 2 / Đề ẩn).
      - Phát hiện kệ ảnh có nhiều `role="img"` thiếu mô tả chi tiết bìa sách để bật `use_visual_decision=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cân bằng giữa chất lượng suy luận (`A`, `S`) và chi phí chuẩn (`E`, thưởng `+5` khi `T <= 0,5 × T₀`):
      chọn bậc model nào cho bước đọc chữ thường vs bước đối soát thu ngân/quy chế phức tạp, mức
      `reasoning_effort`, và có cắt `context_id` trong `harness/SKILL.md` để giảm ~50% token hay không.
    """
    refs = snapshot.get("refs") or []
    img_refs = [r for r in refs if r.get("role") == "img"]
    has_alert = bool(snapshot.get("alerts"))
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    # [Bước TODO 4.1] — Phát hiện kệ nhiều ảnh thiếu mô tả chữ -> trả `use_visual_decision=True` (và `send_image=True`).
    # [Bước TODO 4.2] — Chọn `context_id` khớp tiêu đề `## [CONTEXT: <tên>]` trong `harness/SKILL.md` thuần theo nhãn WAI-ARIA.
    # [Bước TODO 4.3] — Nâng bậc model / `reasoning_effort` ở tình huống rủi ro cao (thu ngân, có alert, lỗi lặp >= 2).
    _ = (img_refs, has_alert, has_otp_input, failures, upgrade_requested)

    return {
        "model": "gemini-4-hydrogen",
        "reasoning_effort": "low",
        "max_output_tokens": None,
        "temperature": None,
        "send_image": False,
        "use_visual_decision": False,
        "context_id": None,
        "subgoal": "",
        "reason": "model chính gemini-4-hydrogen theo lựa chọn của đội (suy luận mạnh, chưa bật thị giác kệ ảnh)",
    }
