# Kiến Trúc Hệ Thống & Multi-Agent Workflow (Vi Vu AI Travel Planner)

Tài liệu này chi tiết hóa cấu trúc hệ thống đa tác nhân (Multi-Agent Mesh) sử dụng LangGraph, mô tả chi tiết sơ đồ trạng thái dùng chung `TravelPlanningState` trong `agents/state.py`, hoạt động chi tiết của 7 Agent chuyên trách và luồng truyền phát dữ liệu phi tuần tự thông qua Server-Sent Events (SSE).

---

## 1. Trạng Thái Dùng Chung: `TravelPlanningState`

Hệ thống hoạt động dựa trên cơ chế chia sẻ trạng thái tập trung thông qua lớp `TravelPlanningState` kế thừa từ `TypedDict` (`total=False`), cho phép các Agent đọc dữ liệu từ các bước trước và cập nhật kết quả xử lý của mình.

### 1.1. Tham số Đầu vào của Người dùng (User Input)
- `origin` (Optional[str]): Điểm xuất phát của hành trình (ví dụ: "Hà Nội").
- `destination` (Optional[str]): Điểm đến du lịch (ví dụ: "Đà Nẵng").
- `start_date` (Optional[str]): Ngày khởi hành hành trình theo định dạng `YYYY-MM-DD`.
- `days` (Optional[int]): Số ngày tham quan thực tế (tối thiểu là 1).
- `travelers` (Optional[int]): Số lượng thành viên tham gia hành trình (tối thiểu là 1).
- `travel_style` (Optional[str]): Phong cách du lịch (ví dụ: "budget", "standard", "luxury", "romantic", "gastronomy").
- `rooms` (Optional[int]): Số lượng phòng khách sạn cần đặt.
- `interests` (Optional[List[str]]): Danh sách sở thích của du khách (ví dụ: ["ẩm thực", "văn hóa", "thiên nhiên"]).
- `max_budget` (Optional[float]): Ngân sách tối đa mà khách hàng mong muốn chi trả (VNĐ).

### 1.2. Kết quả Đầu ra của Các Agent (Agent Outputs)
- **TransportAgent:**
  - `transport` (Optional[Dict[str, Any]]): Chi tiết phương tiện di chuyển nội thành/liên tỉnh.
  - `transport_cost` (Optional[float]): Tổng chi phí di chuyển (VNĐ).
- **FlightAgent:**
  - `flight` (Optional[Dict[str, Any]]): Thông tin chuyến bay khứ hồi (mã hiệu, hãng bay, giờ bay).
  - `departure_date` (Optional[str]): Ngày cất cánh đi.
  - `return_date` (Optional[str]): Ngày hạ cánh về.
- **AccommodationAgent:**
  - `hotels` (Optional[List[Dict[str, Any]]]): Danh sách các khách sạn đề xuất xung quanh điểm đến.
  - `selected_hotel` (Optional[Dict[str, Any]]): Khách sạn cụ thể được lựa chọn cuối cùng.
  - `accommodation_cost` (Optional[float]): Tổng chi phí lưu trú thực tế.
  - `check_in` (Optional[str]): Ngày nhận phòng (format `YYYY-MM-DD`).
  - `check_out` (Optional[str]): Ngày trả phòng (format `YYYY-MM-DD`).
  - `nights` (Optional[int]): Số đêm lưu trú tại khách sạn.
- **ActivitiesAgent (RAG):**
  - `activities` (Optional[List[Dict[str, Any]]]): Danh sách địa điểm vui chơi, tham quan văn hóa, danh lam thắng cảnh.
  - `restaurants` (Optional[List[Dict[str, Any]]]): Danh sách nhà hàng, quán ăn đặc sản địa phương.
  - `activities_cost` (Optional[float]): Chi phí vé vào cổng ước tính của các điểm tham quan.
  - `dining_cost` (Optional[float]): Tổng chi phí ăn uống ước tính cho cả đoàn.
  - `dining_breakdown` (Optional[Dict[str, Any]]): Phân rã chi phí ăn uống theo bữa/ngày.
- **BudgetAgent:**
  - `budget` (Optional[Dict[str, Any]]): Báo cáo ngân sách tổng hợp (bao gồm quỹ dự phòng phát sinh).
  - `budget_allocation` (Optional[Dict[str, Any]]): Phân tích phân bổ ngân sách theo phần trăm (%) và tính hợp lý.
- **PlanningAgent:**
  - `itinerary` (Optional[Dict[str, Any]]): Cấu trúc lịch trình thô do AI sinh ra.
  - `itinerary_json` (Optional[Dict[str, Any]]): Lịch trình tối ưu hóa và xuất bản thành cấu trúc JSON chuẩn `FullTravelPlanOutput`.

