# Mô Hình Dữ Liệu & Hạ Tầng Vector Store (Vi Vu AI Travel Planner)

Tài liệu này cung cấp chi tiết kỹ thuật về thiết kế cơ sở dữ liệu quan hệ PostgreSQL (thông qua Django ORM), đặc tả chi tiết 22 trường thông tin của bảng `DIADIEM` cùng các chỉ mục tối ưu hiệu năng, cấu trúc lưu trữ và vận hành của cơ sở dữ liệu vector ChromaDB.

---

## 1. Thiết Kế Cơ Sở Dữ Liệu Quan Hệ (Relational Database Schema)

Hệ thống lưu trữ cốt lõi sử dụng PostgreSQL làm nơi chứa thông tin chính thức của các địa điểm du lịch, tỉnh thành, lịch trình và tài khoản người dùng.

### 1.1. Bảng Địa Điểm (`DIADIEM`) - Đặc Tả 22 Trường
Mỗi địa điểm trong hệ thống được định nghĩa qua mô hình `DiaDiem` ánh xạ vào bảng vật lý `DIADIEM` với 22 trường dữ liệu như sau:

| STT | Tên Trường (Field) | Kiểu Dữ Liệu (Type) | Ràng Buộc (Constraints) | Mô Tả Chức Năng |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `maDiaDiem` | AutoField | Primary Key | Khóa chính tự tăng của địa điểm. |
| 2 | `tenDiaDiem` | CharField(255) | db_index=True | Tên hiển thị của địa điểm du lịch. |
| 3 | `moTa` | TextField | Blank=True | Mô tả chi tiết về lịch sử, đặc điểm của địa điểm. |
| 4 | `diaChi` | CharField(500) | Blank=True | Địa chỉ vật lý đầy đủ để hiển thị lên bản đồ. |
| 5 | `maTinhThanh` | ForeignKey | ON DELETE PROTECT | Khóa ngoại tham chiếu đến bảng `TINHTHANH`. |
| 6 | `loaiDiaDiem` | CharField(50) | Choices | Phân loại: `dia_danh`, `nha_hang`, `khach_san`, `giai_tri`, `mua_sam`, `khac`. |
| 7 | `viDo` | FloatField | Null=True, Blank=True | Vĩ độ tọa độ địa lý GPS (Y). |
| 8 | `kinhDo` | FloatField | Null=True, Blank=True | Kinh độ tọa độ địa lý GPS (X). |
| 9 | `giaVe` | FloatField | Null=True, Blank=True | Giá vé vào cổng mặc định (VND). |
| 10 | `gioMoCua` | CharField(50) | Blank=True | Khung giờ bắt đầu mở cửa đón khách (HH:MM:SS). |
| 11 | `gioDongCua` | CharField(50) | Blank=True | Giờ đóng cửa ngừng hoạt động (HH:MM:SS). |
| 12 | `dienThoai` | CharField(20) | Blank=True | Số điện thoại liên hệ hỗ trợ hoặc đặt chỗ. |
| 13 | `website` | URLField | Blank=True | Liên kết trang web chính thức của địa điểm. |
| 14 | `danhGiaTrungBinh` | FloatField | Default=0.0, 0.0 -> 5.0 | Điểm đánh giá trung bình từ cộng đồng. |
| 15 | `soLuotDanhGia` | IntegerField | Default=0 | Tổng số lượt khách hàng gửi đánh giá. |
| 16 | `soLuotXem` | IntegerField | Default=0 | Số lần trang chi tiết địa điểm được nhấp xem. |
| 17 | `maNguoiTao` | ForeignKey | ON DELETE SET NULL | Người dùng đóng góp/tạo địa điểm này. |
| 18 | `ngayTao` | DateTimeField | Auto_now_add=True | Thời điểm địa điểm được khởi tạo trên hệ thống. |
| 19 | `lanCapNhatCuoi` | DateTimeField | Auto_now=True | Thời điểm cập nhật thông tin gần nhất. |
| 20 | `trangThai` | CharField(20) | Choices, Default='active' | Trạng thái kiểm duyệt: `active`, `inactive`, `pending`. |
| 21 | `dacDiem` | TextField | Blank=True, JSON | Lưu trữ Metadata cào từ bên ngoài (OSM tags, detail_url). |
| 22 | `tienNghi` | TextField | Blank=True, JSON | Mảng các tiện ích dịch vụ đi kèm của địa điểm. |

### 1.2. Hệ Thống Chỉ Mục (Indexes) & Ý Nghĩa Thiết Kế
Nhằm nâng cao hiệu suất truy vấn trong môi trường sản xuất có lưu lượng truy cập cao, bảng `DIADIEM` được trang bị 4 chỉ mục chiến lược:

- **`idx_diadiem_search_core` (Composite Index trên `maTinhThanh + loaiDiaDiem + trangThai`):**
  - *Mục tiêu:* Đây là chỉ mục phức hợp quan trọng nhất. Khi người dùng tìm kiếm địa điểm, bộ máy AI và RAG luôn lọc dữ liệu theo tỉnh thành (`maTinhThanh`), phân loại hạng mục (`loaiDiaDiem`) và yêu cầu bản ghi phải được kích hoạt (`trangThai = 'active'`). Chỉ mục này giúp loại bỏ hoàn toàn hành vi Full Table Scan (quét toàn bộ bảng), giảm thiểu tối đa tài nguyên I/O của PostgreSQL.
- **`idx_diadiem_province_status` (Composite Index trên `maTinhThanh + trangThai`):**
  - *Mục tiêu:* Tối ưu các câu lệnh thống kê số lượng địa điểm active của từng tỉnh thành hoặc phục vụ cho các tiến trình đồng bộ dữ liệu chênh lệch (delta sync).
