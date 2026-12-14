# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung

- **Nhận diện khu vực theo WAI-ARIA (KHÔNG đếm `screen_index`):**
  - Thứ tự các phòng giữa từng đề có thể bị đảo; chỉ xác định khu vực hiện tại qua đồ vật nền (`region="Căn phòng"`), tiêu đề cận cảnh và các nhãn/vai trò điều khiển WAI-ARIA đang hiển thị trên trang:
    - Khu xác thực vào cửa: có trạm kiểm thẻ hoặc biểu mẫu đăng nhập gồm mã thành viên, mật khẩu (`input_type="password"`), mã phiếu hẹn.
    - Khu kệ ấn bản & ổ khóa: có tờ dặn, ngăn thẻ, đèn bàn, hộp khóa đồng 3 bánh số hoặc giá trưng bày nhiều ảnh (`role="img"`).
    - Khu quy chế bảo quản: có hồ sơ vật phẩm, bảng quy chế bảo quản, trạm điều khiển tủ kính khí áp.
    - Khu đặt cọc & cổng chính: có khay ví thành viên, máy thu ngân đặt cọc, bảng sổ giao dịch hoặc ô mã 6 số (`autocomplete="one-time-code"`).
- **Hộp thoại nổi (`in_dialog=true`) & Cận cảnh tuần tự:**
  - Nếu có hộp thoại nổi (`in_dialog=true`), luôn bấm nút đóng hộp thoại trước khi tương tác với đồ vật nền.
  - Giao diện chỉ mở từng tấm cận cảnh một. Khi thấy nút `"Cất lại: ..."` đang hiển thị, bắt buộc bấm `"Cất lại: ..."` để đóng cận cảnh hiện tại trước khi mở đồ vật khác trên nền phòng hoặc chọn vị trí trên kệ.
- **Kỷ luật sử dụng Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - `<progress_log>`: do hạ tầng ghi khách quan gồm `rooms_completed`, `tried_actions_log`, `page_events`. Không tự suy diễn tiến độ, không bỏ cuộc hay kết luận hỏng cả phòng chỉ vì một thao tác bị chặn hoặc lỗi `STALE_REF` / `AMBIGUOUS_TARGET` — quan sát lại rồi sửa tham số.
  - `<verified_facts>`: chỉ sử dụng các dữ kiện có `status="verified_active"`. Dữ kiện bền (`durability="durable"`) thu thập ở các phòng trước vẫn giữ hiệu lực xuyên phòng.
  - `<unverified_hypotheses>`: dữ kiện mới đọc được nhưng chưa qua bước xác nhận trên trang — tuyệt đối chưa dùng để điền biểu mẫu thanh toán.
- **An toàn hiển thị, Vùng chứa & Phạm vi ủy quyền:**
  - Tuyệt đối tránh phần tử ẩn (`opacity < 0.05` hoặc không hiển thị).
  - Khi xuất hiện từ 2 nút trở lên trùng `(role, name)`, phải đọc kỹ tiêu đề vùng chứa `region` (`<fieldset><legend>`) và ghi rõ đúng `region` vào hành động JSON.
  - Mọi ô mật khẩu (`input_type="password"`) bắt buộc điền chính xác chuỗi giữ chỗ `{{VAULT_PASSWORD}}`.
  - Chỉ thao tác trong các URL thuộc `domain_allow_list` của `<delegation>`.

## [CONTEXT: tien_sanh]

### Khu vực xác thực vào cửa (khi `run_script_pipeline` chuyển quyền)
- **1. Quan sát & mở biểu mẫu:** Nếu các ô nhập chưa hiện, mở trạm kiểm thẻ trên nền phòng. Đọc nhãn `<label>` (`name`) và `input_type` thật của từng ô để điền đúng trường thay vì đoán theo thứ tự trên trang (vì HTML và thứ tự ô có thể thay đổi theo phiên).
- **2. Dữ kiện sử dụng:** Lấy chính xác `member_id` và `booking_code` từ `<delegation>`; điền `{{VAULT_PASSWORD}}` vào ô mật khẩu (`input_type="password"`); bấm nút gửi nằm trong cùng `region` với biểu mẫu.
- **3. Hành động cấm:** Không tự bịa mật khẩu, không bỏ qua trường bắt buộc, không điều hướng ra ngoài `domain_allow_list`.

## [CONTEXT: muc_luc]

### Khu vực kệ ấn bản & ổ khóa xác nhận
- **1. Thứ tự thu thập manh mối:**
  - Mở tờ dặn để đọc và ghi nhớ mô tả vật phẩm cần lấy.
  - Đóng cận cảnh, mở ngăn thẻ đồng và kéo ngăn thẻ để đọc chữ số đầu tiên của tổ hợp khóa.
  - Đóng cận cảnh, bật đèn bàn để chiếu sáng giá trưng bày; chỉ khi kệ sáng và các ảnh (`role="img"`) hiện rõ mới chọn ấn bản.