### 1.3. Siêu Dữ liệu & Quản lý Lỗi (Metadata & Errors)
- Siêu dữ liệu luồng công việc: `status` (trạng thái), `error` (thông báo lỗi chung), `plan_ready` (sẵn sàng xuất bản), `current_step` (bước hiện tại), `completed_steps` (bước đã hoàn thành), `thread_id` (mã luồng SSE), `analytics_request_id` (mã phân tích hệ thống), `workflow_started_at` (thời gian khởi động), `workflow_duration_ms` (thời gian thực thi), `llm_token_usage` (lượng token tiêu thụ), `server_flags`, `map_completion_status`, `activities_payload_valid`.
- Các trường bắt lỗi cụ thể từng chặng: `transport_error`, `flight_error`, `accommodation_error`, `activities_error`, `budget_error`, `planning_error`.

---

## 2. Chi Tiết Hoạt Động của 7 Agent Chuyên Trách

Hệ thống điều phối xử lý theo mô hình lưới (Mesh Network) nơi mỗi Agent xử lý một nghiệp vụ độc lập, chia sẻ và thừa kế trạng thái của nhau.

```mermaid
graph TD
    Orchestrator[OrchestratorAgent] --> Transport[TransportAgent]
    Transport --> Flight[FlightAgent]
    Flight --> Accommodation[AccommodationAgent]
    Accommodation --> Activities[ActivitiesAgent RAG]
    Activities --> Budget[BudgetAgent]
    Budget --> Planning[PlanningAgent]
    Planning --> Output[Lịch Trình Hoàn Chỉnh]
```

### 2.1. OrchestratorAgent (Tác nhân Điều phối)
- **Đầu vào (Inputs):** Trạng thái thô do người dùng nhập từ giao diện frontend gửi qua API request.
- **Nhiệm vụ & Nghiệp vụ xử lý:**
  - Khởi tạo cấu trúc `TravelPlanningState` mặc định và thiết lập các biến môi trường cấu hình liên quan.
  - Phân tích cú pháp các tham số để đảm bảo tính hợp lệ (ví dụ: ngày đi không được trước ngày hiện tại, số lượng ngày hoặc người phải lớn hơn 0).
  - Điều phối và chuyển tiếp các node xử lý của LangGraph theo đúng cấu hình tuần tự hoặc song song.
  - Xử lý cơ chế dự phòng (fallback) khi một Agent nhánh xảy ra lỗi (PanicException) nhằm bảo vệ tính toàn vẹn của ứng dụng, không để crash hệ thống chính.
- **Đầu ra (Outputs):** Bản cập nhật trạng thái khởi tạo, sẵn sàng để truyền vào `TransportAgent`.

### 2.2. TransportAgent (Tác nhân Vận chuyển)
- **Đầu vào (Inputs):** Điểm xuất phát (`origin`), điểm đến (`destination`), ngày đi, số người (`travelers`).
- **Nhiệm vụ & Nghiệp vụ xử lý:**
  - Đánh giá khoảng cách địa lý và đặc điểm hạ tầng giao thông giữa điểm đi và điểm đến.
  - Sử dụng VietMap API hoặc OpenRouteService để đo khoảng cách thực tế giữa hai tỉnh thành.
  - Quyết định phương thức vận chuyển phù hợp: hàng không (nếu khoảng cách xa > 350km hoặc có chặng bay thẳng) hoặc đường bộ (xe khách, tàu hỏa, ô tô du lịch).
  - Tính toán chi phí đi lại liên tỉnh sơ bộ dựa trên định mức hành khách.
- **Đầu ra (Outputs):** Đối tượng `transport` (chứa loại phương tiện đề xuất, nhà xe/nhà tàu, thời gian di chuyển dự kiến) và giá trị `transport_cost`.

### 2.3. FlightAgent (Tác nhân Hàng không)
- **Đầu vào (Inputs):** Khoảng cách chặng đi, ngày bay (`departure_date`), ngày về (`return_date`), số lượng hành khách (`travelers`).
- **Nhiệm vụ & Nghiệp vụ xử lý:**
  - Tự động bỏ qua nếu chặng đi ngắn hoặc không phù hợp để di chuyển bằng máy bay.
  - Kết nối với FlightAPI.io hoặc Amadeus API để truy vấn giá vé máy bay thời gian thực từ các hãng hàng không nội địa (Vietnam Airlines, Vietjet Air, Bamboo Airways).
  - Tự động lựa chọn khung giờ bay hợp lý nhất (ưu tiên giờ bay ban ngày đối với chặng đi, và chiều tối đối với chặng về để tối ưu thời gian lưu trú).
