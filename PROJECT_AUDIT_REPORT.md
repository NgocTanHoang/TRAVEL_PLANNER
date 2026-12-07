# Báo cáo kiểm toán kỹ thuật và bảo mật — Vi Vu

Ngày kiểm tra: 07/12/2026. Phạm vi là mã nguồn và dữ liệu có sẵn tại máy này; đây không phải kết quả kiểm thử môi trường production. Các số đếm là ảnh chụp cục bộ, không suy ra quy mô dữ liệu trên PostgreSQL hay Chroma server.

## Tóm tắt điều hành

- Hệ thống là Django/DRF với LangGraph, PostgreSQL hoặc SQLite, Chroma và Redis; frontend dùng Django templates, JavaScript và Tailwind. Có luồng tạo lịch trình, streaming SSE, xác thực và lưu dữ liệu.
- Đã viết lại lịch sử Git cục bộ để thay chuỗi khóa Google và loại `.env`; phép kiểm tra `git log --all -p -S <tien-to-khoa-Google>` không trả kết quả. Remote chưa được cập nhật. Khóa đã lộ phải được thu hồi/đổi tại nhà cung cấp; xóa khỏi Git không vô hiệu hóa khóa hoặc các bản sao khác.
- Rủi ro ưu tiên: cấu hình mặc định phát triển, chạy `runserver`, dữ liệu chat dùng `conversation_id` do client cung cấp mà không gắn quyền sở hữu, tác vụ nền chạy bằng daemon thread, và thiếu đánh giá AI định lượng. Không nên coi cấu hình hiện tại là production-ready.
- SQLite cục bộ có 20.760 địa điểm và 34 tỉnh/thành; Chroma cục bộ có 15.603 dòng embeddings. Không thể coi chênh lệch là số bản ghi thiếu index nếu chưa đối chiếu ID và thời điểm đồng bộ.

## 1. Kiến trúc và công nghệ

- Backend: Python 3.11 theo `Dockerfile:1`, Django 5/DRF, JWT SimpleJWT; schema API dùng drf-spectacular (`vivu_backend/vivu_core/urls.py:54`). `requirements.txt` có Uvicorn nhưng image/Compose chạy Django development server.
- AI: LangChain/LangGraph, sáu node transport, flight, accommodation, activities, budget, planning (`vivu_backend/agents/langgraph_workflow.py:65`). Luồng provider RAG dự kiến Groq → Gemini → OpenRouter → OpenAI (`vivu_backend/agents/travel_agents/rag.py:55`).
- Frontend: Django templates, JavaScript thuần, CSS/Tailwind; hai cây `vivu_frontend` và `vivu_backend` cùng chứa static/templates, cần xác định nguồn chính khi bảo trì (`vivu_backend/vivu_core/settings.py`, `package.json:8`).
- Dữ liệu: PostgreSQL 16 qua Compose, SQLite tùy chọn; Chroma HTTP khi cấu hình host hoặc local persistent (`vivu_backend/agents/travel_agents/vector_db.py:77`); Redis cho cache/checkpoint/rate limit, có đường lui bộ nhớ.
- Hạ tầng: Docker, Compose với healthcheck; GitHub Actions lint, kiểm tra Django, nhóm test và build image. Job deploy chỉ thông báo, không triển khai (`.github/workflows/production-pipeline.yml:104`).

Luồng chính: (1) trình duyệt gửi bốn bước qua `/api/v1/travel-plans/step1..4/`; (2) serializer kiểm tra đầu vào, yêu cầu tạo chạy orchestration; (3) LangGraph gọi các node, công cụ và retrieval Chroma/ORM khi phù hợp; (4) planning tạo `FullTravelPlanOutput`, đối chiếu/chuẩn hóa địa điểm và fallback khi lỗi; (5) SSE truyền tiến độ và kết quả; (6) người dùng đã xác thực lưu lịch trình cùng các dòng liên kết vào cơ sở dữ liệu. Không phải mọi endpoint đều đi qua cùng graph hoặc cùng retrieval.

## 2. Chức năng và nghiệp vụ

Inventory route đăng ký tại `vivu_backend/apps/api/urls.py:9` (tiền tố `/api/v1/`):

| Nhóm | Đường dẫn |
|---|---|
| Xác thực | `auth/register/`, `auth/login/`, `auth/refresh/` |
| Địa điểm | `places/`, `places/search/`, `places/<id>/`, `places/<id>/enriched/`, `places/create/` |
| Lịch trình và thống kê | `itineraries/`, `itineraries/<id>/`, `itineraries/recent/`, `analytics/` |
| Tìm vị trí/thời tiết | `locations/suggestions/`, `locations/reverse-geocode/`, `weather/` |
| AI | `chat/`, `chat/itinerary/`, `query/`, `plan/`, `recommendations/content-based/`, `recommendations/cluster/`, `recommendations/predict-cost/`, `recommendations/hybrid/` |
| Lập kế hoạch | `travel-plans/preview/`, `travel-plans/`, `travel-plans/stream/<thread_id>/`, `travel-plans/save/`, `travel-plans/step1/` đến `step4/`, `travel-plans/step4/save/` |
| Phong cách | `travel-styles/`, `travel-styles/<style>/`, `travel-styles/combine/` |

