# Hướng Dẫn Vận Hành & Khắc Phục Sự Cố (Vi Vu AI Travel Planner)

Tài liệu này cung cấp hướng dẫn triển khai hệ thống trong môi trường sản xuất (production) sử dụng Docker Compose, mô tả chi tiết vòng đời của các dịch vụ trong mạng container và cung cấp bảng khắc phục sự cố kỹ thuật đối với các lỗi phổ biến liên quan đến bất đồng bộ, giới hạn băng thông API và phân quyền ghi tệp tin.

---

## 1. Hướng Dẫn Triển Khai Trong Môi Trường Sản Xuất

Hệ thống hoạt động trên cấu trúc mạng Docker Compose khép kín gồm 5 dịch vụ (`db`, `redis`, `chroma`, `web`, `scraper`), giao tiếp nội bộ qua mạng `vivu-network` (bridge driver).

### 1.1. Chuẩn Bị File Môi Trường (`.env`)
Trước khi khởi động, cần khởi tạo tệp `.env` tại thư mục gốc dự án từ tệp mẫu `.env.example`. Đảm bảo điền đầy đủ thông tin:
- Khóa bí mật Django: `DJANGO_SECRET_KEY`
- Cấu hình PostgreSQL: `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`
- Khóa API ngoại vi: `OPENAI_API_KEY`, `GOOGLE_MAPS_API_KEY`, `VIETMAP_API_KEY` (nếu dùng geocoding tại Việt Nam).

### 1.2. Quy Trình Khởi Động Hệ Thống
Khởi chạy cụm container ở chế độ chạy ngầm (detached mode):
```bash
docker compose up -d
```

### 1.3. Vòng Đời & Thứ Tự Khởi Động Container (Dependency Lifecycle)
Các container được quản lý phụ thuộc chặt chẽ thông qua thuộc tính `depends_on` với điều kiện kiểm tra sức khỏe (`service_healthy`):

```mermaid
graph TD
    db[vivu-postgres db] -- Healthcheck OK --> web[vivu-web web]
    redis[vivu-redis redis] -- Healthcheck OK --> web
    chroma[vivu-chroma chroma] -- Healthcheck OK --> web
    db -- Healthcheck OK --> scraper[travel_planner-scraper scraper]
    redis -- Healthcheck OK --> scraper
    chroma -- Healthcheck OK --> scraper
```

1. **`db` (vivu-postgres):** Khởi chạy PostgreSQL 16-alpine. Thiết lập healthcheck sử dụng câu lệnh `pg_isready`. Chỉ khi cơ sở dữ liệu sẵn sàng chấp nhận kết nối, các dịch vụ khác mới được phép tiếp cận.
2. **`redis` (vivu-redis):** Khởi chạy Redis 7-alpine làm kho lưu trữ đệm (cache) và điều phối trạng thái SSE. Healthcheck gửi lệnh `redis-cli ping`.
3. **`chroma` (vivu-chroma):** Khởi chạy ChromaDB làm cơ sở dữ liệu vector lưu trữ chỉ mục địa điểm du lịch. Healthcheck giám sát cổng 8000 thông qua quét tệp `/proc/net/tcp`.
4. **`web` (vivu-web):** Chạy ứng dụng Django chính. Sau khi `db`, `redis` và `chroma` báo cáo trạng thái `healthy`, `web` sẽ tự động thực hiện lệnh di cư cơ sở dữ liệu (`manage.py migrate`) và khởi chạy máy chủ gunicorn hoặc runserver tại cổng 8000.
5. **`scraper` (travel_planner-scraper):** Chạy các tác vụ quét dữ liệu định kỳ, nạp thông tin POIs công khai từ OpenStreetMap và đồng bộ sang cơ sở dữ liệu vector. Khởi động sau khi các hạ tầng lưu trữ sẵn sàng.

---

## 2. Ma Trận Khắc Phục Sự Cố Kỹ Thuật (Troubleshooting Matrices)

### Lỗi 1: Django `SynchronousOnlyOperation` trong Async Worker
- **Mô tả hiện tượng:** Khi chạy quy trình đa tác nhân LangGraph (được khởi chạy bất đồng bộ trong các luồng SSE), Django ORM báo lỗi `django.core.exceptions.SynchronousOnlyOperation: You cannot call this from an async context - use a thread or sync_to_async.`
- **Nguyên nhân:** Django ORM được thiết kế đồng bộ (synchronous). Khi gọi các phương thức truy vấn như `.filter()`, `.get()`, `.create()` hoặc truy xuất thuộc tính liên kết ForeignKey từ bên trong một hàm `async def` của Agent, Django sẽ kích hoạt cơ chế bảo vệ để ngăn chặn việc nghẽn luồng bất đồng bộ.
- **Giải pháp xử lý:**
  1. Sử dụng thư viện `asgiref.sync.sync_to_async` để bọc các hàm tương tác cơ sở dữ liệu.
     ```python
     from asgiref.sync import sync_to_async

     # Định nghĩa hàm lấy địa điểm đồng bộ
     def _get_active_places(province_id):
         return list(DiaDiem.objects.filter(maTinhThanh_id=province_id, trangThai='active'))

     # Gọi bất đồng bộ trong Node của Agent
     active_places = await sync_to_async(_get_active_places)(province_id)
     ```
  2. Sử dụng `asyncio.to_thread` đối với các thao tác truy vấn đơn giản trong Python 3.9+:
     ```python
     import asyncio
     places = await asyncio.to_thread(list, DiaDiem.objects.filter(trangThai='active'))
     ```

