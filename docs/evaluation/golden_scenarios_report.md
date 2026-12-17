# Báo cáo Đánh giá & Gia cố Lịch trình Đa ngày (4–14 ngày), Đối soát Ngân sách & 10 Golden Scenarios Offline

- **Ngày thực hiện**: `2026-12-18`
- **Môi trường kiểm thử**: SQLite `:memory:` (`OfflineDiscoverRunner`, `VIVU_DISABLE_LIVE_SEARCH=1`, `0` cuộc gọi HTTP không mock)
- **Phạm vi**: Không chỉnh sửa index Qdrant (`vietnam_places_e5_small`, Weighted RRF `0.65/0.35`, `top_k_rerank=36`) hay ChromaDB.

---

## 1. Bảng Audit Trước Khi Nâng cấp (Step 0)

| Thành phần | Trạng thái | Ghi chú kiểm toán |
| --- | --- | --- |
| `vivu_backend/services/pricing_config.py` | `OK_KEEP` | Đã có `CHILD_DINING_RATIO=0.6`, `CHILD_ENTRANCE_RATIO=0.5`, `estimate_personal_car_roundtrip_vnd`, `to_vnd_int_or_none`. |
| `vivu_backend/tools/budget_tools.py` | `NEEDS_UPGRADE` | `calculate_total_budget()` chuẩn, nhưng thiếu helper `reconcile_post_planning_budget()` để đối soát lại ngân sách sau khi `PlanningAgent` & `ItineraryValidator` chốt lịch trình. |
| `vivu_backend/agents/travel_agents/budget_agent.py` | `OK_KEEP` | Đã xử lý `unknown_cost_items`, `verified_cost`, `CHILD_ENTRANCE_RATIO`. |
| `vivu_backend/vivu_core/settings.py` & `travel_plan_serializers.py` | `NEEDS_UPGRADE` | Serializer đã có `max_value=14` (và bị khai báo trùng field `waypoints`), nhưng chưa có hằng số cấu hình `PLANNER_DEFAULT_MAX_DAYS=7` / `PLANNER_HARD_MAX_DAYS=14` và thông báo lỗi tiếng Việt thống nhất. |
| `vivu_frontend/templates/travel_plan/includes/_step2_preferences.html` & `planner_steps.js` | `NEEDS_UPGRADE` | Chưa có cảnh báo mềm `#days-extended-hint` khi chọn `> 7` ngày. |
| `vivu_backend/agents/travel_agents/planning_agent.py` | `NEEDS_UPGRADE` | Chốt cứng `days > 30` thay vì `PLANNER_HARD_MAX_DAYS=14`; chưa tách chunk cho `days >= 4` (dễ timeout ở `14.0s`); thiếu cascade giờ khi chèn trạm nghỉ `> 180 km` / nghỉ trưa gia đình. |
| `vivu_backend/agents/state.py` | `NEEDS_UPGRADE` | Thiếu `pre_planning_budget` và schema Pydantic gọn (`CompactChunkEnrichmentOutput`) cho chunked enrichment. |
| `vivu_backend/services/itinerary_validator.py` | `NEEDS_UPGRADE` | Phát hiện thêm 2 lỗi tiền ẩn khi chạy Golden Scenarios: chưa lọc trùng POI **trong cùng một ngày** (`SAME_DAY_DUPLICATE`) và công thức `min(22*60+30, ...)` đẩy ngược giờ bắt đầu khi slot trước kết thúc sau `22:30`. |

---

## 2. Giới hạn Thời lượng Chuyến đi (`7` / `14` ngày)
- **`PLANNER_DEFAULT_MAX_DAYS = 7`** (khuyến nghị mặc định trong `vivu_core/settings.py`, cấu hình qua biến môi trường): khi người dùng chọn `> 7` ngày trên Step 2 (`_step2_preferences.html` + `planner_steps.js`), hiển thị cảnh báo mềm `#days-extended-hint`.
- **`PLANNER_HARD_MAX_DAYS = 14`** (giới hạn cứng ở cả `TravelPlanRequestSerializer`, `TravelPlanPreviewQuerySerializer`, `Step2TravelInfoSerializer`, `PlanningAgent.execute()` và frontend `planner_steps.js`). Khi `days > 14`, hệ thống từ chối với thông báo:
  > `"Hệ thống hiện hỗ trợ tối đa 14 ngày cho mỗi lịch trình để đảm bảo chất lượng địa điểm và tốc độ xử lý."`

---

## 3. So sánh Cơ chế Timeout Lịch trình `4+` Ngày (Before vs After)

