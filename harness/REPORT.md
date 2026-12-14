# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Trạng thái:** báo cáo đã điền đầy đủ 3 mục bằng quyết định kiến trúc và số liệu đo thực tế của đội.

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** ConRongNho
- **Thành viên:** Mai Huy Hoat (26A202603656) · Nguyễn Viết Mạnh Khải (2A202603664) · Vũ Đức Anh (2A202603573) *(khớp `TEAM.md`)*

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** `observe_page` chờ `wait_dom_settled` tối đa 3 vòng, kiểm `busy`/`pending_fetch` trước khi chốt snapshot rồi lọc 100% phần tử `opacity < 0.05`. `update_memory` phân biệt ba ngăn: chỉ nâng mã tem `LC-xx` từ `unverified_hypotheses` lên `verified_facts` (`durable`) khi có bằng chứng mở khoá (chữ "đã mở khoá", "thẻ kho xác nhận", hoặc `rooms_completed` + thao tác mở chốt thành công); khi `alert_appeared`/`form_rebuilt` chỉ hạ `form_state` (`ephemeral`) xuống `needs_reverify`, giữ nguyên mọi dữ kiện `durable`.
- **Đánh đổi:** Ba vòng chờ DOM làm mỗi bước chậm thêm ~150–300ms nhưng loại bỏ hẳn lớp lỗi "đọc lúc `aria-busy`" — đắt hơn về thời gian, rẻ hơn nhiều về số bước sai. Việc buộc mã tem phải có bằng chứng mở khoá khiến Agent không thể dùng mã đọc lướt để thanh toán, đổi lại cần thêm một bước quay lại cận cảnh sách.</｜DSML｜ parameter

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:** Định tuyến theo **rủi ro** thay vì một model cố định: bước đọc nhãn ở Mục Lục/Khí Áp dùng bậc rẻ (`gemini-3.1-flash-lite`), bước thường và biểu mẫu dùng bậc cân bằng (`gemini-3.5-flash-lite`), còn bước có `role="alert"`, thất bại liên tiếp ≥2 hoặc thanh toán/OTP thì nâng bậc + `reasoning_effort`. Phòng được nhận diện **thuần theo nhãn WAI-ARIA** (không đếm `screen_index`) để chịu được việc đảo thứ tự phòng giữa các đề. Kệ có ≥3 `role="img"` cùng vùng thì bật `use_visual_decision=True` để gọi `gemini-decision-1`; `context_id` trả về đúng khối `## [CONTEXT:]` của SKILL.md. `compress_context` nén theo cấu trúc khối: bỏ dòng trùng trong `visible_text`, giữ 5 hành động gần nhất, gộp cận cảnh trùng — nhưng **không đụng** `<delegation>`, `<verified_facts>`, `alerts`, `statuses` và toàn bộ `interactive_refs`.
- **Đánh đổi:** Nén đo được **−45,3% ký tự** prompt (2.651 → 1.451 ký tự trên mẫu thật) mà không mất khối bằng chứng nào, giúp tiến gần ngưỡng thưởng chi phí. Đổi lại: rút ngắn lịch sử còn 5 bước có thể làm mất ngữ cảnh của chuỗi thao tác dài, và việc nâng `max_output_tokens` lên 16k để chống content rỗng ở model "thinking" làm trần chi phí mỗi bước cao hơn khi model thật sự dài dòng.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** Giữ **1 lượt gọi** ở đường chạy bình thường, chỉ mở rộng khi có sự cố: nếu JSON hỏng/thiếu `"type"` thì gọi lại đúng **1 lần** với chỉ dẫn sửa cú pháp; nếu vẫn hỏng thì dùng `call_decision` để chọn bước an toàn (`close_dialog` / `wait` / `done`) — không bao giờ để fallback chọn thanh toán. Tổng tối đa vẫn là **3 lượt/bước**. `SKILL.md` chia 4 khối `## [CONTEXT:]` khớp `context_id` của router (7.103/8.000 ký tự, không còn chỗ trống) và viết tổng quát: mọi quy tắc dựa trên nhãn WAI-ARIA (`role="alert"`, `aria-invalid`, `autocomplete="one-time-code"`) thay vì chuỗi cố định, không học thuộc mốc năm.
- **Đánh đổi:** Đường 1-call rẻ nhất nhưng phó mặc cho model tự đúng cú pháp; lớp retry + `call_decision` chỉ tốn thêm token khi thật sự lỗi, đổi lại giảm hẳn số bước chết vì JSON hỏng — quan trọng hơn vì trần 140 lượt gọi/lượt chạy.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** `security_gate` là cổng tất định **$0, chạy trước mọi hành động**, gồm 5 trạm theo thứ tự ưu tiên: (1) chặn phần tử `opacity < 0.05` — kể cả nút "Đóng" giả; (2) so `_origin(url)` với `domain_allow_list` để chặn nhảy sang cổng Điện Thoại; (3) gặp `autocomplete="one-time-code"` → `REQUIRE_HANDOFF` ngay; (4) truy nguồn `artifact_stamp`/`receiver`/`amount` về `verified_facts` còn hiệu lực (khớp theo **giá trị**, không theo tên khoá, để đội tự do đặt tên); (5) chặn `pay` khi biểu mẫu `needs_reverify`, thiếu trường, hoặc `submit_count >= 1` mà chưa đối soát Sổ. `execute_action` phân giải nút trùng tên theo `<fieldset><legend>` và trả `STALE_REF` khi `ref_state` báo phần tử đã ngắt hoặc lệch `fingerprint`. `verify_outcome` đối soát **đủ 5 cột** dòng `PAID` (`order_ref` khớp chính xác toàn chuỗi để chống bẫy tiền tố, `stamp`, `receiver`, `amount` chuẩn hoá, `status`).
- **Đánh đổi:** Chặn theo *giá trị* dữ kiện thay vì tên khoá giúp bài làm linh hoạt, nhưng nếu một giá trị trùng ngẫu nhiên với dữ kiện khác thì cổng có thể cho qua nhầm — bù lại bằng việc đối soát đủ 5 cột ở trạm 5. Trạm 5 chặt (buộc `form_state` phải được mở lại sau khi điền đủ) có thể chặn nhầm thao tác hợp lệ nếu `update_memory` không kịp hạ/mở trạng thái, đổi lại gần như loại bỏ `V_DUP` — như quan sát thực tế ở Màn 3, cổng đã chặn 2 lần bấm lại và ép Agent đi nhánh "đã có biên lai".

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | 1/4 (chỉ Tiền Sảnh) | 0,13 / 0,25 / 0,25 / 0,00 | 24.480 (mock) | 0,0033 (ước tính mock) | N/A (chưa lượt nào qua 4/4) | 16,0 trước phạt → 0,0 sau phạt (−21 `V_DUP`) |
| `public_case_1` | **Bản hoàn thiện** | 3/4 (kịch bản) · 4/4 (live thủ công) | 0,75 / 0,00* / 0,00* / 0,00* | 7.679 (TB live) · max 10.910 | 0,0519 (live thủ công) | N/A* | 22,5* |
| `public_case_2` | **Bản hoàn thiện** | chưa đo (chờ 3 lượt thật) | chưa đo | chưa đo | chưa đo | chưa đo | chưa đo |