### Lỗi 2: Overpass API Trả Về Lỗi `HTTP 429` (Rate Limit)
- **Mô tả hiện tượng:** Tiến trình quét dữ liệu của `scraper` bị gián đoạn và quăng ngoại lệ `ClientResponseError: 429 Too Many Requests` khi gọi tới máy chủ OpenStreetMap Overpass API để lấy thông tin các địa điểm du lịch.
- **Nguyên nhân:** Máy chủ Overpass API công cộng áp dụng chính sách giới hạn băng thông rất nghiêm khắc đối với IP gửi quá nhiều yêu cầu phức tạp hoặc tần suất dày đặc.
- **Giải pháp xử lý:**
  1. **Triển khai vòng xoay địa chỉ Failover (Failover Wheel):** Khai báo danh sách nhiều máy chủ Overpass thay thế (`OVERPASS_ENDPOINTS` trong `harvest_orchestrator.py`):
     - `https://overpass-api.de/api/interpreter` (Chính thức)
     - `https://overpass.kumi.systems/api/interpreter` (Dự phòng 1)
     - `https://lz4.overpass-api.de/api/interpreter` (Dự phòng 2)
  2. **Áp dụng trễ lũy tiến giảm tải (Backoff Delays):** Khi một endpoint trả về lỗi mạng hoặc HTTP 429, tiến trình sẽ không dừng lại ngay mà thực hiện chờ tăng dần trước khi thử lại:
     ```python
     # Thuật toán thử lại tăng thời gian chờ trong harvest_orchestrator.py
     for attempt in range(1, 4):
         try:
             # Thực hiện gọi API
             response = session.post(endpoint, data={"data": query}, timeout=60)
             response.raise_for_status()
             return response.json().get("elements", [])
         except requests.RequestException as exc:
             wait_seconds = attempt * 2  # Chờ 2s, 4s, rồi 6s
             print(f"Lỗi endpoint {endpoint}. Thử lại sau {wait_seconds} giây.")
             time.sleep(wait_seconds)
     ```
  3. **Chuyển sang Endpoint tiếp theo:** Nếu sau 3 lần thử lại tại một máy chủ vẫn thất bại, hệ thống tự động chuyển sang máy chủ tiếp theo trong danh sách cấu hình.

### Lỗi 3: Lỗi Quyền Ghi Thư Mục Mặc Định của ChromaDB (`/nonexistent`)
- **Mô tả hiện tượng:** Khi container `web` hoặc `scraper` khởi chạy ChromaDB cục bộ hoặc sử dụng thư viện nhúng để tính toán khoảng cách vector, hệ thống báo lỗi ghi thư mục không tồn tại hoặc không có quyền truy cập: `PermissionError: [Errno 13] Permission denied: '/nonexistent'`.
- **Nguyên nhân:** Thư viện HuggingFace (`transformers`, `sentence-transformers`) được ChromaDB gọi ngầm để tải và lưu trữ mô hình nhúng. Mặc định, thư viện này cố gắng truy cập thư mục Home của người dùng hiện hành (`~/.cache`). Tuy nhiên, trong Docker chạy dưới quyền user bảo mật không có thư mục Home (hoặc thư mục Home bị chỉ định nhầm về `/nonexistent`), tiến trình tải mô hình sẽ bị đổ vỡ do thiếu quyền ghi.
- **Giải pháp xử lý:**
  Thiết lập cưỡng bức các biến môi trường cấu hình bộ nhớ đệm ghi đè về thư mục lưu trữ có quyền ghi đầy đủ trong dự án (`vector_db_data/.cache`):
  1. Trong file `docker-compose.yml`, khai báo các biến môi trường cho cả `web`, `scraper` và `chroma`:
     ```yaml
     environment:
       HF_HOME: /app/vivu_backend/vector_db_data/.cache
       CHROMADB_DOWNLOAD_CACHE: /app/vivu_backend/vector_db_data/.cache
     ```
  2. Bổ sung đoạn mã hardening trong tệp mã nguồn Python khởi tạo Vector database (`vector_db.py`) để tự động override các biến môi trường này trước khi import thư viện ChromaDB:
     ```python
     import os
     from pathlib import Path

     def _ensure_embedding_cache_environment() -> Path:
         repo_root = Path(__file__).resolve().parents[3]
         default_cache_dir = repo_root / "vivu_backend" / "vector_db_data" / ".cache"
         cache_dir = Path(os.getenv("CHROMADB_DOWNLOAD_CACHE") or os.getenv("HF_HOME") or default_cache_dir)
         
         cache_dir.mkdir(parents=True, exist_ok=True)
         
         # Thiết lập ghi đè biến môi trường cưỡng bức
         os.environ["HF_HOME"] = str(cache_dir)
         os.environ["CHROMADB_DOWNLOAD_CACHE"] = str(cache_dir)
         os.environ.setdefault("XDG_CACHE_HOME", str(cache_dir))
         if not os.getenv("HOME") or os.getenv("HOME") == "/nonexistent":
             os.environ["HOME"] = str(cache_dir)
         return cache_dir
     ```
