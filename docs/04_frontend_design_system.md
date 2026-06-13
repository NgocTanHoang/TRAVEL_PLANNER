# Hệ Thống Giao Diện & Triết Lý Kính Mờ (Vi Vu AI Travel Planner)

Tài liệu này đặc tả thiết kế giao diện người dùng (UI/UX) của nền tảng Vi Vu được phát triển dựa trên các thông số kỹ thuật của không gian làm việc Stitch. Điểm nhấn trung tâm của triết lý thiết kế này là giao diện kính mờ (Glassmorphism), hệ thống phân lớp z-index cho lớp nền chuyển động và cơ chế bảo vệ giao diện responsive.

---

## 1. Triết Lý Thiết Kế Kính Mờ (Glassmorphism Concept)

Giao diện kính mờ mang lại cảm giác hiện đại, chiều sâu không gian hiển thị và sự mượt mà khi tương tác. Thiết kế này phân phối tính thẩm mỹ đồng đều qua ba khung nhìn (views) cốt lõi của ứng dụng.

### 1.1. Các Lớp CSS Kính Mờ Cốt Lõi
Hệ thống sử dụng các biến màu CSS động (`color-mix`) kết hợp bộ lọc làm mờ hậu cảnh (`backdrop-filter`) để tạo hiệu ứng xuyên thấu:
- **Lớp `.glass-panel`:**
  - *Thuộc tính:*
    - `background: color-mix(in srgb, var(--card-hex) 72%, transparent);` (Tạo độ trong suốt 72% pha trộn nền thẻ).
    - `border: 1px solid color-mix(in srgb, var(--border-hex) 80%, transparent);` (Đường viền kính siêu mảnh).
    - `backdrop-filter: blur(18px);` (Làm mờ hậu cảnh ở mức 18px).
- **Lớp `.surface-glass` & `.surface-glass-strong`:**
  - Lớp bề mặt kính tiêu chuẩn và nâng cao (lần lượt làm mờ `18px` và `24px`) tăng cường tính tương phản chữ trên nền hình ảnh/video động.

### 1.2. Ứng Dụng Trên 3 Giao Diện Chính

#### A. Landing Canvas (Màn Hình Trang Chủ)
- **Thiết kế:** Trang chủ hiển thị một phông nền không gian mở nghệ thuật, sử dụng hiệu ứng chuyển động vi tế (subtle micro-animations) và gradient hướng dọc từ tối sang sáng dần.
- **Tương tác kính:** Khối nội dung trung tâm nổi bật trên một bảng điều khiển kính mờ `.landing-console` có độ mờ hậu cảnh `blur(24px)`, viền bo nhẹ, tạo cảm giác như một thiết bị điều khiển du lịch tương lai lơ lửng trên nền video.

#### B. Search Console (Bảng Điều Khiển Tìm Kiếm)
- **Thiết kế:** Thanh tìm kiếm địa điểm và bộ lọc nâng cao được thiết kế dưới dạng thanh input trong suốt (`.aether-input`).
- **Cơ chế kính:** Khi người dùng chưa tương tác, thanh search chìm vào background với độ mờ nhẹ. Khi kích hoạt tiêu điểm (`:focus`), đường viền chuyển sang màu lục ngọc (`--primary-hex`) và bóng đổ lan tỏa mịn màng, làm nổi bật trường nhập liệu lên trên các thành phần danh sách địa điểm xung quanh.

#### C. Travel Plan Wizard (Trình Lập Kế Hoạch 4 Bước)
- **Thiết kế:** Tiến trình wizard dẫn dắt người dùng qua 4 bước: (1) Điểm đến, (2) Sở thích cá nhân, (3) Ngân sách chi tiêu, và (4) Xem trước lịch trình tối ưu.
- **Cơ chế kính:** Từng bước của wizard được đặt gọn gàng trong các thẻ kính mờ nhẹ (`.theme-surface`), tách biệt không gian điền thông tin với phông nền động phía sau, giúp du khách tập trung cao độ vào hành trình khai báo thông tin mà không bị xao nhãng thị giác.

---

## 2. Đặc Tả Kỹ Thuật Hero Section & Navigation Bar

