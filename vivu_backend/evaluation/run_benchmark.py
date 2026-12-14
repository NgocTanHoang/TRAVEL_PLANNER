"""Comparative benchmark runner for Vi Vu Hybrid Search (BM25 vs Vector vs RRF vs Hybrid+Rerank)."""
from __future__ import annotations

import json
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from apps.places.models import DiaDiem, TinhThanh
from evaluation.metrics import aggregate_metrics, reciprocal_rank, recall_at_k
from evaluation.route_benchmark import run_route_optimization_benchmark
from services.hybrid_search import get_hybrid_search_service

EXPERIMENTS = [
    {
        "key": "baseline_bm25",
        "label": "Baseline 1: BM25 Keyword Only",
        "force_mode": "bm25_only",
        "apply_filters": False,
    },
    {
        "key": "baseline_vector",
        "label": "Baseline 2: Dense Vector Only (ChromaDB)",
        "force_mode": "vector_only",
        "apply_filters": False,
    },
    {
        "key": "exp1_hybrid_rrf",
        "label": "Experiment 1: Hybrid Search (BM25 + Dense + RRF)",
        "force_mode": "hybrid_rrf",
        "apply_filters": False,
    },
    {
        "key": "exp2_hybrid_rerank",
        "label": "Experiment 2: Hybrid + Metadata/Geo Filter + Reranking",
        "force_mode": "hybrid_rerank",
        "apply_filters": True,
    },
]


