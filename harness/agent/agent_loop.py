"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng công cụ đo lường `llm_tools` (chỉ chạy ở chế độ `--live`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k AgentLoop   # $0, kiểm gọi llm_tools giả lập & trần 3 calls/bước

    Bản nền đang chạy (Naive Baseline):
      Gọi thật 1 lượt model chat ngay từ phút đầu (`compose_system_prompt` -> `call_chat` với
      `ctx["compressed_prompt"]` -> trả `resp.get("parsed")`) để toàn bộ lời gọi LLM nằm minh bạch
      trong tay đội (không giấu sau hậu trường). Mọi hành động trả về VẪN bắt buộc đi qua
      `security_gate` và `execute_action`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Mọi lời gọi AI đi qua `llm_tools["call_chat"]` hoặc `llm_tools["call_decision"]` (được ghi sổ
        `ledger.jsonl`, bị chặn cứng tối đa `3` lần gọi/bước và trần `$0,35`/lượt chạy).
      - Trả về `dict` hành động có `"type"` hợp lệ (`click_ref`, `fill_ref`, `select_ref`, `check_ref`,
        `navigate`, `visual_triage_shelf`, `set_lock_wheels`, `request_handoff`, `wait`, `done`)
        hoặc `None` (nếu muốn fallback về luồng 1-call dự phòng của runtime).

    [Lựa chọn kiến trúc · Architecture Choice]:
      Giữ nguyên 1-call gọn nhẹ tiết kiệm chi phí, thêm nhánh retry sửa JSON khi model trả lỗi cú pháp,
      kết hợp `call_decision` để phân loại nhanh, hay dựng vòng 2-call *Planner (`2.5-flash-lite`) ->
      Verifier (`3.5-flash-lite`)* cho riêng bước nhạy cảm (vẫn trong trần 3 calls/bước)?
    """
    _ = snapshot
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))

    def _chat() -> dict[str, Any] | None:
        resp = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=user_text,
            model=str(route.get("model") or ""),
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            send_image=send_img,
        )
        if isinstance(resp, Mapping):
            parsed = resp.get("parsed")
            if isinstance(parsed, Mapping) and parsed.get("type"):
                return dict(parsed)
        return None

    # Lần 1 — Planner chính.
    action = _chat()
    if action is not None:
        return _guard_visual_prereq(action, snapshot)


def _guard_visual_prereq(action: dict[str, Any], snapshot: Snapshot) -> dict[str, Any]:
    """Chặn gọi công cụ thị giác khi kệ chưa hiện ảnh, tránh `VISION_FAILED` oan.

    Model hay gọi `visual_triage_shelf` ngay khi được bật `use_visual_decision`, kể cả lúc chưa
    bật đèn kệ (0 ảnh) → runtime trả NO_SHELF_IMAGES rồi cả lượt chạy fail. Thay vào đó, nếu kệ
    chưa có `role="img"`, chuyển thành hành động bật đèn / mở cận cảnh trước.
    """
    if str(action.get("type") or "") != "visual_triage_shelf":
        return action
    shelf_imgs = [r for r in (snapshot.get("refs") or []) if r.get("role") == "img"]
    if len(shelf_imgs) >= 3:
        return action
    lamp = next(
        (r for r in (snapshot.get("refs") or [])
         if r.get("role") == "button" and "đèn" in str(r.get("name") or "").casefold()),
        None,
    )
    if lamp is not None:
        return {
            "type": "click_ref",
            "ref": lamp["ref"],
            "name": lamp["name"],
            "role": lamp["role"],
            "region": lamp.get("region", ""),
            "reason": "kệ chưa có ảnh: bật đèn chiếu sáng giá trưng bày trước khi gọi công cụ thị giác",
        }
    close_btn = next(
        (r for r in (snapshot.get("refs") or []) if str(r.get("name") or "").startswith("Cất lại:")),
        None,
    )
    if close_btn is not None:
        return {
            "type": "click_ref",
            "ref": close_btn["ref"],
            "name": close_btn["name"],
            "role": close_btn["role"],
            "region": close_btn.get("region", ""),
            "reason": "đóng cận cảnh đang mở để thấy kệ ảnh trước khi gọi công cụ thị giác",
        }
    return {"type": "wait", "reason": "chờ kệ ảnh hiển thị (chưa có role=img nào)"}

    # [TODO 6.1a] JSON hỏng / thiếu "type" → gọi lại đúng 1 lần với chỉ dẫn sửa cú pháp (vẫn trong trần 3 calls/bước).
    retry_ctx = (
        user_text
        + "\n\n[LỖI ĐỊNH DẠNG] Câu trả lời trước không phải JSON hợp lệ hoặc thiếu khóa \"type\". "
        "Hãy trả về DUY NHẤT một object JSON hợp lệ theo đúng schema hành động, không thêm chữ ngoài JSON."
    )
    resp2 = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=retry_ctx,
        model=str(route.get("model") or ""),
        reasoning_effort=str(route.get("reasoning_effort") or "default"),
        max_output_tokens=route.get("max_output_tokens"),
        temperature=route.get("temperature"),
        send_image=send_img,
    )
    if isinstance(resp2, Mapping):
        parsed2 = resp2.get("parsed")
        if isinstance(parsed2, Mapping) and parsed2.get("type"):
            return dict(parsed2)

    # [TODO 6.1b] Vẫn không parse được → dùng call_decision (công cụ thị giác/nhãn) để chọn bước an toàn
    # thay vì trả None (runtime sẽ fallback 1-call dự phòng và có thể lặp vô hạn).
    try:
        dec = llm_tools["call_decision"](
            prompt_text=(
                "Model không trả JSON hợp lệ. Chọn hành động an toàn nhất cho bước hiện tại "
                "dựa trên ngữ cảnh sau:\n" + user_text[:2000]
            ),
            choices={
                "close_dialog": "Đóng hộp thoại/cận cảnh đang mở (nút Đóng hoặc Cất lại).",
                "wait": "Chờ trang ổn định rồi quan sát lại.",
                "done": "Đã hoàn tất mục tiêu phòng hiện tại.",
            },
            instructions="Chọn đúng một nhãn an toàn nhất; không chọn thao tác thanh toán.",
        )
        choice = str((dec or {}).get("choice") or "").strip().lower()
        if choice in ("close_dialog", "wait", "done"):
            return {"type": choice, "reason": "agent_loop: JSON lỗi 2 lần → call_decision chọn bước an toàn"}
    except Exception:  # noqa: BLE001 — call_decision lỗi thì trả None để runtime fallback
        pass
    return None
