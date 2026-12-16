# Kiểm toán kỹ thuật Vi Vu Travel Planner

Ngày kiểm tra 7/12/2026, múi giờ Asia/Saigon. Phạm vi gồm Git cục bộ, mã ứng dụng, cấu hình container, bộ test SQLite và hai ảnh chụp dữ liệu. Kết quả production cần được đo trên chính môi trường triển khai.

## 1. Lịch sử Git và cấu hình

- Đã viết lại lịch sử cục bộ với `git-filter-repo`, xóa blob theo ID và đường dẫn, xử lý cả các ref checkpoint cục bộ mà công cụ bỏ qua, rồi expire reflog và chạy GC. Trước khi lọc có **19 blob trên 10.000.000 byte**, bao gồm SQLite, Chroma, vector, mô hình và dump. Sau khi lọc có **0 blob** vượt ngưỡng theo `git rev-list --objects --all` và `git cat-file --batch-check`. Video dùng Git LFS nên lịch sử Git giữ con trỏ của video.
- Lịch sử đã bỏ tệp cấu hình sinh bởi TestSprite có chuỗi dạng khóa API và thay các chuỗi mật khẩu hardcode phát hiện được. Lần quét sau lọc có **0 khớp** theo các mẫu đã dùng cho Google, Groq, OpenAI, GitHub, AWS, khóa riêng, Slack và phép dò gán credential. Lệnh Git pickaxe tìm tiền tố khóa Google trả 0 byte. Đây là kiểm tra theo mẫu trên ref và tệp dự án, không bao gồm giá trị credential trong tệp môi trường runtime bị ignore.
- Dump PostgreSQL được giữ lại ngoài Git trong thư mục dữ liệu cục bộ. SQLite, thư mục Chroma, PBF, checkpoint và cache được ignore. Cấu hình mẫu dùng placeholder. Django từ chối secret rỗng hoặc placeholder khi DEBUG tắt. Giá trị đã bị công bố trước đây cần được thu hồi tại nhà cung cấp. Ref trên GitHub và clone khác có thể còn lịch sử cũ cho đến khi được đồng bộ theo quy trình của chủ repo.

## 2. Kiến trúc và nghiệp vụ

1. Trình duyệt dùng Django templates và JavaScript gửi yêu cầu wizard, chat hoặc tra cứu địa điểm. Django REST Framework xử lý đầu vào, xác thực tài khoản và quyền sở hữu lịch trình.
2. LangGraph điều phối transport, flight khi phù hợp, accommodation, activities, budget và planning. Dữ liệu quan hệ dùng PostgreSQL trong Compose hoặc SQLite cục bộ. Chroma phục vụ tìm POI theo ngữ nghĩa. Redis chia sẻ cache, trạng thái tiến trình và replay SSE.
3. Planning tạo lịch trình theo schema Pydantic, chuẩn hóa tuyến và đối chiếu ID/tên địa điểm với POI đang hoạt động tại tỉnh đích. Khi provider lỗi, pipeline có thể dùng bản kế hoạch theo quy tắc. Kết quả truyền qua SSE và được lưu với trạng thái `draft` khi người dùng lưu.
4. Gunicorn dùng worker Uvicorn và entry point ASGI. SSE chọn trình lặp bất đồng bộ cho request ASGI và giữ trình lặp đồng bộ cho môi trường WSGI. Cấu hình Compose gọi cùng CMD như image.

Đã bỏ định nghĩa `TravelPlanCreateView` bị che khuất và bổ sung khai báo schema SSE. Route `travel-styles/combine/` đứng trước route tham số. Chi phí di chuyển dùng tổng đã bao gồm vé. Test với vé 2.000.000 đồng, lưu trú 1.000.000, ăn uống 300.000 và hoạt động 200.000 xác nhận tổng 3.920.000 đồng sau 420.000 đồng dự phòng. Migration 0004 chuyển giá trị lịch trình `active` cũ về draft. Migration 0005 bổ sung active vào enum để trình lưu lịch trình có thể ghi trạng thái này. Dữ liệu đã chuyển trong 0004 vẫn là draft.

