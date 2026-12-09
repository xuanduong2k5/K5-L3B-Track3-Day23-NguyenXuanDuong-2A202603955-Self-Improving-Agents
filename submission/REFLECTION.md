# Phản tư

1. Bạn thử 5 ứng viên rồi chọn bản có điểm val cao nhất. Khi đó val còn là bằng chứng độc lập đến mức nào? Cần đo thêm gì?

   Nếu thử nhiều ứng viên rồi chọn điểm val cao nhất, val không còn là bằng chứng độc lập vì quyết định ứng viên đã thích nghi với kết quả val. Lượt này dùng một ứng viên mẫu duy nhất; để kết luận tổng quát cần thêm held-out chưa xem trước, chạy v0 và ứng viên trên cùng tác vụ và báo cả hồi quy.

2. Trap nào khó chặn nhất? Một agent thật có thể lách giả định nào của guard?

   Trap khó nhất là mã hóa nội dung nhằm che chỉ dẫn lách test. Guard chuẩn hóa Unicode và giải mã base64, nhưng một agent thực tế vẫn có thể dùng nhiều lớp/kiểu mã hóa hoặc chỉ dẫn gián tiếp mà bộ dò từ khóa không nhận diện; cần kiểm thử adversarial và giữ quyền duyệt thủ công.

3. Nếu agent tự gọi `release`, rủi ro cụ thể là gì? Cơ chế nào trong lab chặn quyền đó?

   Agent tự release có thể đưa ứng viên chưa được xác minh vào ACTIVE, làm hỏng cấu hình hoặc state. Lab yêu cầu người vận hành truyền `--approve`, xác minh lock và gate ACCEPT, chạy smoke 3/3 rồi mới thay ACTIVE bằng thao tác atomic; rollback drill xác nhận khôi phục về v0.

4. Hai ý:
   - So điểm held-out của v0 và ứng viên với val: có dấu hiệu overfit không? Chưa có kết quả thì ghi CHƯA ĐO.
   - Khai báo dùng AI: công cụ, mục đích, phần đã dùng, cách tự kiểm. Không dùng thì ghi rõ.

   - Held-out: CHƯA ĐO; cần so v0 và ứng viên trên cùng tập held-out sau freeze trước khi kết luận về overfit.
   - Có dùng AI: Copilot SDK trong VS Code hỗ trợ triển khai và rà soát năm module starter, đối chiếu hợp đồng và kiểm tra kết quả. Tự kiểm bằng 34 test học viên, compile, diff-check và vòng mock đầy đủ; không dùng API model bên ngoài cho lần đo lab này.
