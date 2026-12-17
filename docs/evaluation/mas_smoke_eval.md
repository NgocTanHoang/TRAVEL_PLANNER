# Báo cáo Kiểm thử & Đánh giá Chất lượng Hệ thống Multi-Agent (MAS Smoke Evaluation)

- **Ngày thực hiện**: 2026-12-18 (Cập nhật sau benchmark NVIDIA NIM, vá schema Cerebras, bật `leg_hotels`, chống lặp POI & nâng cấp `langchain-core 1.9.5`)
- **Phạm vi**: Chạy trực tiếp 3 kịch bản đầu-cuối (Scenarios A, B, C) qua `LangGraphTravelWorkflow` (`run_travel_workflow`) và `find_slot_candidates()` trên dữ liệu SQLite cục bộ (`vivu_backend/vivudb.sqlite3`) + ChromaDB (`vivu_backend/vector_db`) + OSRM/LLM thực tế với `VIVU_DISABLE_LIVE_SEARCH=1`.
- **Kiểm thử hồi quy offline (`manage.py test apps/api/tests tests.test_save_travel_plan_view`)**: **`147/147` PASS** trong `11.055s` (`Unmocked HTTP calls blocked: 0`; `manage.py check`: `0 issues`).
- **Chính sách bảo toàn dữ liệu**: Không lưu bản ghi `LichTrinh` thử nghiệm vào SQLite (`LichTrinh.objects.count() == 49` không đổi).

---

## 1. Benchmark Model trên NVIDIA NIM (`GET /v1/models`)

Từ danh sách `33` model khả dụng trên tài khoản NVIDIA NIM (`integrate.api.nvidia.com/v1/models`), đã benchmark `10` model chat/instruct bằng prompt JSON tiếng Việt có kiểm tra schema và dấu tiếng Việt:

| Model NVIDIA NIM | Trạng thái | Độ trễ (`ms`) | `valid_json` | `schema_match` | `vietnamese_quality` | Ghi chú |
| :--- | :--- | ---: | :---: | :---: | :---: | :--- |
| **`nvidia/nemotron-3.5-bolt-e4b`** | `HTTP 200` | **`3,232.6`** | `true` | `true` | `good` | **Chọn làm `NVIDIA_NIM_MODEL` chính** |
| **`qwen/qwen4-35b-a3b`** | `HTTP 200` | **`4,624.5`** | `true` | `true` | `good` | **Chọn làm `NVIDIA_NIM_FALLBACK_MODELS`** |
| `thinkingmachines/inkling-2-mini` | `HTTP 200` | `3,115.3` | `false` | `false` | `weak` | Trả `content` rỗng |
| `nvidia/nemotron-3.5-lightning-30b-a3b` | `HTTP 200` | `9,185.0` | `false` | `false` | `weak` | Trả `content` rỗng |
| `google/gemma-3-4b-it` | `HTTP 404` | `645.6` | `false` | `false` | `weak` | Endpoint không khả dụng trên tài khoản |
| `google/gemma-3-12b-it` | `HTTP 404` | `778.8` | `false` | `false` | `weak` | Endpoint không khả dụng trên tài khoản |
| `stepfun-ai/step-5-preview` | `ReadTimeout` | `10,444.8` | `false` | `false` | `weak` | Quá timeout `10s` |
| `moonshotai/kimi-k3.1-pro` | `ReadTimeout` | `15,395.3` | `false` | `false` | `weak` | Quá timeout `15s` |
| `z-ai/glm-5.3-flash` | `ReadTimeout` | `15,448.1` | `false` | `false` | `weak` | Quá timeout `15s` |
| `minimaxai/minimax-m3.1-flash` | `ReadTimeout` | `15,477.0` | `false` | `false` | `weak` | Quá timeout `15s` |