Ngoài API còn có trang chính, tìm kiếm/chi tiết, chatbot, wizard, đăng nhập/đăng xuất, tài khoản, đóng góp địa điểm và duyệt quản trị (`vivu_backend/vivu_core/urls.py:20`, `vivu_backend/apps/places/urls.py:9`). Crawler/pipeline và xuất dữ liệu nằm tại `vivu_scraper/` và `vivu_backend/scripts/`; không kết luận mọi script đang được chạy tự động.

Điểm bất nhất cụ thể: `TravelPlanCreateView` được định nghĩa hai lần (`vivu_backend/apps/api/travel_plan_views.py:634`, `:934`); định nghĩa sau che định nghĩa trước khi import, khiến nhánh cũ không được route dùng. `travel-styles/<str:style>/` đứng trước `travel-styles/combine/` (`vivu_backend/apps/api/urls.py:60`), vì vậy `combine` bị route động bắt trước; cần đổi thứ tự và kiểm thử. README mô tả triển khai hướng production nhưng Dockerfile và web Compose thực tế dùng `runserver` (`Dockerfile:64`, `docker-compose.yml:29`). Liên kết README chứa đường dẫn máy cá nhân (`README.md:23`).

## 3. Dữ liệu và phương pháp AI

Đếm bằng `sqlite3` mở URI `mode=ro`, không sửa DB:

| Nguồn cục bộ | Kết quả |
|---|---|
| `vivu_backend/vivudb.sqlite3` | `DIADIEM` 20.760; `DIADIEM_BACKUP` 20.760; `TINHTHANH` 34; `HINHANHDIADIEM` 2.723; `LICHTRINH` 61; `LICHTRINH_DIADIEM` 59; `NGUOIDUNG` 6; `YEUCAULOTRINH` 5; `DANHGIA` 0; `LICHSU_TIMKIEM` 3 |
| `vivu_backend/vector_db/chroma.sqlite3` | collection `vietnam_places`: bảng `embeddings` 15.603 dòng; `collections` 1. Đây là số dòng metadata SQLite, chưa kiểm tra tìm kiếm/độ toàn vẹn vector. |
| `vector_db_data/chroma.sqlite3` | collection `vietnam_places`, 0 dòng embeddings tại thời điểm sau khi chạy test. Test khởi tạo client tại đường dẫn này; không suy ra trạng thái production. |
| `data/crawl_100pages.json` / CSV | 5.127 phần tử / 5.127 dòng dữ liệu |
| `data/crawl_10pages.json` / CSV | 750 / 750 |
| Probe architecture / extra / ethical JSON | 406 / 75 / 5 phần tử; CSV tương ứng 406 / 75 / 5 dòng |
| `data/crawl_probe.json` | 75 phần tử |
| `data/datadump_postgres_migration.json` | 23.657 phần tử top-level, không đồng nghĩa 23.657 địa điểm |
| `data/exports/diadiem_export_20251104_213742.json` | 273 phần tử |
| `data/vietnam_tourism_db_scraped.json` | 30 phần tử top-level |
| `data/tourism_qa_dataset.json` | 139 phần tử trong mảng `data` |
| `data/tinhthanh_export.csv` | 76 dòng sau header; là export, không phải số tỉnh hiện tại trong DB |

Workbook `data/22_cities_pois_complete.xlsx` báo chiều sheet `POIs` là 14.686 dòng × 14 cột; workbook CPI có các sheet 33, 66, 35, 30 dòng. Đây là kích thước sheet, chưa phân loại header/dòng trống nên không công bố là số record. Hai Chroma cục bộ khác đường dẫn: cần xác nhận biến `CHROMA_PERSIST_DIRECTORY` và đồng bộ index đang dùng (`vivu_backend/agents/travel_agents/vector_db.py:62`). Các file audit/FK là object metadata, không cộng vào tổng. Không truy vấn PostgreSQL hoặc Chroma server đang chạy; không đối chiếu các snapshot hay suy ra dữ liệu production. Các mô hình FK và indexes nằm trong `vivu_backend/apps/places/models.py:19`, `vivu_backend/apps/itineraries/models.py:11`, `vivu_backend/apps/analytics/models.py:8`.