- **Đầu ra (Outputs):** Đối tượng `flight` (chứa danh sách hãng bay, mã chuyến bay, giờ bay cụ thể, giá vé khứ hồi của cả đoàn) cập nhật trực tiếp vào trạng thái dùng chung.

### 2.4. AccommodationAgent (Tác nhân Lưu trú)
- **Đầu vào (Inputs):** Điểm đến (`destination`), số đêm lưu trú (`nights`), ngày nhận phòng (`check_in`), ngày trả phòng (`check_out`), số lượng phòng (`rooms`), phong cách du lịch (`travel_style`).
- **Nhiệm vụ & Nghiệp vụ xử lý:**
  - Lọc dữ liệu khách sạn tương ứng với phong cách du lịch mong muốn (Ví dụ: phong cách "budget" ưu tiên nhà nghỉ/homestay < 500.000 VNĐ/đêm; phong cách "luxury" ưu tiên resort/khách sạn 5 sao > 3.000.000 VNĐ/đêm).
  - Gọi SerpAPI hoặc truy vấn kho dữ liệu khách sạn lưu trữ trong hệ thống PostgreSQL.
  - Xếp hạng và trích xuất danh sách khách sạn tối ưu, tự động chọn khách sạn phù hợp nhất để gán vào `selected_hotel`.
  - Tính tổng chi phí lưu trú bằng cách nhân số lượng phòng, số đêm và đơn giá thực tế.
- **Đầu ra (Outputs):** Ghi đè danh sách `hotels`, cấu trúc `selected_hotel` đã chọn và tổng tiền `accommodation_cost`.

### 2.5. ActivitiesAgent (Tác nhân Hoạt động RAG)
- **Đầu vào (Inputs):** Điểm đến (`destination`), sở thích (`interests`), số ngày du lịch (`days`), phong cách sống (`travel_style`).
- **Nhiệm vụ & Nghiệp vụ xử lý:**
  - Thực hiện tìm kiếm ngữ nghĩa (Semantic Search) bằng cách chuyển đổi sở thích và phong cách của người dùng thành vector biểu diễn.
  - Gọi tới Vector Database Agent kết nối trực tiếp với ChromaDB (collection `vietnam_places`), lọc theo điều kiện thành phố (`city_filter`) và trạng thái hoạt động (`trangThai = 'active'`).
  - Phân loại danh mục địa điểm: chia tách riêng biệt giữa điểm vui chơi giải trí/danh lam thắng cảnh (`activities`) và địa điểm ăn uống/đặc sản địa phương (`restaurants`).
  - Ước tính chi phí vé tham quan và chi phí bữa ăn tiêu chuẩn dựa trên mức chi tiêu trung bình của phong cách du lịch đó.
- **Đầu ra (Outputs):** Danh sách địa điểm vui chơi (`activities`), danh sách ăn uống (`restaurants`), `activities_cost` và `dining_cost`.

### 2.6. BudgetAgent (Tác nhân Ngân sách)
- **Đầu vào (Inputs):** Chi phí thành phần: `transport_cost`, `accommodation_cost`, `activities_cost`, `dining_cost`, số ngày (`days`), số người (`travelers`), phong cách du lịch (`travel_style`).
- **Nhiệm vụ & Nghiệp vụ xử lý:**
  - Tổng hợp toàn bộ chi phí thực tế thu được từ các bước trước.
  - Thực hiện kiểm tra lỗi chia cho 0 (ZeroDivisionError safety):
    - Đảm bảo tham số số người (`travelers`) và số ngày (`days`) luôn lớn hơn hoặc bằng 1 trước khi tiến hành tính toán.
    - Công thức tính toán an toàn:
      $$\text{per\_person\_total} = \frac{\text{total\_vnd}}{\max(1, \text{travelers})}$$
      $$\text{per\_person\_per\_day} = \frac{\text{per\_person\_total}}{\max(1, \text{days})}$$
  - Trích lập tự động quỹ dự phòng khẩn cấp phát sinh (`emergency_buffer`) tương đương 10% - 15% tổng chi phí của chuyến đi.
  - Tính tỷ lệ phần trăm phân bổ cho từng hạng mục để cảnh báo nếu chi phí lưu trú hoặc vận chuyển vượt quá ngưỡng an toàn khuyến nghị.
- **Đầu ra (Outputs):** Đối tượng `budget` chi tiết, `budget_allocation` phân tích tỷ lệ và đề xuất cân đối tài chính.