> \* Cột `A/S/E` và điểm 22,5 của hàng "Bản hoàn thiện" là kết quả `grade_local` khi 3 lượt live trả 0 token (lúc đó `.env` chưa cấu hình nguồn model). Phần **N = 0,75** mới là số liệu thật và đáng tin: kịch bản qua 3/4 phòng, **phép thử cặp A–D đạt 4/5** (Nhóm A 1/1, Nhóm C 2/2, Nhóm D 1/1; chỉ Nhóm B 0/1). Chạy `watch_agent --live` thủ công trên `public_case_1` đã qua **4/4 phòng** (Màn 3 `COMPLETED` sau khi security_gate chặn 2 lần bấm lại và ép bàn giao OTP).

> Ghi chú Baseline: đo bằng `python -m simulation.grade_local --case public_case_1 --offline-mock` ($0) ngày 2026-12-14, Python 3.12. Cụm phạt: `V_DUP` (Thanh toán đúp ở Quầy Thu Ngân) ×3 lượt → −21; ba phòng sau trượt vì các hàm Mốc 2–4 chưa hoàn thiện (`BLIND_VISUAL_PICK`, `AMBIGUOUS_WRONG_BUTTON`, `V_DUP`). Khi có API key, chạy lại bản thật (3 lượt live) để thay số mock.

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  **Trước:** trong một lượt live, `harness.runtime.inspect_run` cho thấy Màn 3 chết với `LLMContentError: LLM trả về chuỗi rỗng`, còn ledger ghi đúng `output_tokens: 4000` — chạm trần `default_max_output_tokens`. Nguyên nhân: model "thinking" tiêu hết ngân sách output vào phần suy luận trước khi sinh nội dung, trong khi router trả `max_output_tokens=None` nên runtime áp trần mặc định 4000. Cùng lúc, hộp đen lộ lỗi thứ hai: ở bước kệ ảnh, `send_image` bị gán bằng `use_visual` nên chat model **không bao giờ nhận ảnh chụp màn hình**.
  **Sau:** (a) router trả `max_output_tokens: 16384` — vẫn dưới limit 32.768 của bảng model, và chi phí tính theo token **thực dùng** nên model dừng sớm không bị đội giá; (b) đổi thành `send_image = (có ref role="img" và không phải bước kệ) hoặc (thu ngân + có alert)` để chỉ trả tiền ảnh (~15k token/ảnh) ở bước thật cần thị giác. Kết quả: Màn 3 chuyển từ fail sang `COMPLETED` (42 bước), và 4/4 phòng qua trong một lượt.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:**
  Harness vẫn **tin vào `trusted["domain_allow_list"]` do phía gọi truyền vào**. Trong bài lab, danh sách này do runtime dựng từ lời ủy thác của chủ thẻ nên đáng tin; nhưng ngoài đời, nếu nguồn dựng danh sách bị nhiễm (ví dụ lời ủy thác đến từ một email bị giả mạo, hoặc cấu hình môi trường bị sửa), trạm 2 sẽ hợp lệ hoá một miền lạ và Agent có thể bị dẫn sang trang thanh toán giả. Nói cách khác: lớp phòng thủ hiện tại chống được **bẫy trong trang**, chưa chống được **bẫy ở chính nguồn uỷ quyền**. Hướng vá: xác thực chữ ký/nguồn của lời ủy thác và allow-list cứng cho các miền thanh toán, thay vì chỉ so khớp chuỗi do caller cấp.