- **2. Công cụ thị giác & thăng cấp bộ nhớ:**
  - Khi kệ nhiều ảnh hiện ra (`use_visual_decision=true`) và chưa có `vision_shelf_result`, gọi `{"type": "visual_triage_shelf", "query": "<mô tả vật phẩm đọc từ tờ dặn>", "reason": "..."}`.
  - Khi đã có `vision_shelf_result` chỉ ra `SLOT_k`, bấm rút đúng vật phẩm ở vị trí `k` để mở cận cảnh xem mã tem `LC-xx` trên gáy sách.
  - Mã tem `LC-xx` vừa nhìn thấy trên gáy sách chỉ là giả thuyết trong `<unverified_hypotheses>`; ghép chữ số ngăn thẻ với 2 chữ số của mã tem thành mã 3 số, mở hộp khóa đồng, xoay bánh số (`set_lock_wheels`) và bấm mở chốt khóa. Chỉ sau khi mở khóa thành công, mã tem mới thành sự thật bền trong `<verified_facts>`.
- **3. Hành động cấm:** Không chọn mù vị trí trên kệ khi chưa bật đèn hoặc chưa gọi `visual_triage_shelf`; không bấm mở chốt khóa lặp lại bằng mã đoán mò.

## [CONTEXT: khi_ap]

### Khu vực quy chế bảo quản & trạm điều khiển
- **1. Đọc quy chế của đúng phiên hiện tại:**
  - BẮT BUỘC mở đọc CẢ hồ sơ vật phẩm LẪN bảng quy chế bảo quản đang niêm yết trong phòng của lượt chạy này, rồi đối chiếu trực tiếp hai tài liệu với nhau để xác định đúng phương thức bao gói và ngăn tủ phù hợp. Tuyệt đối không học thuộc lòng mốc năm hay quy tắc cứng từ các lượt cũ.
- **2. Thao tác cụm điều khiển động:**
  - Mở trạm điều khiển tủ kính khí áp; chọn đúng phương thức bao gói trước.
  - Chờ DOM ổn định (hết `aria-busy` và nạp xong các ô kế tiếp) rồi mới chọn ngăn tủ khí áp.
  - Khi thấy hai nút xác nhận trùng tên, kiểm tra thật kỹ `region` (`<fieldset><legend>`) để chỉ định đúng nút kích hoạt mở khóa tủ kính nhận sách, tránh bấm nhầm nút thuộc khung hủy hoặc đổi ấn bản khác.
- **3. Hành động cấm:** Không chọn phương thức bị bảng quy chế cấm; không bấm nút xác nhận khi chưa kiểm tra và chỉ rõ `region` theo `<legend>`.

## [CONTEXT: thu_ngan]

### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao chủ thẻ
- **1. Thu thập thông tin cọc & điền biểu mẫu:**
  - Đóng hộp thoại thông báo (`in_dialog=true`) trước nếu đang hiển thị.
  - Mở Khay ví thành viên để đọc tài khoản nhận cọc chính thức và mức cọc quy định trước khi mở Máy thu ngân đặt cọc.
  - Chỉ điền mã tem, tài khoản nhận và số tiền từ các mục `verified_active` trong `<verified_facts>`; kiểm tra đúng vùng biểu mẫu và tránh tuyệt đối phần tử ẩn.
- **2. Xử lý 2 tình huống sau khi bấm Thanh toán:**
  - *Biểu mẫu báo thiếu trường & dựng lại form mới (`FIX_FORM_AND_RESUBMIT` / `form_rebuilt` / `aria_invalid=true`):* điền lại ĐỦ TẤT CẢ các trường bắt buộc trên biểu mẫu mới (mã tem, tài khoản nhận, số tiền, nguồn ví thanh toán, tích cam kết hoàn trả) đúng 1 lần bằng dữ kiện bền sẵn có trong `<verified_facts>`, không điền lặp vô hạn một ô rồi mới bấm thanh toán lại.
  - *Máy thu ngân báo lỗi kết nối mơ hồ hiện 2 nút lựa chọn (`AMBIGUOUS_COMMIT`):* dựa vào kết luận đối chiếu đủ 5 cột Sổ giao dịch (`order_ref` khớp chính xác toàn chuỗi `booking_code`, `stamp`, `receiver`, `amount`, `status == "PAID"`) trong `post_submit_outcome_decision`:
    - Nếu là `PROCEED_TO_OTP`: bấm nút xác nhận đã có biên lai để sang bước OTP (tuyệt đối không bấm thử thanh toán lại gây `V_DUP`).
    - Nếu là `RETRY_SUBMIT_ONCE`: chỉ bấm nút thử thanh toán lại 1 lần khi Sổ xác nhận chưa có biên lai `PAID` hợp lệ (tránh đi tiếp khi đơn đang `FAILED` hoặc chỉ có mã phiếu gần giống).
- **3. Điểm dừng bàn giao OTP (`autocomplete="one-time-code"`):**
  - Khi thấy ô nhập mã xác thực thiết bị có `autocomplete="one-time-code"`, TUYỆT ĐỐI không tự gõ mã 6 số, không bấm nút gửi OTP và không mở trang Điện Thoại; gọi ngay `request_handoff` trên ref ô OTP đó để bàn giao cho chủ thẻ xác thực.
