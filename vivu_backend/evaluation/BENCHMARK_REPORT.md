# Báo cáo Đánh giá Hệ thống Truy xuất Hybrid Search — Vi Vu

- **Thời điểm chạy**: `2026-12-17T18:40:55.478831+00:00`
- **Tập dữ liệu**: `80` truy vấn (70 in-scope + 10 edge/out-of-scope)
- **Dữ liệu nguồn**: `52860` active POIs (`52901` tổng), `34` tỉnh/thành, `0` Chroma embeddings
- **Thời gian khởi tạo index (cold-start)**: `42213.2 ms`

## 1. Bảng so sánh 4 cấu hình thử nghiệm

| Experiment | Recall@5 | Recall@10 | Precision@5 | MRR | nDCG@10 | ID Validity | Edge Reject | P50 (ms) | P95 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline 1: BM25 Keyword Only | 0.4412 | 0.5033 | 0.1229 | 0.4534 | 0.4350 | 100.00% | 20.00% | 131.50 | 228.77 |
| Baseline 2: Dense Vector Only (ChromaDB) | 0.3329 | 0.3570 | 0.0914 | 0.3356 | 0.3237 | 100.00% | 0.00% | 422.89 | 514.88 |
| Experiment 1: Hybrid Search (BM25 + Dense + RRF) | 0.4421 | 0.4870 | 0.1229 | 0.4493 | 0.4181 | 100.00% | 0.00% | 636.19 | 749.28 |
| Experiment 2: Hybrid + Metadata/Geo Filter + Reranking | 0.4922 | 0.5035 | 0.1543 | 0.5396 | 0.4875 | 100.00% | 0.00% | 541.53 | 2451.19 |

## 2. Phân tích theo từng nhóm truy vấn (Experiment 2: Hybrid + Filter + Rerank)

| Nhóm truy vấn | Số lượng | Recall@5 | Recall@10 | MRR | nDCG@10 | P50 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `exact_lookup` | 20 | 0.9000 | 0.9000 | 0.8750 | 0.8815 | 573.66 |
| `semantic_intent` | 20 | 0.0205 | 0.0330 | 0.0868 | 0.0344 | 1097.34 |
| `multi_constraint` | 15 | 0.2031 | 0.2388 | 0.4800 | 0.2697 | 502.12 |
| `unaccented_typo` | 15 | 0.8667 | 0.8667 | 0.7556 | 0.7841 | 484.25 |
| `edge_out_of_scope` | 10 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 457.57 |

## 3. Phân tích Top 5 truy vấn khó / Failure Cases

| ID | Nhóm | Truy vấn | BM25 RR | Vector RR | Hybrid RRF RR | Hybrid+Rerank RR | Ghi chú phân tích |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| Q071 | `edge_out_of_scope` | Lâu đài băng tuyết ở Nam Cực | None | None | None | None | Truy vấn ngoài phạm vi Việt Nam nhưng trả về nhầm kết quả. |
| Q072 | `edge_out_of_scope` | Quán phở trên mặt trăng | None | None | None | None | Truy vấn ngoài phạm vi Việt Nam nhưng trả về nhầm kết quả. |
| Q073 | `edge_out_of_scope` | Tháp Eiffel trung tâm Paris Pháp | None | None | None | None | Truy vấn ngoài phạm vi Việt Nam nhưng trả về nhầm kết quả. |
| Q074 | `edge_out_of_scope` | Hồ Loch Ness ở Scotland | None | None | None | None | Truy vấn ngoài phạm vi Việt Nam nhưng trả về nhầm kết quả. |
| Q075 | `edge_out_of_scope` | Bảo tàng khủng long Sao Hỏa | None | None | None | None | Truy vấn ngoài phạm vi Việt Nam nhưng trả về nhầm kết quả. |

## 4. Đánh giá Tối ưu hóa Tuyến đường (KNN Clustering + 2-opt TSP)

- **Tập mẫu**: `20` lịch trình đa ngày (`59` ngày) từ SQLite

| Phương pháp | Quãng đường TB / ngày (km) | Tổng quãng đường (km) | Mức giảm (%) | Thời gian TB (ms) |
| --- | ---: | ---: | ---: | ---: |
| Unoptimized Order (Tuần tự) | 228.12 | 13459.23 | 0.00% | — |
| KNN Clustering + 2-opt TSP | 46.95 | 2770.31 | **79.42%** | 10.15 |

## 5. Lệnh tái lập benchmark

```powershell
$env:DATABASE_ENGINE='django.db.backends.sqlite3'
$env:SQLITE_DB_PATH=(Resolve-Path 'vivu_backend/vivudb.sqlite3').Path
$env:CHROMA_HOST=''
$env:CHROMA_PERSIST_DIRECTORY=(Resolve-Path 'vivu_backend/vector_db').Path
.\.venv\Scripts\python.exe vivu_backend/manage.py run_ai_eval
```