| Tiêu chí | Trước (`Single-Pass Full Plan`) | Sau (`Hybrid Skeleton + Compact 3-Day Chunked`) |
| --- | --- | --- |
| **Đường dẫn thực thi** | `days <= 14` đều ép toàn bộ `FullTravelPlanOutput` trong 1 lần gọi LLM (`<= 14.0s`). | Giữ `single-pass` cho `days <= 3`; chuyển sang `hybrid_chunked` cho `days >= 4` (`3` ngày/chunk). |
| **Nền tảng dữ liệu** | Phụ thuộc hoàn toàn 1 lần trả về từ LLM. | Dựng trước **Deterministic Grounded Skeleton** từ SQLite, K-Means + 2-opt TSP, `ItineraryValidator`, `leg_hotels`, trạm nghỉ `> 180 km` và nghỉ trưa gia đình. |
| **Khi 1 chunk bị timeout/lỗi** | Rơi toàn bộ lịch trình sang fallback (`planning_error`). | Fallback **từng chunk riêng biệt** (`fallback_chunks`), giữ nguyên các chunk đã enrich thành công và ghi telemetry `enrichment_mode`, `total_chunks`, `succeeded_chunks`, `fallback_chunks`, `status`. |
| **Ngân sách timeout** | Giới hạn 14s cho cả lịch trình dài. | Tối đa `min(PLANNER_LLM_TIMEOUT_SECONDS, remaining, 18.0)` mỗi chunk trong tổng ngân sách `PLANNER_LLM_TOTAL_BUDGET_SECONDS` (`24.0s`). |

---

## 4. Đối soát Ngân sách Hậu Lập Kế Hoạch (`reconcile_post_planning_budget`)
- Triển khai tại [budget_tools.py](file:///d:/01_Projects_And_Code/Web_And_App_Projects/TRAVEL_PLANNER/vivu_backend/tools/budget_tools.py) và gắn vào `PlanningAgent.execute()` (trên cả luồng chuẩn và fallback).
- Lưu giữ `pre_planning_budget` trong state và cập nhật `state["budget"]`, `itinerary_json["budget_analytics"]`, `itinerary_json["trip_overview"]["total_estimated_cost"]`.
- Cộng đúng theo lịch trình cuối: phòng theo từng chặng (`leg_hotels`) hoặc `selected_hotel`, di chuyển (chuyến bay hoặc ô tô khứ hồi), ăn uống (`CHILD_DINING_RATIO=0.6`), vé tham quan thực tế (`CHILD_ENTRANCE_RATIO=0.5`, không cộng trùng bữa ăn/nghỉ trưa), và `specialty_shopping_budget`.
- Mọi địa điểm thiếu giá (`None` / `unknown`) được đưa vào `unknown_cost_items` & `unknown_cost_items_count`, không bao giờ bị gán thành `0 ₫` xác thực; đảm bảo `sum(category_totals) == total_estimated_cost` (sai lệch `0 ₫`).

---

## 5. Kết quả 10 Golden Scenarios Offline

| Kịch bản | Số ngày | Grounding Rate | Lỗi địa lý | Lỗi trùng POI | Vi phạm giờ | Sai lệch ngân sách (₫) | Giá `unknown` bị ép `0₫` | Fallback Rate | Thời gian (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1. TP.HCM -> Vũng Tàu (2N1Đ) | 2 | 1.0000 | 0 | 0 | 0 | 0 | 0 | 0.0 | 268.8 |
| 2. Biên Hòa -> Đà Lạt -> Măng Đen (4N3Đ, chunk timeout 1/2) | 4 | 0.8824 | 0 | 0 | 0 | 0 | 0 | 0.5 | 159.2 |
| 3. Hà Nội -> Đà Nẵng -> Hội An (5N4Đ, gộp tỉnh) | 5 | 1.0000 | 0 | 0 | 0 | 0 | 0 | 0.0 | 229.4 |
| 4. TP.HCM -> Phú Quốc (4N3Đ, An Giang) | 4 | 1.0000 | 0 | 0 | 0 | 0 | 0 | 0.0 | 943.7 |
| 5. Hà Nội -> Sa Pa (3N2Đ, 4NL) | 3 | 0.8333 | 0 | 0 | 0 | 0 | 0 | 0.0 | 143.9 |
| 6. Cần Thơ -> Đà Lạt (7N6Đ, tối đa khuyến nghị) | 7 | 0.9310 | 0 | 0 | 0 | 0 | 0 | 0.0 | 229.1 |
| 7. TP.HCM -> Quy Nhơn (4N3Đ, Gia Lai) | 4 | 1.0000 | 0 | 0 | 0 | 0 | 0 | 0.0 | 185.6 |
| 8. Đà Nẵng -> Huế (10N9Đ, mở rộng <= 14) | 10 | 1.0000 | 0 | 0 | 0 | 0 | 0 | 0.0 | 443.9 |
| 9. Duration Guardrail (`15` ngày — từ chối) | 0 | 1.0000 | 0 | 0 | 0 | 0 | 0 | 0.0 | 4.4 |
| 10. Sparse Town Slot-Swap (Măng Đen, `unknown` price) | 1 | 1.0000 | 0 | 0 | 0 | 0 | 0 | 0.0 | 15.3 |