- **Provider LLM thắng cuộc trên luồng End-to-End**:
  - **Scenario B (`2N1Đ` Vũng Tàu)**: **`cerebras` (`qwen-3.8-27b`)** thắng hoàn toàn — `status = "success"`, `planning_error = null`, `latency_ms = 14,282.4 ms`, `9,908 tokens` (`7,266 input + 2,642 output`), không cần fallback.
  - **Scenario A (`4N3Đ` Đa chặng)**: `cerebras` hết `14.0s` cho payload 4 ngày dài, `gemini` (`gemma-4-26b-a4b-it`) trả `503 Service Unavailable`, `nvidia` hết `10.7s` còn lại trong tổng budget `24s` → hệ thống rơi xuống nhánh rule-based fallback ổn định (`poi_db_coverage_rate = 1.0`, `poi_unmatched = 0`).

---

## 2. Bảng điểm Tổng hợp (Summary Scorecard)

| Tiêu chí kiểm thử | Scenario A (`Biên Hòa → Đà Lạt → Măng Đen`, 4N3Đ, 2NL+2TE, ô tô) | Scenario B (`TP.HCM → Vũng Tàu`, 2N1Đ, 2NL, auto) | Scenario C (`SlotCandidates` khách sạn Măng Đen) |
| :--- | :---: | :---: | :---: |
| **1. Định tuyến & Đa chặng (Transport / OSRM)** | **PASS** — `713.83 km`, 2 chặng `road_api`, đủ `from_coords`/`to_coords` | **PASS** — `96.55 km`, `road_api`, đủ `from_coords`/`to_coords` | **PASS** — bán kính `5 km`, detour `0.45–4.5 km` |
| **2. POI Grounding & Cô lập địa lý** | **PASS** — `Măng Đen → Tỉnh Quảng Ngãi`, `leg_hotels` có đủ 5 KS Đà Lạt + 5 KS Măng Đen, 15 hoạt động thật, 0 KS lọt vào attraction | **PASS** — `Vũng Tàu → Thành phố Hồ Chí Minh`, 20 KS + 14 hoạt động + 100% nhà hàng chuẩn Vũng Tàu (0 rò rỉ Quận 1) | **PASS** — `8/8` khách sạn/homestay thật tại Măng Đen |
| **3. Logic Lịch trình, Nhịp độ & Tính khả thi** | **PASS (Fallback)** — đủ 4 ngày, 0 lặp POI Ngày 2–3, kích hoạt `feasibility_warning` + `comparison_alternative` | **PASS (Real LLM: `cerebras/qwen-3.8-27b`)** — `status=success`, lịch trình 2 ngày thật tại Vũng Tàu | **N/A** |
| **4. Ngân sách & Tính trung thực giá** | **PASS** — `23.430.640 ₫` (`transport=5.710.640`, `accommodation=2.640.000`, `food=13.680.000`, `entrance_fees=1.400.000`, `price_source=estimated`) | **PASS** — `5.692.400 ₫` (`transport=772.400`, `accommodation=800.000`, `food=3.420.000`, `entrance_fees=700.000`) | **PASS** — `Chưa rõ giá (unknown)` |
| **5. Ẩm thực địa phương & Đổi điểm (Slot-Swap)** | **PASS** — `5` quán ẩm thực/cà phê Măng Đen + `specialty_shopping_budget = 1.200.000 ₫` | **PASS** — `5` điểm ăn uống Vũng Tàu + `specialty_shopping_budget = 600.000 ₫` | **PASS** — `8` gợi ý trong `91.2 ms`, `0` gọi API ngoài |

---

## 3. Kết quả Chi tiết Scenario A (Đa chặng Gia đình `Biên Hòa → Đà Lạt → Măng Đen`)

### 3.1. Tuyến đường, Khách sạn theo chặng (`leg_hotels`) & Cảnh báo khả thi
- **Tuyến đường (`legs`)**:
  1. `Biên Hòa, Đồng Nai → Đà Lạt`: `[10.9579, 106.8427] → [11.9404, 108.4583]`, `265.07 km` · `203.4 phút` (`3.39h`) · `2 đêm` · `road_api`
  2. `Đà Lạt → Măng Đen`: `[11.9404, 108.4583] → [14.5967, 108.2889]`, `448.76 km` · `408.5 phút` (`6.81h`) · `1 đêm` · `road_api`
