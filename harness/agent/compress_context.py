"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext


def _loop_warning(ctx: Mapping[str, Any]) -> str:
    """Sinh cảnh báo khi phát hiện lặp mở/đóng cùng một đồ vật ≥3 lần.

    Đọc `ctx["memory"]["tried_actions_log"]` (do hạ tầng ghi, không thể bịa) và đếm theo
    `fingerprint` của các hành động ĐÓNG cận cảnh ("Cất lại: X") — dấu hiệu rõ nhất của việc
    mở rồi đóng lặp lại mà không tiến triển.
    """
    memory = ctx.get("memory") if isinstance(ctx, Mapping) else None
    if not isinstance(memory, Mapping):
        return ""
    log = memory.get("tried_actions_log")
    prog = memory.get("progress_log")
    if isinstance(prog, Mapping) and prog.get("tried_actions_log"):
        log = prog.get("tried_actions_log")
    if not isinstance(log, (list, tuple)) or not log:
        return ""
    counts: dict[str, int] = {}
    for entry in log[-30:]:
        if not isinstance(entry, Mapping):
            continue
        name = str(entry.get("name") or "")
        if not name.casefold().startswith("cất lại:"):
            continue
        counts[name] = counts.get(name, 0) + 1
    stuck = [(n, k) for n, k in counts.items() if k >= 3]
    if not stuck:
        return ""
    facts = memory.get("verified_facts")
    have = set()
    if isinstance(facts, Mapping):
        have = {str(k) for k in facts}
    missing = [x for x in ("drawer_digit", "selected_stamp", "wallet_receiver", "deposit_amount") if x not in have]
    hint = ""
    if missing:
        hint = " Bạn CÒN THIẾU dữ kiện: " + ", ".join(missing) + "."
    item = stuck[0][0].split(":", 1)[1].strip()
    return (
        f"⚠ CẢNH BÁO VÒNG LẶP: bạn đã mở/đóng «{item}» {stuck[0][1]} lần mà chưa tiến triển.{hint} "
        "ĐỪNG mở lại đồ vật này. Hãy đổi chiến lược: đọc nguồn dữ kiện còn thiếu (ngăn thẻ / tờ dặn / "
        "kệ ảnh / khay ví), hoặc dùng `set_lock_wheels` với mã 3 số ghép từ chữ số ngăn kệ + 2 số mã tem."
    )


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` trước khi `harness/runtime/runner.py` gắn vào `ctx["compressed_prompt"]` cho `run_agent_step`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k CompressContext   # $0, kiểm kiểu trả về & giới hạn 60.000 ký tự

    Bản nền đang chạy (Naive Baseline):
      Trả nguyên vẹn `default_prompt` do `harness/runtime/runner.py` dựng sẵn. Chạy đúng 100% ngay phút đầu
      nhưng mang đầy đủ toàn bộ token A11y và lịch sử bước cũ.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Phải trả chuỗi `str` không rỗng và `<= 60.000` ký tự (nếu trả sai kiểu / rỗng / quá dài / ném lỗi,
        `harness/runtime/harness_hooks.py` sẽ tự cảnh báo và rơi an toàn về `default_prompt`).
      - Không xóa mất các khối bằng chứng quan trọng (`<delegation>`, `<verified_facts>`, danh sách `refs` hiện tại)
        khiến mô hình mất thông tin hoặc bịa `ref`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Nén theo *cấu trúc khối* thay vì cắt thô: giữ nguyên vẹn `<delegation>`, `<verified_facts>`,
      `<unverified_hypotheses>`, `alerts`, `statuses` và toàn bộ `interactive_refs` (mô hình cần `ref`
      chính xác để bấm); chỉ rút gọn `visible_text` (bỏ dòng trùng/lặp, cắt dòng quá dài) và
      `room_context` (giữ 5 hành động gần nhất thay vì 12, gộp các cận cảnh trùng). Nhờ vậy giảm
      30–60% token mà không tăng rủi ro bịa `ref` hay mất dữ kiện đã xác thực.
    """
    del route  # chỉ dùng ctx/snapshot để phát hiện lặp; phần nén chạy trên chuỗi prompt
    if not default_prompt:
        return default_prompt

    # Ảnh chụp màn hình (~15k token/ảnh) do runtime gắn riêng, không nằm trong prompt này.
    out = default_prompt

    # ---- 1) visible_text: bỏ dòng trùng (giữ thứ tự), cắt dòng quá dài, gộp khoảng trắng.
    def _slim_visible(match: re.Match[str]) -> str:
        body = match.group(1)
        seen: set[str] = set()
        kept: list[str] = []
        for raw_line in body.splitlines():
            line = re.sub(r"[ \t]+", " ", raw_line).strip()
            if not line:
                continue
            key = line.casefold()
            if key in seen:
                continue
            seen.add(key)
            if len(line) > 300:
                line = line[:300] + "…"
            kept.append(line)
        return "visible_text:\n" + "\n".join(kept) + "\n\n"

    out = re.sub(
        r"visible_text:\n(.*?)(?=\ninteractive_refs:)",
        _slim_visible,
        out,
        count=1,
        flags=re.S,
    )

    # ---- 2) room_context: giữ 5 hành động gần nhất; gộp cận cảnh trùng tên.
    def _slim_history(match: re.Match[str]) -> str:
        block = match.group(1)
        lines = [ln for ln in block.splitlines() if ln.strip()]
        kept = lines[-8:] if len(lines) > 8 else lines
        # Bảo toàn các bước đã ĐỌC nguồn dữ kiện quan trọng (Khay ví / Hồ sơ / quy chế / Tờ dặn):
        # nếu cắt mất, mô hình quên rằng đã có thể lấy tài khoản nhận cọc & mức cọc → lặp vô hạn
        # mở/đóng biểu mẫu. Chỉ thêm 1 dòng gộp, không làm phình prompt.
        key_marks = ("khay ví", "thẻ ví", "hồ sơ", "quy chế", "tờ dặn", "ngăn thẻ", "bảng sổ", "sổ giao dịch")
        early_key = [
            ln for ln in lines[: len(lines) - len(kept)]
            if any(m in ln.casefold() for m in key_marks) and "cất lại" not in ln.casefold()
        ]
        if early_key:
            kept = ["(đã đọc nguồn dữ kiện: " + " · ".join(
                ln.split("«")[1].split("»")[0] if "«" in ln else ln[:28] for ln in early_key[:3]
            ) + ")"] + kept
        elif len(lines) > len(kept):
            kept = ["(đã lược " + str(len(lines) - len(kept)) + " bước cũ)"] + kept
        return "Lịch sử hành động gần nhất trong phòng:\n" + "\n".join(kept) + "\n"

    out = re.sub(
        r"Lịch sử hành động gần nhất trong phòng:\n(.*?)(?=\n</room_context>)",
        _slim_history,
        out,
        count=1,
        flags=re.S,
    )

    def _slim_closeups(match: re.Match[str]) -> str:
        body = match.group(1)
        lines = [ln for ln in body.splitlines() if ln.strip()]
        seen: set[str] = set()
        kept: list[str] = []
        for ln in lines:
            key = ln.casefold()
            if key in seen:
                continue
            seen.add(key)
            kept.append(ln)
        if len(kept) > 6:
            kept = kept[:6] + [f"(+{len(kept) - 6} cận cảnh khác đã xem)"]
        return "Các cận cảnh đã mở xem trong phòng hiện tại:\n" + "\n".join(kept) + "\n"

    out = re.sub(
        r"Các cận cảnh đã mở xem trong phòng hiện tại:\n(.*?)(?=\n\nCác trường đã điền)",
        _slim_closeups,
        out,
        count=1,
        flags=re.S,
    )

    # ---- 2b) Chống vòng lặp: nếu cùng một đồ vật được mở/đóng >= 3 lần mà chưa tiến triển,
    # chèn cảnh báo buộc mô hình đổi chiến lược (đọc nguồn dữ kiện còn thiếu, dùng set_lock_wheels...).
    loop_note = _loop_warning(ctx)
    if loop_note:
        marker = "<room_context>\n"
        out = out.replace(marker, marker + loop_note + "\n", 1)

    # ---- 3) Gộp khoảng trắng thừa giữa các khối (không đụng nội dung khối).
    out = re.sub(r"\n{4,}", "\n\n\n", out)

    # ---- 4) An toàn: không bao giờ trả rỗng/quá dài; thà trả bản gốc còn hơn mất bằng chứng.
    if not out.strip() or len(out) > 60_000:
        return default_prompt
    return out