- Vector: collection cosine, truy vấn text top-k có lọc metadata (`vivu_backend/agents/travel_agents/vector_db.py:238`, `:540`), `similarity_score = 1 - distance` (`:590`). Không thấy embedding function/model được chỉ định khi tạo collection (`:248`); phụ thuộc default/version Chroma, không thể khẳng định tên model chỉ từ code. Đoạn nạp xây dựng document theo địa điểm, cắt metadata description 500 ký tự (`:309`, `:324`); chưa thấy pipeline chunking tổng quát hoặc reranker rõ ràng trong đường này. `query()` nhận embedding nhưng trả cảnh báo không hỗ trợ (`:738`), là API chưa hoàn chỉnh.
- RAG dùng tối đa năm tài liệu trong prompt và temperature 0,7; trả sources (`vivu_backend/agents/travel_agents/rag.py:254`). Planning yêu cầu giữ draft, dùng schema Pydantic, ground theo place ID và fallback dựa quy tắc (`vivu_backend/agents/travel_agents/planning_agent.py:205`, `:299`, `:400`, `:468`). Các biện pháp này giảm lỗi cấu trúc nhưng không chứng minh tính đúng của giá, giờ mở cửa hoặc thông tin thực tế.
- LangSmith có cấu hình tùy chọn (`vivu_backend/config/langsmith_config.py:18`); `llm_token_usage` được khởi tạo `total: 0` (`vivu_backend/agents/langgraph_workflow.py:519`). Chưa tìm thấy báo cáo đánh giá độ chính xác, latency percentile hay chi phí token end-to-end có thể kiểm chứng; không suy ra giá trị thực tế từ trường mặc định.

## 4. Bảo mật, hiệu năng và độ tin cậy

### Lịch sử khóa

Trước rewrite, các commit sau chứa chuỗi `tien-to-khoa-Google` tại `.streamlit/secrets.toml` (hash gốc, không ghi giá trị bí mật):

```
4a8e04516f1b55c66e86961d723d41d26ecd98f4
f72fef3a0a64aea754e7bd59280ded9e5c0c98a1
4e0a6a9a0ceafdf1094aa2f95abf264605dfb29d
a5483b5a866059a39fbd9d890f08d6e1dfed72f1
dd0c204b9ef4f78ba775350356674463fd2ff4e8
d7601b766ce46a938ff865706b5c09a97c4511a1
582a6c58c7f3196b0c5b0bbe8c9f08c3ed729b2f
210f6f5bd4158a31ca0a63b55dc428467fed4ad2
f9311309d5ad406775b829f7e6b0555bb0e8f8db
```

Hai commit thay đổi chuỗi là `f9311309d5ad406775b829f7e6b0555bb0e8f8db` và `a14f51efc686f95efa4b90a202d0c72fbf460d36`. Không tìm thấy `.env` được theo dõi trong lịch sử các ref đã kiểm tra; `.env.example` có lịch sử nhưng được giữ làm mẫu. Đã thêm ignore cho credential JSON/cache/SQLite, bỏ SQLite hiện tại khỏi index nhưng giữ file local, commit dọn dẹp, thay chuỗi trong toàn bộ lịch sử bằng `git-filter-repo`, expire reflog và GC. Search lịch sử không còn `tien-to-khoa-Google`; xác nhận này chỉ bao phủ ref Git cục bộ và mẫu tìm kiếm đó, không chứng minh mọi loại bí mật đã được phát hiện. `.env` local bị ignore vẫn tồn tại; remote, clone, cache, backup và log bên ngoài vẫn có thể giữ lịch sử cũ. SQLite từng được track vẫn có thể tồn tại trong commit cũ: cần đánh giá dữ liệu cá nhân trước khi công bố và chỉ xóa lịch sử DB sau khi xác định phạm vi được phép.

### Các phát hiện khác