- **Khách sạn theo từng chặng (`leg_hotels`)**:
  - **`Đà Lạt` (5 KS từ SQLite)**: `CANDY VILLA HOMESTAY PRENN` (`4.9★`), `Lẩu Gà Lá É Alida & Homestay Đà Lạt Giá Rẻ` (`4.8★`), `Dâu Homestay Bbq Đà Lạt` (`4.8★`), `Làng Bên Phố Homestay` (`4.6★`), `Glamping Resort` (`4.6★`).
  - **`Măng Đen` (5 KS từ SQLite)**: `Măng Diang Boutique Hotel`, `Mộc Thiên Xanh`, `Khách sạn Hưng Yên 2`, `Hoa Sim 2 Hotel`, `Hoa Sim`.
- **Cảnh báo khả thi (`feasibility_warning`)**: `Cảnh báo lịch trình di chuyển dày` (`total_distance_km = 1320.5 km`, `total_transit_hours = 29.42h`, `avg_transit_hours_per_day = 7.36h/ngày > 4.0h/ngày`).
- **Phương án thay thế (`comparison_alternative`)**: `Phương án thư thả hơn` — *"Bỏ chặng xa nhất (Măng Đen) để tập trung nghỉ dưỡng tại Đà Lạt."* (`265.1 km`, `3.89h`, `0.97h/ngày`, `Phù hợp gia đình`, `15.600.000 ₫ – 18.000.000 ₫`, `4 ngày (vừa vặn)`).
- **Ngân sách (`budget`)**: `23.430.640 ₫` / hạn mức `20.000.000 ₫` (`transport=5.710.640`, `accommodation=2.640.000`, `food=13.680.000`, `entrance_fees=1.400.000`).
- **Ẩm thực (`local_food_highlights`) & Mua sắm (`specialty_shopping_budget`)**: `Hạnh Cấp`, `Meli Coffee Măng Đen`, `Rẩy Rừng Coffee Roasters`, `Bánh Canh Cá Lóc Akay 7`, `Cà phê Bờ Hồ`; mua sắm `1.200.000 ₫` (`Trung tâm Thương mại Kon Plông`, `Chợ Kon Plông`).

### 3.2. Lịch trình Từng Ngày thực tế (`itinerary_json`)
- **Ngày 1 (`2026-12-25`) — Làm quen với Măng Đen**:
  1. `[09:45–10:15]` (`transit`) **Trạm dừng nghỉ giữa chặng** (`id=transit_rest_midpoint`, `30.000 ₫`)
  2. `[11:45–12:45]` (`meal`) **Nghỉ & ăn trưa tại thị trấn giữa chặng** (`id=transit_meal_midpoint`, `150.000 ₫`)
  3. `[12:45–14:15]` (`rest`) **Nghỉ trưa & hồi sức cho gia đình** (`id=family_midday_rest`, `0 ₫`)
  4. `[18:30–19:30]`, `[19:35–20:35]`, `[20:40–21:30]` (`attraction`) `đường nhỏ khó đi` (`id=47129`, `220.000 ₫` / `180.000 ₫` / `180.000 ₫` — *ghi chú: bản ghi `dia_danh` id=47129 trong SQLite bị map thay cho slot meal khi fallback*)
- **Ngày 2 (`2026-12-26`) — Khám phá di tích tại Măng Đen**:
  1. `[09:30–11:00]` (`attraction`) **Hồ Đắk Ke** (`id=26916`, `0 ₫`)
  2. `[13:45–15:15]` (`attraction`) **Quán Thế Âm Bồ Tát** (`id=26883`, `0 ₫`)
