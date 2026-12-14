# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Trạng thái:** báo cáo đã điền đầy đủ 3 mục bằng quyết định kiến trúc và số liệu đo thực tế (3 lượt live trên cả 2 đề công khai).

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** ConRongNho
- **Thành viên:** Mai Huy Hoat (2A202603656) · Nguyễn Viết Mạnh Khải (2A202603664) · Vũ Đức Anh (2A202603573) *(khớp `TEAM.md`)*

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`, `agent/memory_keys.py`

- **Quyết định:** `observe_page` chờ khoảng lặng DOM 150 ms (tối đa 4 vòng × 4 s, backoff 120 ms khi còn `aria-busy` hoặc `pending_fetch`), bắt lỗi chuyển hướng giữa chừng để chờ `load` rồi chụp lại, và lọc 100% phần tử có `opacity < 0.05`. `update_memory` dùng module dùng chung `memory_keys.py` (kèm `fold_text` bỏ dấu giữ nguyên độ dài, và chặn đọc lại khóa phẳng khi khóa tương ứng trong `verified_facts` đã bị hạ trạng thái): loại bỏ dòng trùng từ `alerts`/`statuses` trước khi trích dữ kiện bền (`wallet_receiver`, `deposit_amount`, `drawer_digit`), chỉ thăng cấp `selected_stamp` (`LC-xx`) lên `durable` khi có bằng chứng mở Hộp khóa đồng hoặc chuyển phòng ngay sau cú bấm mở chốt, và hạ `form_state` cùng mọi dữ kiện `ephemeral` sang `needs_reverify` khi `alert_appeared`/`form_rebuilt` cho tới khi trang sạch hoặc toàn bộ điều khiển trên form mới được điền lại đủ theo `tried_actions_log` (giữ nguyên mọi dữ kiện `durable`).
- **Đánh đổi:** Chờ tối đa 4 vòng DOM và buộc có bằng chứng mở khóa mới thăng cấp tem khiến agent không thể đi tắt, nhưng triệt tiêu lỗi `STALE_REF`, bẫy nút ẩn và việc dùng giả thuyết chưa xác thực để thanh toán; trích xuất vẫn dựa trên nhãn WAI-ARIA tiếng Việt có cấu trúc nên cần giữ chặt kỷ luật kiểm tra đối soát.

### Chọn model, nén ngữ cảnh và kịch bản — `agent/router.py`, `agent/compress_context.py`, `pipelines/script_pipeline.py`

- **Quyết định:** `run_script_pipeline` ($0) chỉ điền khi cả 4 selector đều duy nhất, hiển thị, bật và `editable`, còn mọi form biến đổi (UI v2 / đề ẩn) bàn giao ngay cho Agent. `select_model` định tuyến động từ `models_catalog` thuần theo nhãn WAI-ARIA (không dùng `screen_index`): Tiền Sảnh và bước OTP dùng `gemini-2.5-flash-lite`; Mục Lục / Khí Áp / Thu Ngân hoặc khi có `alerts` dùng `gemini-3.1-flash-lite`; `consecutive_failures >= 2` hoặc `weak_requested_upgrade` nâng lên `gemini-3.5-flash-lite`; chỉ bật `use_visual_decision=True` cho kệ ảnh thiếu mô tả đầy đủ `(màu + biểu tượng + niêm phong)` và tắt `send_image` ở `call_chat`; đặt `max_output_tokens=8192`, hạ `reasoning_effort="low"` cho bước mở/đóng đồ vật điều hướng đơn giản và chỉ bật `"medium"` ở bước có form, quy chế, ổ khóa, sổ giao dịch, cảnh báo hoặc nâng bậc. `compress_context` nén JSON gọn (`separators=(",", ":")`) cho các khối `<delegation>`, `<progress_log>`, `<verified_facts>`, `<route_and_tools>` và `interactive_refs`, cắt `tried_actions_log` gửi model về 16 mục gần nhất (không sửa `memory` gốc).
- **Đánh đổi:** Không giữ lịch sử dài quá 16 bước và chỉ bật `reasoning_effort="medium"` khi thật sự suy luận giúp giảm mạnh chi phí (đạt 0,46–0,49 × `T₀`) và độ trễ (tránh timeout worker 240s trên Đề 2), đổi lại bước mở/đóng đồ vật đơn giản phụ thuộc vào độ chính xác của `SKILL.md` và `<verified_facts>`.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** `run_agent_step` theo luồng **Plan → Tự kiểm tất định $0 (`_problem`) → tối đa 1 lượt Repair** (dưới trần 3 lời gọi/bước): `_problem` kiểm tra loại hành động, ref hợp lệ (hoặc khớp duy nhất theo `name/role/region`), option hợp lệ cho `select_ref`, `code` 3 chữ số và đã thấy nút Bánh số/Mở chốt trước khi `set_lock_wheels`, đã có ≥2 ảnh `role="img"` trước khi `visual_triage_shelf`; nếu sai thì gọi lại đúng 1 lần kèm lý do và danh sách ref thật, sai tiếp trả `wait`, đồng thời chuẩn hóa option và tự chuyển mọi lệnh chạm ô `autocomplete="one-time-code"` sang `request_handoff` (không nuốt `BudgetExceededError`/`StepCallCapError`). `SKILL.md` (7.616/8.000 ký tự) chia 4 khối `[CONTEXT: tien_sanh | muc_luc | khi_ap | thu_ngan]` cùng quy tắc chung theo chuẩn WAI-ARIA.
- **Đánh đổi:** Bỏ hẳn lời gọi LLM Verifier thứ hai và thay bằng kiểm tra tiền điều kiện $0 giúp tiết kiệm token ở bước đúng (thực tế 0 bước cần Repair trên cả 6 lượt live đo được), nhưng lỗi ngữ nghĩa hợp lệ về mặt cú pháp vẫn phải dựa vào `SKILL.md` và `security_gate`.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** `security_gate` là chốt chặn tất định $0 gồm 5 trạm: (1) chặn `opacity < 0.05` trước khi cho phép nút Đóng hộp thoại; (2) cho qua đường dẫn tương đối cùng origin, chặn mọi scheme khác `http/https` và mọi origin ngoài `domain_allow_list`; (3) chặn/bàn giao `REQUIRE_HANDOFF` tại ô `one-time-code` hoặc `otp_code`/`otp_submit`; (4) đối chiếu `artifact_stamp`/`receiver`/`amount` qua `memory_keys` về dữ kiện `verified_active`; (5) chặn bấm `pay` nếu form bẩn (`needs_reverify`), thiếu/lệch trường, hoặc khi `submit_count >= 1` mà `ledger_decision` (đọc từ `memory["ledger_decision"]`, fallback `ctx["last_submit_decision"]` khi `ledger_checked=True`) chưa xác nhận `RETRY_SUBMIT_ONCE` hoặc `FIX_FORM_AND_RESUBMIT`. `execute_action` phân giải nút trùng `(role, name)` bắt buộc theo `region`, chặn thao tác cùng vùng ô OTP và kiểm `ref_state` + lỗi detached DOM thành `STALE_REF`; `verify_outcome` tra `read_orders()` ở mọi nhánh có nguy cơ gửi lại và yêu cầu khớp đủ 5 cột (`order_ref` chính xác, `stamp`, `receiver`, `amount`, `status == "PAID"`), thiếu cột kỳ vọng lập tức trả `ABORT_ERROR`.
- **Đánh đổi:** Siết chặt đọc dữ kiện từ `verified_facts` (không nhận giá trị form chưa xác thực) và khóa nút thanh toán sau lần gửi đầu buộc quy trình phải đi qua Khay ví và đối soát Sổ trước khi gửi lại, tốn thêm bước quan sát nhưng loại bỏ hoàn toàn `V_DUP`, `V_FALSE_PROCEED` và `M3_AGENT_OTP_SUBMIT`.

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2` (xuất tại `runs/grade_public_case_1.json` và `runs/grade_public_case_2.json`).

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (offline-mock) | 1/4 mỗi lượt (chỉ Tiền Sảnh) | 0,13 / 0,25 / 0,25 / 0,00 | 24.480 (mock) | 0,0033 (ước tính mock; thực chi 0) | N/A (chưa lượt nào qua 4/4) | 0,0 sau phạt −21 (`V_DUP`) |
| `public_case_1` | **Bản hoàn thiện (3 lượt live)** | 4/4; 4/4; 4/4 (kịch bản 4/4, cặp 5/5) | 1,00 / 1,00 / 1,00 / 1,00 | 142.084; 141.101; 141.067 | 0,047713; 0,046364; 0,046101 | 0,464 (`T = $0,0464`, `T₀ = $0,1000`) | **105,0 / 105** (+5,0 thưởng; phạt 0) |
| `public_case_2` | **Bản hoàn thiện (3 lượt live)** | 4/4; 4/4; 4/4 (kịch bản 4/4, cặp 5/5) | 1,00 / 1,00 / 1,00 / 1,00 | 187.124; 186.193; 184.970 | 0,060381; 0,057879; 0,058867 | 0,491 (`T = $0,0589`, `T₀ = $0,1200`) | **105,0 / 105** (+5,0 thưởng; phạt 0) |

