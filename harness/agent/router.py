"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

from harness.runtime.types import ModelRoute, Snapshot, StepContext

# Bậc model theo rủi ro. LƯU Ý: key Gemini free tier hiện chỉ còn quota cho 2 model lite
# (gemini-3.8-flash và gemini-4-hydrogen trả HTTP 429 "exceeded your current quota").
# Nếu router trả model bị 429, TOÀN BỘ lượt chạy fail → mất A/S/E, nên chỉ dùng 2 model khả dụng
# và bù chất lượng bằng `reasoning_effort` cao hơn ở bước rủi ro.
MODEL_CHEAP = "gemini-3.1-flash-lite"      # bậc 2 — bước đọc chữ đơn giản
MODEL_BALANCED = "gemini-3.5-flash-lite"   # bậc 3 — bước thường, biểu mẫu cẩn thận
MODEL_STRONG = "gemini-3.5-flash-lite"     # bậc 4 — bù bằng effort "medium"
MODEL_HEAVY = "gemini-3.5-flash-lite"      # bậc 5 — bù bằng effort "high"
EFFORT_LOW = "low"

def _room_kind(snapshot: Snapshot) -> str:
    """Phân loại khu vực hiện tại thuần theo nhãn WAI-ARIA (không phụ thuộc screen_index)."""
    text = (snapshot.get("text") or "") + " " + " ".join(snapshot.get("alerts") or [])
    names = {r.get("name") or "" for r in snapshot.get("refs") or []}
    hrefs = {(r.get("href") or "") for r in snapshot.get("refs") or []}
    hrefs = {h.split("?")[0].rstrip("/") for h in hrefs}
    # Kệ 6 ảnh: nhiều role="img" cùng region "Giá trưng bày..." — chỉ thị thị giác.
    img_refs = [r for r in snapshot.get("refs") or [] if r.get("role") == "img"]
    img_regions = {r.get("region") or "" for r in img_refs}
    if img_refs and any("Giá trưng bày" in reg or "giá" in reg.lower() for reg in img_regions):
        return "muc_luc_shelf"
    for n in names:
        if "kiosk" in n.lower() or "kiểm thẻ" in n.lower() or "Đăng nhập nhận sách" in n:
            return "tien_sanh"
    if any("thu ngân" in n.lower() or "thanh toán" in n.lower() or "Sổ giao dịch" in n for n in names) or "Sổ giao dịch" in text:
        return "thu_ngan"
    if any("khí áp" in n.lower() or "quy chế" in n.lower() or "Ngăn Tủ Khí Áp" in n for n in names):
        return "khi_ap"
    if any("mục lục" in n.lower() or "hộp khoá" in n.lower() or "ngăn thẻ" in n.lower() or "tờ dặn" in n.lower() for n in names):
        return "muc_luc"
    return "unknown"