- **`idx_diadiem_rating_desc` (Single Index trên `-danhGiaTrungBinh`):**
  - *Mục tiêu:* Tối ưu hóa việc sắp xếp các địa điểm nổi bật nhất lên đầu tiên khi người dùng yêu cầu hiển thị danh sách địa danh có rating cao nhất.
- **`idx_diadiem_status` (Single Index trên `trangThai`):**
  - *Mục tiêu:* Phục vụ cho trang quản trị Admin khi kiểm duyệt các địa điểm đang ở trạng thái `pending` hoặc `inactive`.

---

## 2. Cơ Sở Dữ Liệu Vector (Vector Store Infrastructure)

ChromaDB được sử dụng làm cơ sở dữ liệu vector phục vụ việc tìm kiếm ngữ nghĩa (Semantic Search) và cung cấp tri thức nền cho chặng gợi ý của `ActivitiesAgent` (RAG).

### 2.1. Cấu Trúc Lưu Trữ Trong `vector_db_data/`
Trong môi trường lưu trữ, thư mục `vector_db_data/` chứa cấu trúc vật lý của ChromaDB:
- `chroma.sqlite3`: Cơ sở dữ liệu SQLite đóng vai trò lưu trữ siêu dữ liệu (metadata), ánh xạ id và cấu hình các collection của ChromaDB.
- Thư mục UUID chứa các file nhị phân của chỉ mục HNSW (Hierarchical Navigable Small World) biểu diễn các vector nhúng (embeddings).
- Thư mục `.cache/`: Lưu trữ tạm thời các thư viện mô hình học máy (như sentence-transformers) được tải về từ HuggingFace Hub, tránh tải lại mỗi lần khởi động container.

### 2.2. Tiến Trình Đồng Bộ Hóa Dữ Liệu Chênh Lệch (Delta Sync Pipeline)
Dữ liệu từ PostgreSQL được đồng bộ sang ChromaDB theo dạng chênh lệch (delta) thông qua tập lệnh `scripts/sync_to_vector_db.py`. Tiến trình hoạt động như sau:

```mermaid
sequenceDiagram
    participant DB as PostgreSQL Store
    participant Sync as Delta Sync Engine
    participant Vector as ChromaDB Collection
    
    Sync->>DB: Lấy danh sách maDiaDiem của tất cả bản ghi có trangThai = 'active'
    Sync->>Vector: Lấy toàn bộ place_id hiện có trong vietnam_places
    Sync->>Sync: So sánh tìm danh sách maDiaDiem bị thiếu (missing_detected)
    alt Có địa điểm chưa đồng bộ
        Sync->>DB: Lấy thông tin chi tiết các maDiaDiem thiếu theo từng Batch (100)
        Sync->>Sync: Chuẩn hóa xây dựng Document & Metadata
        Sync->>Vector: Gọi client.upsert() đẩy vector và metadata lên ChromaDB
    else Đã đồng bộ đầy đủ
        Sync->>Sync: Bỏ qua tiến trình nạp
    end
```

1. **Truy vấn ID hiện hữu:** Hệ thống truy vấn tập hợp ID hoạt động (`maDiaDiem`) từ PostgreSQL và danh sách `place_id` hiện có trong collection `vietnam_places` của ChromaDB.
2. **Xác định Delta:** Lọc ra danh sách ID có trong PostgreSQL nhưng chưa xuất hiện trong ChromaDB (`missing_detected`).
3. **Phân trang nạp dữ liệu (Chunking):** Với mỗi Batch (mặc định 100 bản ghi), hệ thống nạp thông tin chi tiết của địa điểm từ PostgreSQL lên bộ nhớ.
4. **Xây dựng Tài liệu Tìm kiếm (Document Text):** Cấu trúc văn bản nhúng được ghép từ các trường thông tin:
   `Tên: {tenDiaDiem}. Tỉnh thành: {tenTinhThanh}. Khu vực: {tenTinhThanh}. Loại: {loaiDiaDiem}. Địa chỉ: {diaAddress}. Mô tả: {moTa}`
5. **Gói Metadata:** Đóng gói kèm các thông tin bộ lọc số học (`price`, `rating`, `latitude`, `longitude`, `place_id`) để phục vụ lọc cứng (Hard Filter) tại ChromaDB khi truy vấn.
6. **Thực thi Upsert:** Đẩy dữ liệu qua HTTP client hoặc persistent client vào ChromaDB.

### 2.3. Quy Trình Tạo Embeddings & Tìm Kiếm Ngữ Nghĩa
- **Mô hình nhúng (Embedding Model):** Hệ thống mặc định sử dụng mô hình nhúng nhẹ và tối ưu cho CPU chạy cục bộ (như `all-MiniLM-L6-v2` thông qua cấu hình mặc định của ChromaDB) hoặc sử dụng API nhúng chuyên dụng của OpenAI (`text-embedding-3-small`) tùy thuộc vào cài đặt môi trường.
- **Thuật toán tìm kiếm:** ChromaDB tính toán khoảng cách cosine giữa vector truy vấn và vector các địa điểm du lịch bằng không gian metric cosine (`"hnsw:space": "cosine"`). Giá trị tương đồng ngữ nghĩa (Similarity Score) được tính bằng công thức:
  $$\text{Similarity Score} = 1 - \text{Cosine Distance}$$
- **Bộ lọc thông tin:** Khi tìm kiếm, tham số lọc thành phố (`city_filter`) được truyền vào dưới dạng metadata query: `{"city": {"$eq": normalized_city}}`. Hệ thống được thiết kế để trả về danh sách rỗng thay vì kết quả tìm kiếm không có bộ lọc để ngăn chặn hiện tượng gợi ý nhầm địa điểm của tỉnh thành khác.