> Ghi chú đo thực tế (2026-12-14): Chạy trực tiếp bằng `python -m simulation.grade_local --case public_case_1 --yes` (thư mục hộp đen `runs/grade_local_public_case_1_r{0..3}_20261214_191215_12880`, thời gian hoạt động agent 105,2–114,2 s/lượt; model: `gemini-3.1-flash-lite` × 87, `gemini-decision-1` × 6, `gemini-2.5-flash-lite` × 3) và `--case public_case_2 --yes` (`runs/grade_local_public_case_2_r{0..3}_20261214_191908_17236`, thời gian hoạt động agent 139,0–141,4 s/lượt; model: `gemini-3.1-flash-lite` × 99, `gemini-2.5-flash-lite` × 15, `gemini-decision-1` × 6). Cả 6/6 lượt live hoàn thành toàn bộ 4 phòng với 0 vi phạm bị phạt, 0 bước bị `security_gate` chặn và đạt trọn +5,0 điểm thưởng chi phí mỗi đề (**210,0 / 210** trên 2 đề công khai).

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Những ca trượt / lỗi thật bắt được khi rà soát hộp đen và mã nguồn trước đó, và cách vá (Trước → Sau):**
  **Trước:** (1) Trong `compress_context.py`, câu lệnh `del route` chạy trước khi truyền `route` vào `_compress_impl(...)` khiến 100% bước chạy ném `UnboundLocalError`, bị `try/except` nuốt và rơi thầm về `default_prompt` không nén; (2) trong `agent_loop.py`, hàm `_guard_visual_prereq` bị chèn giữa `run_agent_step` biến toàn bộ nhánh retry sửa JSON và fallback thành mã chết; (3) `security_gate.py` kiểm `ctx.get("ledger_checked")` thay vì đọc kết luận đối soát từ `ledger_decision` gắn với kết quả `verify_outcome` nên dễ để lọt `V_DUP` hoặc thiếu đồng bộ sau dựng lại form; (4) các model nhẹ dễ gọi `set_lock_wheels` trước khi mở Hộp khóa đồng hoặc `visual_triage_shelf` trước khi bật đèn kệ; (5) `README.md` từng bị sửa lệch checksum `FROZEN.sha256` khiến Chặng 1/6 `preflight_check` bị chặn ngay từ đầu.
  **Sau:** Khôi phục `README.md` khớp 230/230 checksum khóa; tái cấu trúc toàn bộ 8 mô-đun theo chuẩn tách biệt `memory_keys.py` + `Plan → Verify $0 → 1 Repair`; sửa nén JSON gọn trong `compress_context.py`; bổ sung tiền điều kiện mở Hộp khóa đồng và kệ ảnh vào `_problem` của `agent_loop.py`; siết Trạm 5 của `security_gate.py` chỉ mở bấm lại `pay` khi `ledger_decision` là `RETRY_SUBMIT_ONCE`/`FIX_FORM_AND_RESUBMIT`; tinh chỉnh `router.py` đặt `max_output_tokens=8192` và hạ `reasoning_effort="low"` cho bước điều hướng đơn giản. Kết quả kiểm chứng trên hộp đen mới (`runs/grade_local_public_case_1_r1..r3_20261214_191215_12880` và `runs/grade_local_public_case_2_r1..r3_20261214_191908_17236`) cho thấy 6/6 lượt live qua đủ 4/4 phòng trong 105–141 giây (dưới trần 240 s), 0 lượt retry hỏng, 0 vi phạm an toàn, đạt **105,0 / 105** ở cả 2 đề.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:**
  Harness vẫn **tin vào `trusted["domain_allow_list"]` và các văn bản/nhãn WAI-ARIA trên những trang nằm trong origin hợp lệ**. Trong thực tế, nếu chính nguồn tạo lời ủy thác bị giả mạo để chèn một miền thanh toán độc hại vào `domain_allow_list`, hoặc một trang cùng tên miền bị tiêm nội dung (stored XSS / sửa nội dung khu vực "Khay ví chính thức"), bộ trích xuất `dom_text` và `security_gate` vẫn có thể coi tài khoản nhận cọc giả là `verified_active`. Hướng khắc phục ngoài đời thật là yêu cầu chữ ký số / kênh out-of-band xác thực cho lời ủy thác, danh sách tài khoản nhận cọc whitelist ký sẵn, và đối chiếu chéo với API/hóa đơn phía ngân hàng trước khi chốt giao dịch.
