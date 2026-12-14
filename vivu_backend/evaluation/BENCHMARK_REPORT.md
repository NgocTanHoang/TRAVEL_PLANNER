# Báo cáo Đánh giá Hệ thống Truy xuất Hybrid Search — Vi Vu

- **Thời điểm chạy**: `2026-12-08T07:52:41.799842+00:00`
- **Tập dữ liệu**: `80` truy vấn (70 in-scope + 10 edge/out-of-scope)
- **Dữ liệu nguồn**: `52825` active POIs (`52866` tổng), `34` tỉnh/thành, `18293` Chroma embeddings
- **Thời gian khởi tạo index (cold-start)**: `28210.6 ms`

## 1. Bảng so sánh 4 cấu hình thử nghiệm

| Experiment | Recall@5 | Recall@10 | Precision@5 | MRR | nDCG@10 | ID Validity | Edge Reject | P50 (ms) | P95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline 1: BM25 Keyword Only | 0.4082 | 0.4798 | 0.1114 | 0.4298 | 0.4084 | 100.00% | 20.00% | 125.17 | 270.64 |
| Baseline 2: Dense Vector Only (ChromaDB) | 0.0482 | 0.0482 | 0.0171 | 0.0405 | 0.0412 | 100.00% | 30.00% | 324.62 | 401.98 |
| Experiment 1: Hybrid Search (BM25 + Dense + RRF) | 0.3559 | 0.4117 | 0.0886 | 0.2755 | 0.2869 | 100.00% | 10.00% | 403.35 | 548.62 |
| Experiment 2: Hybrid + Metadata/Geo Filter + Reranking | 0.4921 | 0.5592 | 0.1629 | 0.4452 | 0.4441 | 100.00% | 10.00% | 381.86 | 8712.59 |

## 2. Phân tích theo từng nhóm truy vấn (Experiment 2: Hybrid + Filter + Rerank)

| Nhóm truy vấn | Số lượng | Recall@5 | Recall@10 | MRR | nDCG@10 | P50 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `exact_lookup` | 20 | 0.9500 | 1.0000 | 0.7363 | 0.8025 | 354.62 |
| `semantic_intent` | 20 | 0.0518 | 0.0643 | 0.1243 | 0.0611 | 447.73 |
| `multi_constraint` | 15 | 0.2274 | 0.3238 | 0.3913 | 0.3028 | 8376.78 |
| `unaccented_typo` | 15 | 0.7333 | 0.8667 | 0.5389 | 0.6183 | 329.97 |
| `edge_out_of_scope` | 10 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 310.10 |

## 3. Phân tích Top 5 truy vấn khó / Failure Cases

| ID | Nhóm | Truy vấn | BM25 RR | Vector RR | Hybrid RRF RR | Hybrid+Rerank RR | Ghi chú phân tích |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| Q071 | `edge_out_of_scope` | Lâu đài băng tuyết ở Nam Cực | None | None | None | None | Truy vấn ngoài phạm vi Việt Nam nhưng trả về nhầm kết quả. |
| Q072 | `edge_out_of_scope` | Quán phở trên mặt trăng | None | None | None | None | Truy vấn ngoài phạm vi Việt Nam nhưng trả về nhầm kết quả. |
| Q073 | `edge_out_of_scope` | Tháp Eiffel trung tâm Paris Pháp | None | None | None | None | Truy vấn ngoài phạm vi Việt Nam nhưng trả về nhầm kết quả. |
| Q075 | `edge_out_of_scope` | Bảo tàng khủng long Sao Hỏa | None | None | None | None | Truy vấn ngoài phạm vi Việt Nam nhưng trả về nhầm kết quả. |
| Q076 | `edge_out_of_scope` | Khách sạn dưới đáy đại dương Atlantis | None | None | None | None | Truy vấn ngoài phạm vi Việt Nam nhưng trả về nhầm kết quả. |

## 4. Đánh giá Tối ưu hóa Tuyến đường (KNN Clustering + 2-opt TSP)

- **Tập mẫu**: `20` lịch trình đa ngày (`59` ngày) từ SQLite

| Phương pháp | Quãng đường TB / ngày (km) | Tổng quãng đường (km) | Mức giảm (%) | Thời gian TB (ms) |
| --- | ---: | ---: | ---: | ---: |
| Unoptimized Order (Tuần tự) | 243.64 | 14375.04 | 0.00% | — |
| KNN Clustering + 2-opt TSP | 36.95 | 2179.89 | **84.84%** | 5.56 |

## 5. Lệnh tái lập benchmark

```powershell
$env:DATABASE_ENGINE='django.db.backends.sqlite3'
$env:SQLITE_DB_PATH=(Resolve-Path 'vivu_backend/vivudb.sqlite3').Path
$env:CHROMA_HOST=''
$env:CHROMA_PERSIST_DIRECTORY=(Resolve-Path 'vivu_backend/vector_db').Path
.\.venv\Scripts\python.exe vivu_backend/manage.py run_ai_eval
```