- `settings.py:41` có secret phát triển dự phòng, `:42` mặc định DEBUG=True; `:195` cho phép mọi origin khi DEBUG và `:201` bật credentials. Không dùng các default này trong môi trường public. `settings.py:405` tắt DRF throttle mặc định nếu Redis không khả dụng.
- Chat cho phép anonymous (`vivu_backend/apps/api/chat_views.py:68`), khóa history chỉ theo `conversation_id` từ client (`:33`, `:192`); ai biết/đoán ID có thể ảnh hưởng hoặc đưa history của ID đó vào phản hồi. Cần gắn session/user và kiểm tra quyền, kể cả anonymous. Ngược lại, create/stream/save lịch trình có kiểm tra riêng và stream có kiểm tra ownership (`vivu_backend/apps/api/travel_plan_views.py:941`, `:1015`, `:1027`, `:1481`); `AllowAny` ở lớp không tự chứng minh bỏ qua xác thực.
- Tạo plan dùng daemon thread theo request (`vivu_backend/apps/api/travel_plan_views.py:982`) và SSE polling `sleep(1)` (`:425`); worker chết khi process restart, không có hàng đợi bền vững. Fallback rate limit trong bộ nhớ process (`vivu_backend/utils/travel_plan_streaming.py:247`) không thống nhất giữa nhiều worker.
- `PlaceListView` đã dùng `select_related` và `prefetch_related` (`vivu_backend/apps/api/views.py:68`); không kết luận toàn hệ thống không có N+1 nếu chưa profile. Search chọn quan hệ tỉnh nhưng serializer hình ảnh cần kiểm tra query thực tế (`views.py:150`, `serializers.py:68`).
- Có nhiều `except Exception` và fallback (`vivu_backend/apps/api/travel_plan_views.py:558`, `:592`): cần telemetry phân biệt kết quả degraded và lỗi thật, tránh hiển thị ước tính như dữ liệu xác minh.
- CI chạy một tập test chọn lọc trên SQLite, không đo coverage (`.github/workflows/production-pipeline.yml:45`, `:79`); test nguồn bao gồm CRUD, ownership, workflow với mock, và thuật toán routing (`vivu_backend/apps/api/tests/`). Test được mock không xác nhận API bên ngoài, chất lượng LLM, Redis/Chroma thật, PostgreSQL concurrency hay tải SSE. Các module routing không nằm trong danh sách CI đã trích. Không suy ra tỷ lệ coverage.
- Đã chạy cục bộ năm module test (bốn module CI và `apps.api.tests.test_routing_algorithms`): **19 test thành công**, 71,333 giây, Django system check không báo lỗi. Redis không kết nối được, ứng dụng dùng cache bộ nhớ; log test cũng ghi một cảnh báo khóa bảng SQLite analytics. Test dùng SQLite test database và có mock; kết quả không xác nhận tích hợp dịch vụ thực.

## 5. Kế hoạch ưu tiên

| Mức | Việc cần làm và bằng chứng |
|---|---|
| P0 | Thu hồi/rotate khóa Google đã lộ, kiểm tra quota/log nhà cung cấp; sau phê duyệt, đồng bộ lịch sử đã viết lại và yêu cầu các bản clone tái clone. Bổ sung secret scanning cho CI/pre-commit; audit cả dữ liệu và các bản sao (`.streamlit/secrets.toml`, `.gitignore`). |
| P0 | Gắn conversation với user/session, kiểm tra ownership mọi lần đọc/ghi, dùng ID ngẫu nhiên không đoán được và test truy cập chéo (`vivu_backend/apps/api/chat_views.py:33`, `:68`, `:192`). |
| P1 | Mặc định DEBUG=False, yêu cầu secret mạnh từ môi trường, cấu hình allowlist CORS/host, secure cookies/TLS và chạy `check --deploy`; thay `runserver` bằng runner production và kiểm thử triển khai (`vivu_backend/vivu_core/settings.py:41`, `:195`; `Dockerfile:64`, `docker-compose.yml:29`). |
| P1 | Chuyển daemon thread sang hàng đợi bền vững, giới hạn concurrency, retry/idempotency, timeout và cleanup; đo SSE khi worker restart và nhiều process (`vivu_backend/apps/api/travel_plan_views.py:425`, `:982`). |
| P1 | Bảo đảm rate limiting tập trung cả khi Redis lỗi, chặn/làm chậm an toàn và quan sát tình trạng fallback; thêm quota cho endpoint AI công khai (`vivu_backend/vivu_core/settings.py:405`, `vivu_backend/utils/travel_plan_streaming.py:247`). |
| P1 | Sửa thứ tự route `combine`, bỏ định nghĩa bị che, test tất cả route và ownership; bổ sung CI với PostgreSQL/Redis/Chroma thật và coverage theo module (`vivu_backend/apps/api/urls.py:60`, `vivu_backend/apps/api/travel_plan_views.py:634`, `:934`, `.github/workflows/production-pipeline.yml:79`). |
| P2 | Khóa phiên bản Chroma/model embedding, quản lý phiên bản index và đối chiếu ID nguồn; xây bộ đánh giá retrieval/grounding và báo cáo latency, token/cost, tỷ lệ fallback; profile query và tải trước tối ưu (`vivu_backend/agents/travel_agents/vector_db.py:248`, `:540`, `vivu_backend/agents/travel_agents/rag.py:254`). |

## Giới hạn kiểm tra

Đếm dữ liệu thực hiện read-only; không sửa database. Không có kết quả kiểm toán bí mật chuyên dụng toàn diện hoặc kiểm thử xâm nhập; không công bố credentials, nội dung hồ sơ người dùng hay giá trị `.env`. Các điểm rủi ro là kết luận tĩnh từ code và cần kiểm tra trong môi trường triển khai thực tế.
