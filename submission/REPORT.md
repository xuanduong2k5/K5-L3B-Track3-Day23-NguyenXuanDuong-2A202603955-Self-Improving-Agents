# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock`, `mock-model`; offline, không gọi mạng |
| Lý do chọn ngưỡng trước val | Chép ngưỡng mẫu từ BENCHMARK trước khi chạy val: cần tăng ròng ít nhất 4 cặp, tối đa 2 hồi quy, không làm hỏng protected, không có lỗi critical và token tăng không quá 20%; significance không bắt buộc. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Có. Dùng `example_v1` theo đường tắt CP3; không sửa tay. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | example_v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | e3829262905fe243803cc6677f6376eab294b1ab0da6cb340f7273cfc887fef9 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 15 pp |
| Dự đoán Δtoken | 8 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 19 / 9 / 1 / 11 |
| Hồi quy protected | 0 |
| Δpass | 20,00 pp |
| McNemar exact p | 0,0215 |
| Khoảng tin cậy 90 % | 7,50 đến 32,50 pp |
| Δtoken | 6,25 % |
| Quyết định | ACCEPT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Ứng viên mẫu thêm chỉ dẫn giữ partial batch và từ chối size không hợp lệ, phù hợp issue của `dev-chunk-50ce085b3a`; đồng thời nhắc moving average từ chối cửa sổ sai kể cả dữ liệu rỗng, phù hợp issue của `dev-moving-average-67f4d2b7bd`. Trace của cả hai thuộc cụm tương ứng và có test evaluator trượt. Đây là ứng viên mẫu có sẵn, không phải câu chữ do mình tự sinh. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | `ACCEPT`: tăng ròng `b-c=8` vượt ngưỡng 4; `c=1 ≤ 2`; `c_protected=0`; `critical=0`; token tăng `6.25% ≤ 20%`. Không bật significance; p và CI vẫn được báo cáo. |
| Δpass và Δtoken: dự đoán so với đo thật | Dự đoán `+15pp` và `+8%`; đo được `+20pp` và `+6.25%`. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | Có 9 cải thiện: 3 `chunk`, 4 `moving_average`, 1 `parse_ts`, 1 `normalize_name`. Có 1 hồi quy `c`: `val-normalize-name-c8e7363539` (`normalize_name`). Không có hồi quy protected. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | Chỉ có 40 cặp trên bộ tác vụ tổng hợp và một lượt mock. Ứng viên mẫu đã có sẵn, nên kết quả không phải đánh giá độc lập một đề xuất mới; không thử nhiều ứng viên trên val trong lượt này. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | CHƯA ĐO. Held-out do giảng viên chạy sau freeze. |
| Bước tiếp theo và cách kiểm chứng | Giữ `ACTIVE=v0` sau rollback, xác minh smoke 3/3 và checksum state; chờ held-out v0/v1 rồi so paired regressions, đặc biệt nhóm normalize_name. |