### 2.7. PlanningAgent (Tác nhân Lập Kế hoạch)
- **Đầu vào (Inputs):** Toàn bộ dữ liệu điểm du lịch, khách sạn đã chọn, thông tin ăn uống từ các Agent trước đó.
- **Nhiệm vụ & Nghiệp vụ xử lý:**
  - Tổ chức và phân chia các địa điểm tham quan du lịch vào từng ngày cụ thể một cách khoa học.
  - Áp dụng thuật toán phân cụm không gian K-Means dựa trên vĩ độ/kinh độ (`viDo`, `kinhDo`) của các điểm tham quan để nhóm những điểm gần nhau vào cùng một ngày du lịch.
  - Sử dụng thuật toán tối ưu hóa đường đi 2-Opt (giải quyết bài toán Người đi giao hàng - TSP) nhằm tìm thứ tự di chuyển tối ưu nhất trong ngày, loại bỏ hoàn toàn hiện tượng đi zigzag chéo nhau, tiết kiệm thời gian di chuyển cho du khách.
  - Kết hợp thông tin khách sạn nhận/trả phòng, xây dựng checklist hành lý cá nhân hóa và các gợi ý thời tiết/mẹo ban địa của từng địa điểm.
- **Đầu ra (Outputs):** Xuất cấu trúc dữ liệu JSON tối chuẩn theo khuôn mẫu của `FullTravelPlanOutput`.

---

## 3. Luồng Truyền Phát Sự Kiện Bất Đồng Bộ Qua SSE

Hệ thống cung cấp trải nghiệm AI phản hồi tức thì bằng cách truyền tải kết quả xử lý của các tác nhân về phía client theo thời gian thực sử dụng Server-Sent Events (SSE).

### 3.1. Quy trình Khởi động Luồng (Initialization)
1. Giao diện Frontend gửi một HTTP POST request đến endpoint `/api/v1/travel-plans/`.
2. Hệ thống kiểm tra xác thực thông qua middleware, tự động tạo ra một `thread_id` duy nhất làm định danh luồng làm việc.
3. APIView gọi hàm `initialize_run` để đăng ký tiến trình xử lý mới vào bộ nhớ đệm cache hoặc Redis.
4. Một luồng chạy ngầm bất đồng bộ (`threading.Thread` hoặc `asyncio.Task`) được kích hoạt thông qua hàm `_execute_travel_plan_run` để chạy lưới tác nhân LangGraph mà không block luồng xử lý HTTP chính.

### 3.2. Cấu trúc HTTP Response của SSE
Hệ thống trả ngay phản hồi dạng streaming với các cấu trúc headers đặc tả:
- `Content-Type: text/event-stream; charset=utf-8`
- `Cache-Control: no-cache` (Ngăn chặn các trình duyệt hoặc proxy lưu đệm phản hồi).
- `X-Accel-Buffering: no` (Vô hiệu hóa bộ đệm trung gian trên Nginx, đảm bảo dữ liệu được đẩy thẳng tới máy người dùng ngay khi được sinh ra).

### 3.3. Định dạng Bản tin Sự kiện (SSE Event Stream Format)
Các sự kiện được truyền phát dưới dạng text trơn tuân thủ chuẩn SSE. Mỗi bản tin gồm các dòng bắt đầu bằng `event:` và `data:`, phân tách nhau bằng ký tự xuống dòng kép `\n\n`.

Ví dụ luồng sự kiện truyền tải thực tế:
```text
event: node_started
data: {"step": "TransportAgent", "message": "Đang tính toán khoảng cách địa lý và phương tiện di chuyển..."}

event: node_completed
data: {"step": "TransportAgent", "cost": 1500000, "duration": "4h 30m"}

event: node_started
data: {"step": "ActivitiesAgent", "message": "Đang tìm kiếm các điểm tham quan phù hợp bằng ChromaDB RAG..."}

event: node_completed
data: {"step": "ActivitiesAgent", "activities_count": 8, "restaurants_count": 6}

event: done
data: {"status": "success", "saved_itinerary_id": 421}
```

### 3.4. Cơ chế Kết nối lại và Failover (Reconnection)
- Nếu kết nối mạng giữa Client và Server bị ngắt quãng giữa chừng, Client có thể chủ động phục hồi lại luồng lắng nghe sự kiện bằng cách gửi một HTTP GET request đến endpoint `/api/v1/travel-plans/stream/<thread_id>/`.
- Hệ thống sẽ tìm lại trạng thái lưu trữ của luồng xử lý trong cache/Redis thông qua `thread_id`, khôi phục lại dòng sự kiện và đẩy tiếp các cập nhật còn lại tới người dùng một cách liền mạch.