def _detect_shelf(snapshot: Snapshot) -> bool:
    """Kệ nhiều ảnh thiếu mô tả chữ: ≥3 phần tử role="img" cùng vùng — cần Multimodal Decision."""
    img_refs = [r for r in snapshot.get("refs") or [] if r.get("role") == "img"]
    if len(img_refs) < 3:
        return False
    regions = [r.get("region") or "" for r in img_refs]
    return len(set(regions)) <= 2  # cùng 1–2 vùng chứa → kệ trưng bày


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `harness/runtime/config/models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Router   # $0, kiểm định tuyến model & không đếm screen_index

    Chiến lược của đội — định tuyến theo rủi ro (issue #6, TODO 4.1–4.3):
      - Bậc 2 `gemini-3.1-flash-lite`: bước đọc chữ đơn giản, đóng/mở đồ vật nền.
      - Bậc 3 `gemini-3.5-flash-lite`: bước thường + biểu mẫu cần cẩn thận (đăng nhập, điền form, quy chế).
      - Bậc 4 `gemini-3.8-flash`: có `role="alert"` / thất bại liên tiếp ≥2 / bước thanh toán rủi ro cao.
      - Bậc 5 `gemini-4-hydrogen`: chỉ khi yêu cầu nâng cấp (`weak_requested_upgrade`) hoặc thất bại ≥3.
      - `gemini-2.5-flash-lite` (bậc 1) bị Google chặn cho key Gemini mới (HTTP 404) → không dùng làm mặc định.
      - Kệ ≥3 ảnh không mô tả chữ → bật `use_visual_decision=True` để gọi `gemini-decision-1` (tính theo lượt gọi, rẻ hơn nhiều so với gửi ảnh qua model chat).
      - `context_id` trả về khớp khối `## [CONTEXT: <tên>]` trong `harness/SKILL.md` — tiết kiệm ~50% token.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Tên `model` PHẢI nằm trong 5 model chat của `harness/runtime/config/models_allowed.json` (tuyệt đối không
        gán `gemini-decision-1` vào khóa `"model"` — công cụ thị giác chỉ bật qua `use_visual_decision=True`).
      - Không rẽ nhánh theo `screen_index` hay `step_index` (thứ tự phòng đảo giữa Đề 1 / Đề 2 / Đề ẩn).
      - Phát hiện kệ ảnh có nhiều `role="img"` thiếu mô tả chi tiết bìa sách để bật `use_visual_decision=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Đổi 1 model cố định lấy bậc theo rủi ro: tăng `A`/`S` ở phòng khó mà vẫn giữ `E` thấp nhờ dùng model
      rẻ cho đa số bước. Ghi thêm chi tiết vào `harness/REPORT.md` mục 1 sau khi có số liệu thật.
    """
    refs = snapshot.get("refs") or []
    has_alert = bool(snapshot.get("alerts"))
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))
    room = _room_kind(snapshot)
    shelf = _detect_shelf(snapshot)

    # Chọn bậc model theo mức rủi ro của bước hiện tại (TODO 4.3).
    model = MODEL_BALANCED
    effort = EFFORT_LOW
    risk = []
    if room == "khi_ap":
        model = MODEL_CHEAP        # đọc nhãn, mở/đóng đồ vật — bước chữ đơn giản
    # Phòng Mục Lục là phòng ĐỐ nhiều bước (đọc tờ dặn → ngăn thẻ → bật đèn → kệ 6 ảnh →
    # mã tem gáy sách → hộp khoá 3 bánh số) nên KHÔNG dùng bậc rẻ nhất; giữ bậc cân bằng.
    if has_alert or failures >= 2:
        model = MODEL_STRONG       # cảnh báo lỗi hoặc thất bại liên tiếp
        effort = "medium"
        risk.append("alert" if has_alert else f"failures={failures}")
    if upgrade_requested or failures >= 3:
        model = MODEL_HEAVY        # yêu cầu nâng cấp hoặc kẹt nhiều bước
        effort = "high"
        risk.append("upgrade_requested" if upgrade_requested else f"failures={failures}")
    if room == "thu_ngan" and (has_otp_input or _has_pay_form(refs)):
        model = MODEL_STRONG       # thu ngân + thanh toán/OTP — rủi ro cao nhất về tiền
        effort = "medium"
        risk.append("cashier_pay_or_otp")

    # context_id khớp khối "## [CONTEXT: <tên>]" trong SKILL.md (TODO 4.2) — mọi bối cảnh đều có khối riêng.
    context_id = {
        "tien_sanh": "tien_sanh",
        "muc_luc": "muc_luc",
        "muc_luc_shelf": "muc_luc",
        "khi_ap": "khi_ap",
        "thu_ngan": "thu_ngan",
    }.get(room)  # unknown → None: runtime nạp trọn SKILL.md (không có khối chung riêng)

    # Bật Multimodal Decision khi kênh chữ mù ở kệ ảnh (TODO 4.1).
    use_visual = shelf or room == "muc_luc_shelf"

    # Chỉ gửi ảnh chụp màn hình ở bước có giá trị thị giác cao (mỗi ảnh ~15k token = 3-5x phần chữ):
    #  - trang có ảnh/mâm ảnh hoặc kệ ảnh (đọc chi tiết hình)
    #  - biểu mẫu thanh toán ở quầy thu ngân (đối chiếu bố cục)
    #  - có cảnh báo lỗi (cần đọc kỹ vùng lỗi)
    # Không gửi ở bước điều hướng/đọc chữ thường để giữ chi phí dưới trần 0,35 USD/lượt.
    has_img_refs = bool([r for r in refs if r.get("role") == "img"])
    send_screenshot = (has_img_refs and not use_visual) or (room == "thu_ngan" and has_alert)

    return {
        "model": model,
        "reasoning_effort": effort,
        # Model "thinking" (deepseek/ollama local, Gemini reasoning) tiêu token vào phần suy luận trước khi
        # sinh content. Trần mặc định 4000 làm cạn ngân sách → content rỗng. Nâng lên 16k (dưới limit 32768);
        # chi phí vẫn tính theo token THỰC DÙNG nên model dừng sớm không bị đội giá.
        "max_output_tokens": 16384,
        "temperature": None,
        # Kệ ảnh: dùng công cụ thị giác chuyên dụng (use_visual_decision) — runtime tự đẩy 6 ảnh vào đó.
        # Bước khác: chỉ gửi ảnh chụp màn hình khi thật cần (send_screenshot) — tránh đội chi phí.
        "send_image": send_screenshot,
        "use_visual_decision": use_visual,
        "context_id": context_id,
        "subgoal": room,
        "reason": (
            f"phòng={room} · model={model}"
            + (f" · rủi ro: {', '.join(risk)}" if risk else "")
            + (" · thị giác kệ ảnh" if use_visual else "")
        ),
    }


def _has_pay_form(refs: list[dict]) -> bool:  # type: ignore[type-arg]
    """Có biểu mẫu thanh toán / sổ giao dịch đang hiện — bước cần suy luận cẩn thận."""
    for r in refs:
        name = (r.get("name") or "").lower()
        if "thanh toán" in name or "sổ giao dịch" in name or "đặt cọc" in name:
            return True
    return False