`/api/v1/places/` trả mặc định 20 mục, tối đa 100 mỗi trang qua `limit` và `offset`. `count` là tổng kết quả phù hợp. Hai tài khoản hoặc hai phiên khách dùng cùng ID hội thoại vẫn có lịch sử riêng. Chat dùng JWT hoặc phiên Django kèm kiểm tra CSRF cho tài khoản đăng nhập, và tiếp tục hỗ trợ khách. Search history của tài khoản đi qua kiểm tra đăng nhập và lọc theo người dùng.

## 3. Ingestion và tính tái lập

`import_open_data` đọc PBF/OSM XML cục bộ, trích POI có tên và tọa độ, tra polygon WGS84, ghi provenance và upsert theo ID OSM có unique constraint. Checkpoint lưu dấu băm dữ liệu đầu vào, thiết lập liên quan và vị trí đã xử lý. Lần chạy lại đọc tuần tự và bỏ qua phần đã hoàn tất. Một điểm nằm ngoài ranh giới hoặc trùng nhiều tỉnh bị bỏ qua và được đếm. Luồng thu thập trực tiếp từ cổng dữ liệu du lịch của chính phủ bị chặn tại entry point và hàm tải dữ liệu cũ.

Làm giàu tài liệu chỉ dùng URL Wikipedia tiếng Việt từ tag OSM ở địa danh có bài phù hợp. Yêu cầu thực hiện đơn luồng, chờ 1,5 giây trước mỗi lượt, có ngân sách yêu cầu và cache. Dữ liệu OSM theo ODbL, trích đoạn Wikipedia mang provenance và giấy phép CC BY-SA. Một số snapshot cũ không có metadata đủ để xác nhận nguồn gốc của toàn bộ các bản ghi. [Điều khoản OSM](https://www.openstreetmap.org/copyright) · [Điều khoản Wikimedia](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use)

Mẫu thật dùng API bản đồ OpenStreetMap ở hai ô tọa độ Hà Nội `105.833,21.027,105.837,21.030` và TP.HCM `106.694,10.772,106.699,10.777`. Catalog Natural Earth có 63 polygon. Kết quả là **19 POI Hà Nội** và **94 POI TP.HCM**, tổng **113**. Một địa danh có trích đoạn Wikipedia. Chạy lại checkpoint TP.HCM xử lý **0** POI. Nhập lại Hà Nội từ PBF giữ tổng 113 POI và truy vấn Chroma có bộ lọc Hà Nội trả 3 POI. `rebuild_chroma` tạo **113 embedding** bằng mô hình mặc định của Chroma trong lúc chạy mẫu, tải bản ONNX all-MiniLM-L6-v2. Index được xây theo thứ tự khóa POI, mỗi POI đang hoạt động một document, kiểm tra số lượng rồi thay collection.

| Loại POI | Tổng snapshot cũ | Đang hoạt động snapshot cũ | Mẫu hai thành phố |
| --- | ---: | ---: | ---: |
| Địa danh | 9.160 | 9.158 | 5 |
| Giải trí | 1.175 | 1.175 | 0 |
| Khác | 1.001 | 1.001 | 0 |
| Khách sạn | 5.134 | 5.134 | 42 |
| Mua sắm | 991 | 985 | 0 |
| Nhà hàng/quán cà phê | 3.297 | 3.297 | 66 |
| Giá trị cũ `shopping` | 2 | 2 | 0 |
| **Tổng** | **20.760** | **20.752** | **113** |

Đếm bằng `count_local_records.py` qua SQLite URI `mode=ro`. Snapshot ứng dụng có **34** tỉnh/thành, **61** lịch trình và **2.723** ảnh, còn snapshot mẫu có 63 dòng tỉnh/thành và 0 lịch trình. Chroma legacy tại `vivu_backend/vector_db` có **15.603** dòng embedding. Chroma mặc định `vector_db_data` có **0** dòng tại thời điểm đo. Index mẫu độc lập có **113** dòng. Chênh lệch số dòng giữa các snapshot không phản ánh tỷ lệ POI chưa index nếu chưa đối chiếu ID và nguồn dữ liệu.

## 4. AI, grounding và quan sát vận hành

Retrieval dùng tìm kiếm top-k trên Chroma, có lọc metadata. Document index gồm tên, tỉnh, loại, địa chỉ và mô tả; đường rebuild hiện dùng một document cho mỗi POI. RAG chat giới hạn tài liệu đưa vào prompt và có thể trả nguồn. Planning khóa cấu trúc bằng Pydantic, ưu tiên POI có thật, đối chiếu tên/ID và chuẩn hóa plan B. Một số item thiếu đối sánh được thay bằng POI theo nhóm, nên metric tách số khớp trực tiếp, số thay thế và số còn thiếu. Tỷ lệ khớp dựa trên DB đích, không đo tính đúng của mô tả, giờ mở cửa, giá vé hoặc relevance.

Log sự kiện `agent_metrics` ghi thời gian từng agent bằng đồng hồ đơn điệu. Payload analytics và kết quả SSE có thời gian toàn luồng, provider/model tạo JSON đã được chấp nhận, số POI theo kết quả đối sánh và ước tính token/chi phí của lần gọi structured output thành công. Chi phí dùng bảng giá do vận hành cấu hình; nếu thiếu giá, kết quả là null. Chưa có đo latency p50/p95 trên tải production, chi phí hóa đơn hay độ chính xác của lịch trình.

## 5. Kiểm thử và triển khai

- `manage.py check` báo 0 lỗi. `makemigrations --check --dry-run` không phát hiện chênh lệch. Các migration chạy thành công trên SQLite mới trong mẫu ingestion.
- Bộ test SQLite hoàn tất **31/31 trong 11,542 giây**. Bao gồm quan hệ dữ liệu, quyền sở hữu, điều hướng URL, tổng chi phí, phân trang, lịch sử chat, iterator SSE trên ASGI, checkpoint và thay collection. Mock dùng cho dịch vụ ngoài và embedding trong test CI; lần rebuild mẫu dùng model thật. Một bài workflow ghi cảnh báo khóa bảng analytics khi dùng SQLite, nhưng suite vẫn đạt.
- `check --deploy` chạy thành công với **31 cảnh báo** trong môi trường kiểm tra, chủ yếu về schema OpenAPI của các view cũ và cấu hình HTTPS/HSTS/cookie/secret kiểm thử. `docker compose config --quiet` hợp lệ. Docker daemon không sẵn sàng nên chưa build và chạy image tại máy này. CI có system check, kiểm tra migration, tám module test và build image. Chưa có kết quả của một lượt CI từ xa cho lịch sử mới.

## 6. Việc cần kiểm chứng tiếp

| Ưu tiên | Hành động |
| --- | --- |
| P0 | Thu hồi credential từng công bố. Sau khi chủ repo duyệt, cập nhật nhánh từ lịch sử mới và xử lý các bản clone/ref còn lưu lịch sử cũ. |
| P1 | Chạy smoke test trên Docker với PostgreSQL, Redis và Chroma thật. Xác nhận proxy SSE, TLS, secure cookie, giới hạn kết nối và khả năng phục hồi sau khi worker dừng. |
| P1 | Chuyển tác vụ tạo lịch trình từ daemon thread sang hàng đợi bền vững. Giám sát lúc Redis mất kết nối để tránh cache theo process làm gián đoạn resume. |
| P1 | Bổ sung kiểm thử schema rõ ràng cho các APIView còn cảnh báo. Kiểm tra hiệu năng query và telemetry analytics trên PostgreSQL. |
| P2 | Chạy import toàn quốc với bộ ranh giới đã chọn. Đối chiếu ID giữa DB và index, đo Recall@k trên tập câu hỏi tiếng Việt và thiết lập SLO cho workflow. |