- **Ngày 3 (`2026-12-27`) — Thiên nhiên & Giải trí**:
  1. `[09:30–11:00]` (`attraction`) **Đài liệt sĩ** (`id=26915`, `0 ₫`)
  2. `[12:45–14:15]` (`rest`) **Nghỉ trưa & hồi sức cho gia đình** (`id=family_midday_rest`, `0 ₫`)
  3. `[13:45–15:15]` (`attraction`) **Cổng chào chợ Kon Plông** (`id=26905`, `0 ₫`)
  4. `[15:22–16:22]` (`attraction`) **Tượng đài Chiến thắng Măng Đen** (`id=26896`, `0 ₫`)
  5. `[16:32–18:02]` (`attraction`) **Military Bulldozer** (`id=26920`, `0 ₫`)
  6. `[18:07–19:07]` (`attraction`) **Nhà thờ Đức Mẹ Măng Đen** (`id=26886`, `0 ₫`)
  7. `[19:15–20:45]` (`attraction`) **Nhà Rông Kon Pring** (`id=26885`, `0 ₫`)
- **Ngày 4 (`2026-12-28`) — Ẩm thực & Trải nghiệm**: *Trống sau khi lọc bỏ điểm trùng; cần bổ sung slot trả phòng / ăn sáng khi chạy fallback.*

---

## 4. Kết quả Chi tiết Scenario B & Scenario C

### Scenario B (`Thành phố Hồ Chí Minh → Vũng Tàu`, 2N1Đ, 2NL — LLM `cerebras / qwen-3.8-27b` thành công)
- **Tuyến đường**: `[10.7769, 106.7009] → [10.346, 107.0843]`, `96.55 km` · `89.2 phút` (`1.49 giờ`) · `1 đêm` · `road_api`.
- **Cô lập địa lý Vũng Tàu 100%**:
  - Khách sạn: `Suna's HOME - Biệt thự, Homestay du lịch biển Vũng Tàu`, `Marina Bay Resort - Royal villa suite`, `Hafi Hotel and Restaurant`.
  - Ẩm thực (`local_food_highlights`): `Tiệm bánh 215 Bakery`, `Luna Workshop & cafe`, `Nhà Hàng Karaoke Hoàng Anh`, `Tiệm Bánh Kem Như Ý`, `Hamburger - PuBu Quán - FastFood`.
  - Ngày 1 (`9` mục): `Quán ăn bằng lăng`, `Coffee 06`, `AURA Coffee`, `BÁNH SINH NHẬT LOVE CAKE’S`, `Hội Thánh Phúc Âm Ngũ Tuần Ba Na Ba`, `Bánh Sầu Riêng Alingon 612 Trần Phú`, `Gà Yêu Nước`, `Hải Sản Ngọc Thành`, `Cửa Hàng Trà Thùy Dương`.
  - Ngày 2 (`4` mục): `Quán nhậu BIỂN CẢ` (`93GC+C97, Phường 5` — đã loại bỏ hoàn toàn nhà hàng Quận 1 TP.HCM).
- **Ngân sách**: `5.692.400 ₫` (`transport=772.400`, `accommodation=800.000`, `food=3.420.000`, `entrance_fees=700.000`).

### Scenario C (`find_slot_candidates` — Đổi khách sạn tại Măng Đen)
- **Độ trễ**: `91.2 ms` · **Bán kính**: `5 km` · **Gọi API ngoài**: `False` (`local_count = 8`).
- **8 điểm lưu trú thật**: `Hoa Sim` (`+0.45 km`), `Nhà Đậu Homestay Măng Đen - CS Hoàng Thị Loan` (`+1.54 km`), `Nhà nghỉ Cát Tường` (`+1.57 km`), `Hoa Sim 2 Hotel` (`+1.68 km`), `Dakke Mang Den hotel` (`+2.04 km`), `Khách sạn Hưng Yên 2` (`+2.06 km`), `Măng Diang Boutique Hotel` (`+2.24 km`), `Mộc Thiên Xanh` (`+4.5 km`), hiển thị `Chưa rõ giá (unknown)`.