Nhằm duy trì tính đồng nhất hiển thị và ngăn chặn lỗi vỡ khung hình trên các thiết bị di động có màn hình nhỏ, hệ thống áp dụng các đặc tả xếp chồng lớp (stacking order) và neo dòng chữ chặt chẽ.

### 2.1. Quản Lý Độ Sâu Xếp Chồng (Z-Index Stacking Layers)
Khu vực Hero của màn hình chính được chia tách làm 3 lớp độ sâu khác nhau thông qua thuộc tính `z-index` để tạo chiều sâu thị giác (parallax 3D effect):

```text
+-------------------------------------------------------+
|  Lớp 3: Nội dung văn bản & Form nhập liệu (z-20)       |
|                                                       |
|   +-----------------------------------------------+   |
|   |  Lớp 2: Bộ lọc tối màu & Blur phủ (z-10)      |   |
|   |                                               |   |
|   |   +---------------------------------------+   |   |
|   |   |  Lớp 1: Video nền động (z-0)          |   |   |
|   |   |                                       |   |   |
|   |   +---------------------------------------+   |   |
|   +-----------------------------------------------+   |
+-------------------------------------------------------+
```

1. **Lớp Nền Video (`z-0` / `z-index: 0`):**
   - *Thành phần:* Thẻ `<video id="hero-video-layer">` tự động chạy vòng lặp, tắt âm thanh, phủ kín màn hình (`object-cover w-full h-full absolute`).
   - *Mục tiêu:* Tạo bối cảnh thiên nhiên di chuyển sống động bên dưới.
2. **Lớp Mặt Nạ Lọc (`z-10` / `z-index: 10`):**
   - *Thành phần:* Thẻ `div` mang định danh `#hero-video-mask` và `#hero-video-glow`.
   - *Mục tiêu:* Phủ một dải màu gradient từ đen mờ (chứa độ đục `60%`) đến tối sâu (`#0A0F1D`) kết hợp bộ lọc làm dịu hình ảnh `backdrop-blur-[2px]`. Lớp này đóng vai trò giảm độ tương phản của video gốc, ngăn cản các khung hình sáng của video làm mờ hoặc lóa các ký tự chữ màu trắng đặt phía trên.
3. **Lớp Nội Dung & Tương Tác (`z-20` / `z-index: 20`):**
   - *Thành phần:* Thẻ chứa nội dung tiêu đề chính (`h1`), lời kêu gọi hành động (`landing-hero-copy`), bảng nhập dữ liệu thô và thanh điều hướng.
   - *Mục tiêu:* Đảm bảo toàn bộ chữ viết, các nút bấm hoạt động chính xác, nhận diện sự kiện rê chuột (hover) và nhấp chuột (click) một cách tuyệt đối, không bị chìm bên dưới các lớp lọc.

### 2.2. Quy Tắc Khóa Dòng Chữ Trên Bảng Điều Hướng Float (Float Navigation Panel)
Bảng điều hướng dạng nổi (floating navigation panel) co giãn linh hoạt theo kích thước màn hình. Để bảo vệ cấu trúc thẩm mỹ, hệ thống áp dụng lớp thuộc tính CSS ngăn chặn ngắt dòng tự động:

- **Đặc tả áp dụng:** Các liên kết chuyển trang (`Trang chủ`, `Khám phá`, `Hành trình`, `Trải nghiệm`) được gắn lớp class `whitespace-nowrap`.
- **Ý nghĩa kỹ thuật:**
  - Ngăn chặn triệt để hiện tượng ngắt dòng tự động (word wrapping) làm dòng chữ bị bẻ đôi thành hai dòng khi chiều rộng của màn hình bị thu hẹp đột ngột (ví dụ trên các dòng điện thoại iPhone SE hoặc khi xoay dọc màn hình máy tính bảng).
  - Tránh tình trạng các nút điều hướng bị đè đè chồng chéo lên nhau hoặc đẩy vỡ chiều cao của thanh điều hướng `.nav-shell`, bảo vệ cấu trúc tỷ lệ vàng của thanh thực đơn nổi được bo góc tròn `.rounded-full`.
  - Thay vì ngắt dòng gây mất thẩm mỹ, thanh điều hướng nổi sẽ tự động kích hoạt thanh cuộn ngang ẩn mịn màng hoặc chuyển đổi sang cấu hình menu rút gọn (Drawer menu) trên thiết bị di động cực nhỏ.