def _run_single_experiment(
    service: Any,
    queries: list[dict[str, Any]],
    *,
    force_mode: str,
    apply_filters: bool,
    valid_db_ids: set[int],
    top_k: int = 10,
) -> dict[str, Any]:
    per_query: list[dict[str, Any]] = []
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for q in queries:
        filt = q.get("filters") or {}
        t0 = time.perf_counter()
        hits = service.search(
            query=q["query"],
            province=filt.get("province") if apply_filters else None,
            category=filt.get("category") if apply_filters else None,
            max_price_vnd=filt.get("max_price_vnd") if apply_filters else None,
            min_rating=filt.get("min_rating") if apply_filters else None,
            lat=filt.get("lat") if apply_filters else None,
            lng=filt.get("lng") if apply_filters else None,
            radius_km=filt.get("radius_km") if apply_filters else None,
            top_k=top_k,
            force_mode=force_mode,
            apply_filters=apply_filters,
            record_telemetry=False,
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        retrieved_ids = [int(h.place_id) for h in hits]
        rel_ids = [int(pid) for pid in q.get("relevant_place_ids", [])]

        rec = {
            "id": q["id"],
            "category": q["category"],
            "query": q["query"],
            "relevant_ids": rel_ids,
            "retrieved_ids": retrieved_ids,
            "top_hit_names": [h.name for h in hits[:3]],
            "latency_ms": round(latency_ms, 2),
            "recall_at_5": round(recall_at_k(retrieved_ids, set(rel_ids), 5), 4) if rel_ids else None,
            "rr": round(reciprocal_rank(retrieved_ids, set(rel_ids)), 4) if rel_ids else None,
        }
        per_query.append(rec)
        by_category[q["category"]].append(rec)

    overall = aggregate_metrics(per_query, valid_db_ids)
    category_breakdown = {
        cat: aggregate_metrics(items, valid_db_ids)
        for cat, items in by_category.items()
    }
    return {
        "overall": overall,
        "by_category": category_breakdown,
        "per_query": per_query,
    }


def _analyze_hardest_cases(
    queries: list[dict[str, Any]],
    exp_results: dict[str, dict[str, Any]],
    limit: int = 5,
) -> list[dict[str, Any]]:
    bm25_map = {r["id"]: r for r in exp_results["baseline_bm25"]["per_query"]}
    vec_map = {r["id"]: r for r in exp_results["baseline_vector"]["per_query"]}
    rrf_map = {r["id"]: r for r in exp_results["exp1_hybrid_rrf"]["per_query"]}
    rerank_map = {r["id"]: r for r in exp_results["exp2_hybrid_rerank"]["per_query"]}

    scored_cases: list[tuple[float, dict[str, Any]]] = []
    for q in queries:
        qid = q["id"]
        r_rr = rerank_map[qid]
        r_bm = bm25_map[qid]
        r_vc = vec_map[qid]
        r_rf = rrf_map[qid]
        if q["category"] == "edge_out_of_scope":
            # Hardest edge case if any false positive returned
            err_score = float(len(r_rr["retrieved_ids"]))
            if err_score > 0:
                scored_cases.append((10.0 + err_score, q))
            continue
        rr_val = float(r_rr["rr"] or 0.0)
        rec5 = float(r_rr["recall_at_5"] or 0.0)
        # Prioritize low MRR/Recall@5 or cases with interesting delta vs baselines
        hardness = (1.0 - rr_val) + (1.0 - rec5)
        scored_cases.append((hardness, q))

    scored_cases.sort(key=lambda item: (-item[0], item[1]["id"]))
    selected = [q for _, q in scored_cases[:limit]]

    analysis: list[dict[str, Any]] = []
    for q in selected:
        qid = q["id"]
        r_bm = bm25_map[qid]
        r_vc = vec_map[qid]
        r_rf = rrf_map[qid]
        r_rr = rerank_map[qid]
        if q["category"] == "edge_out_of_scope":
            reason = (
                "Truy vấn ngoài phạm vi Việt Nam nhưng trả về nhầm kết quả."
                if r_rr["retrieved_ids"]
                else "Từ chối đúng truy vấn ngoài phạm vi."
            )
        elif (r_rr["rr"] or 0.0) == 0.0:
            reason = (
                "Không tìm thấy ground-truth trong Top-10 do mô tả POI ngắn hoặc từ đồng nghĩa chưa khớp; "
                f"BM25 RR={r_bm['rr']}, Vector RR={r_vc['rr']}."
            )
        elif (r_rr["rr"] or 0.0) > max(float(r_bm["rr"] or 0.0), float(r_vc["rr"] or 0.0)):
            reason = (
                f"Hybrid + Rerank cải thiện thứ hạng (RR {r_rr['rr']} vs BM25={r_bm['rr']}, Vector={r_vc['rr']}) "
                "nhờ kết hợp RRF + lọc metadata/tên địa điểm."
            )
        else:
            reason = (
                f"Truy vấn nhiều ràng buộc hoặc thiếu dấu: BM25 RR={r_bm['rr']}, "
                f"Vector RR={r_vc['rr']}, Hybrid+Rerank RR={r_rr['rr']}."
            )

        analysis.append({
            "id": qid,
            "category": q["category"],
            "query": q["query"],
            "bm25_rr": r_bm["rr"],
            "vector_rr": r_vc["rr"],
            "hybrid_rrf_rr": r_rf["rr"],
            "hybrid_rerank_rr": r_rr["rr"],
            "hybrid_rerank_recall_at_5": r_rr["recall_at_5"],
            "top_hits": r_rr["top_hit_names"],
            "analysis": reason,
        })
    return analysis


def _render_markdown_report(payload: dict[str, Any]) -> str:
    ds = payload["dataset"]
    snap = payload["environment_snapshot"]
    lines = [
        "# Báo cáo Đánh giá Hệ thống Truy xuất Hybrid Search — Vi Vu",
        "",
        f"- **Thời điểm chạy**: `{payload['generated_at']}`",
        f"- **Tập dữ liệu**: `{ds['total_queries']}` truy vấn ({ds['in_scope_queries']} in-scope + {ds['edge_queries']} edge/out-of-scope)",
        f"- **Dữ liệu nguồn**: `{snap['active_pois']}` active POIs (`{snap['total_pois']}` tổng), `{snap['provinces']}` tỉnh/thành, `{snap['chroma_embeddings']}` Chroma embeddings",
        f"- **Thời gian khởi tạo index (cold-start)**: `{snap['index_warmup_ms']:.1f} ms`",
        "",
        "## 1. Bảng so sánh 4 cấu hình thử nghiệm",
        "",
        "| Experiment | Recall@5 | Recall@10 | Precision@5 | MRR | nDCG@10 | ID Validity | Edge Reject | P50 (ms) | P95 (ms) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for exp in payload["experiments"]:
        o = exp["overall"]
        lines.append(
            f"| {exp['label']} | {o['recall_at_5']:.4f} | {o['recall_at_10']:.4f} | "
            f"{o['precision_at_5']:.4f} | {o['mrr']:.4f} | {o['ndcg_at_10']:.4f} | "
            f"{o['id_validity_rate_pct']:.2f}% | {o['edge_rejection_rate_pct']:.2f}% | "
            f"{o['p50_latency_ms']:.2f} | {o['p95_latency_ms']:.2f} |"
        )

    lines.extend([
        "",
        "## 2. Phân tích theo từng nhóm truy vấn (Experiment 2: Hybrid + Filter + Rerank)",
        "",
        "| Nhóm truy vấn | Số lượng | Recall@5 | Recall@10 | MRR | nDCG@10 | P50 (ms) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    exp2_cats = payload["experiments"][-1]["by_category"]
    for cat, stats in exp2_cats.items():
        lines.append(
            f"| `{cat}` | {stats['total_queries']} | {stats['recall_at_5']:.4f} | "
            f"{stats['recall_at_10']:.4f} | {stats['mrr']:.4f} | {stats['ndcg_at_10']:.4f} | "
            f"{stats['p50_latency_ms']:.2f} |"
        )

    lines.extend([
        "",
        "## 3. Phân tích Top 5 truy vấn khó / Failure Cases",
        "",
        "| ID | Nhóm | Truy vấn | BM25 RR | Vector RR | Hybrid RRF RR | Hybrid+Rerank RR | Ghi chú phân tích |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | --- |",
    ])
    for item in payload["hardest_cases"]:
        lines.append(
            f"| {item['id']} | `{item['category']}` | {item['query']} | "
            f"{item['bm25_rr']} | {item['vector_rr']} | {item['hybrid_rrf_rr']} | "
            f"{item['hybrid_rerank_rr']} | {item['analysis']} |"
        )

    lines.extend([
        "",
        "## 4. Đánh giá Tối ưu hóa Tuyến đường (KNN Clustering + 2-opt TSP)",
        "",
    ])
    ro = payload.get("route_optimization") or {}
    if ro.get("sample_itineraries"):
        lines.extend([
            f"- **Tập mẫu**: `{ro['sample_itineraries']}` lịch trình đa ngày (`{ro['total_days_evaluated']}` ngày) từ SQLite",
            "",
            "| Phương pháp | Quãng đường TB / ngày (km) | Tổng quãng đường (km) | Mức giảm (%) | Thời gian TB (ms) |",
            "| --- | ---: | ---: | ---: | ---: |",
            f"| Unoptimized Order (Tuần tự) | {ro['unoptimized_avg_daily_distance_km']:.2f} | {ro['total_distance_before_km']:.2f} | 0.00% | — |",
            f"| KNN Clustering + 2-opt TSP | {ro['optimized_avg_daily_distance_km']:.2f} | {ro['total_distance_after_km']:.2f} | **{ro['distance_reduction_pct']:.2f}%** | {ro['avg_optimization_ms']:.2f} |",
        ])

    lines.extend([
        "",
        "## 5. Lệnh tái lập benchmark",
        "",
        "```powershell",
        "$env:DATABASE_ENGINE='django.db.backends.sqlite3'",
        "$env:SQLITE_DB_PATH=(Resolve-Path 'vivu_backend/vivudb.sqlite3').Path",
        "$env:CHROMA_HOST=''",
        "$env:CHROMA_PERSIST_DIRECTORY=(Resolve-Path 'vivu_backend/vector_db').Path",
        ".\\.venv\\Scripts\\python.exe vivu_backend/manage.py run_ai_eval",
        "```",
        "",
    ])
    return "\n".join(lines)


def run_benchmark(
    *,
    dataset_path: Optional[Path] = None,
    output_json_path: Optional[Path] = None,
    output_md_path: Optional[Path] = None,
) -> dict[str, Any]:
    eval_dir = Path(__file__).resolve().parent
    dataset_path = dataset_path or (eval_dir / "eval_dataset.json")
    output_json_path = output_json_path or (eval_dir / "results" / "latest_benchmark.json")
    output_md_path = output_md_path or (eval_dir / "BENCHMARK_REPORT.md")

    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    queries: list[dict[str, Any]] = dataset["queries"]

    valid_db_ids = set(
        DiaDiem.objects.filter(trangThai="active").values_list("pk", flat=True)
    )
    total_pois = DiaDiem.objects.count()
    provinces_count = TinhThanh.objects.count()

    service = get_hybrid_search_service()
    service.invalidate_cache()

    # Warmup index + Chroma embedding model once before steady-state measurement
    t_warm = time.perf_counter()
    service.search("cà phê Hà Nội", top_k=5, force_mode="hybrid_rerank")
    warmup_ms = (time.perf_counter() - t_warm) * 1000.0

    chroma_col = service._dense._get_collection()
    chroma_count = int(chroma_col.count()) if chroma_col is not None else 0

    exp_results: dict[str, dict[str, Any]] = {}
    exp_summaries: list[dict[str, Any]] = []
    for exp in EXPERIMENTS:
        res = _run_single_experiment(
            service,
            queries,
            force_mode=exp["force_mode"],
            apply_filters=exp["apply_filters"],
            valid_db_ids=valid_db_ids,
            top_k=10,
        )
        exp_results[exp["key"]] = res
        exp_summaries.append({
            "key": exp["key"],
            "label": exp["label"],
            "overall": res["overall"],
            "by_category": res["by_category"],
        })

    hardest_cases = _analyze_hardest_cases(queries, exp_results, limit=5)
    route_opt_summary = run_route_optimization_benchmark(num_itineraries=20, seed=42)

    payload: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": {
            "path": str(dataset_path),
            "total_queries": len(queries),
            "in_scope_queries": sum(1 for q in queries if q.get("relevant_place_ids")),
            "edge_queries": sum(1 for q in queries if not q.get("relevant_place_ids")),
        },
        "environment_snapshot": {
            "total_pois": total_pois,
            "active_pois": len(valid_db_ids),
            "provinces": provinces_count,
            "chroma_embeddings": chroma_count,
            "index_warmup_ms": round(warmup_ms, 2),
        },
        "experiments": exp_summaries,
        "hardest_cases": hardest_cases,
        "route_optimization": route_opt_summary,
    }

    output_json_path.parent.mkdir(parents=True, exist_ok=True)
    output_json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    report_md = _render_markdown_report(payload)
    output_md_path.write_text(report_md, encoding="utf-8")

    return payload