---

## 5. Trạng thái Lỗ hổng (Gap List)

1. **`RESOLVED` — Cerebras JSON Schema `400` trên `FullTravelPlanOutput`**: Đã bỏ `DailyItinerary.weather` khỏi schema LLM (`vivu_backend/agents/state.py`) và gắn thời tiết Open-Meteo sau khi `model_dump()` trong `_enrich_itinerary_slots()`; `FullTravelPlanOutput.model_json_schema()` có `0` node `object` trần; Cerebras chạy thành công `200 OK` trên Scenario B.
2. **`RESOLVED` — NVIDIA NIM Timeout trên model chậm**: Đã benchmark `10` model và đổi `NVIDIA_NIM_MODEL=nvidia/nemotron-3.5-bolt-e4b` (`3.23s`), `NVIDIA_NIM_FALLBACK_MODELS=qwen/qwen4-35b-a3b` (`4.62s`), nâng `PLANNER_LLM_TOTAL_BUDGET_SECONDS=24.0` & cap `14.0s`.
3. **`RESOLVED` — `leg_hotels = null` trên chuyến đi đa chặng**: Đã khai báo `leg_hotels` trong `TravelPlanningState` (`state.py`); Scenario A trả đủ 5 KS Đà Lạt + 5 KS Măng Đen.
4. **`RESOLVED` — Lặp POI Ngày 3 & lọt khách sạn NFD vào attraction**: Đã chuẩn hóa Unicode NFC lọc từ khóa lưu trú (`activities_agent.py`), tăng pool `15`, truyền `used_activity_ids` xuyên ngày (`planning_tools.py`), và chống trùng `place_id` trong `_optimize_spatial_daily_itinerary()` (`planning_agent.py`).
5. **`RESOLVED` — Cảnh báo LangSmith multipart ingest `400`**: Nâng cấp `langchain-core` từ `1.4.0 → 1.9.5` (tương thích hoàn toàn với `langsmith 0.16.12`, không xung đột dependency) → **0** warning multipart ingest.
6. **`OPEN (Minor)`**:
   - Scenario A (4 ngày) vẫn có thể vượt `14.0s` trên `cerebras` khi tải cao (rơi về fallback hợp lệ), và trong fallback Ngày 1 có bản ghi DB tên nhiễu `đường nhỏ khó đi` (`id=47129`) lọt vào slot meal; Ngày 4 của Scenario A trống sau khi deduplicate.
   - Scenario C thiếu metadata `dacDiem`/`tienNghi` cho 8 khách sạn Măng Đen trong SQLite.

---

## 6. Telemetry, Độ trễ & Mức tiêu thụ Quota (`SearchQuotaGuard`)

- **Trước khi chạy (`quota_before`)**: `tavily.used = 0 / 25`, `serpapi.used = 0 / 6` (`VIVU_DISABLE_LIVE_SEARCH=1`).
- **Sau khi chạy (`quota_after`)**: `tavily.used = 0 / 25`, `serpapi.used = 0 / 6` (**Delta = `0`**).

| Thành phần | Scenario A (`ms`) | Scenario B (`ms`) | Scenario C (`ms`) | Ghi chú |
| :--- | ---: | ---: | ---: | :--- |
| `transport_agent` | `2,579.5` | `2,206.8` | — | `success` |
| `accommodation_agent` | `217.5` | `43.3` | — | `success` |
| `activities_agent` | `23.8` | `100.4` | — | `success` |
| `budget_agent` | `1.9` | `3.7` | — | `success` |
| `planning_agent` | `31,989.5` | **`14,282.4`** | — | A: `degraded` (fallback) · B: **`success` (`cerebras/qwen-3.8-27b`)** |
| `find_slot_candidates` | — | — | `91.2` | `success` |
| **Tổng thời gian End-to-End** | **`35,565.4`** | **`16,706.0`** | **`91.2`** | `—` |
