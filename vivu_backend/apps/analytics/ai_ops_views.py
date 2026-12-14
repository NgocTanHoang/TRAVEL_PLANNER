"""Staff-only AI Ops observability API & dashboard views."""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.utils import timezone
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.analytics.models import AIOperationLog


def _parse_days(raw: Any, default: int = 7) -> int:
    try:
        val = int(raw)
        if val in (1, 7, 30):
            return val
    except (TypeError, ValueError):
        pass
    return default


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (p / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(rank))
    hi = int(math.ceil(rank))
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (rank - lo) * (ordered[hi] - ordered[lo])


def _benchmark_file_path() -> Path:
    custom = getattr(settings, "AI_EVAL_BENCHMARK_PATH", None)
    if custom:
        return Path(custom)
    return Path(settings.BASE_DIR) / "evaluation" / "results" / "latest_benchmark.json"


def ai_ops_dashboard(request):
    """Staff-only /admin/ai-ops/ dashboard page."""
    if not request.user.is_authenticated:
        return redirect(f"{settings.LOGIN_URL}?next={request.path}")
    if not request.user.is_staff:
        raise PermissionDenied("Bạn không có quyền truy cập bảng điều khiển Quản trị AI.")
    return render(request, "admin/ai_ops_dashboard.html")


class AIOpsSummaryView(APIView):
    """GET /api/admin/ai-ops/summary/?days=7"""

    authentication_classes = [SessionAuthentication, JWTAuthentication]
    permission_classes = [IsAdminUser]

    def get(self, request):
        days = _parse_days(request.query_params.get("days"), default=7)
        now = timezone.now()
        since = now - timedelta(days=days)

        rows = list(
            AIOperationLog.objects.filter(created_at__gte=since).values(
                "created_at",
                "module",
                "provider",
                "model_name",
                "latency_ms",
                "total_tokens",
                "estimated_cost_usd",
                "tool_calls_count",
                "tool_success_count",
                "poi_grounding_rate",
                "status",
                "error_type",
            )
        )

        total = len(rows)
        success_count = sum(1 for r in rows if r["status"] == "success")
        fallback_count = sum(1 for r in rows if r["status"] == "fallback")
        error_count = sum(1 for r in rows if r["status"] == "error")

        latencies = [float(r["latency_ms"] or 0.0) for r in rows]
        p50 = _percentile(latencies, 50.0)
        p95 = _percentile(latencies, 95.0)

        total_cost = sum(float(r["estimated_cost_usd"] or 0.0) for r in rows)
        total_tokens = sum(int(r["total_tokens"] or 0) for r in rows)
        tool_calls_total = sum(int(r["tool_calls_count"] or 0) for r in rows)
        tool_success_total = sum(int(r["tool_success_count"] or 0) for r in rows)
        tool_success_rate = (
            (100.0 * tool_success_total / tool_calls_total)
            if tool_calls_total > 0
            else (100.0 if total > 0 else 0.0)
        )

        grounding_vals = [float(r["poi_grounding_rate"]) for r in rows if r["poi_grounding_rate"] is not None]
        avg_grounding = (100.0 * sum(grounding_vals) / len(grounding_vals)) if grounding_vals else None

        # Contiguous daily buckets
        today_local = timezone.localdate(now)
        start_date = today_local - timedelta(days=days - 1)
        daily_map: dict[str, dict[str, int]] = {}
        for offset in range(days):
            d_str = (start_date + timedelta(days=offset)).isoformat()
            daily_map[d_str] = {"date": d_str, "total": 0, "success": 0, "fallback": 0, "error": 0}

        error_types: Counter[str] = Counter()
        by_module: dict[str, dict[str, Any]] = {}
        by_model: dict[tuple[str, str], dict[str, Any]] = {}

        for r in rows:
            dt_str = timezone.localdate(r["created_at"]).isoformat()
            if dt_str in daily_map:
                daily_map[dt_str]["total"] += 1
                st = r["status"]
                if st in ("success", "fallback", "error"):
                    daily_map[dt_str][st] += 1

            if r["status"] == "error" or r["error_type"]:
                err_key = r["error_type"] or "UnhandledError"
                error_types[err_key] += 1

            mod = r["module"] or "other"
            if mod not in by_module:
                by_module[mod] = {"module": mod, "total": 0, "success": 0, "fallback": 0, "error": 0}
            by_module[mod]["total"] += 1
            if r["status"] in ("success", "fallback", "error"):
                by_module[mod][r["status"]] += 1

            m_key = (r["model_name"] or "unknown", r["provider"] or "unknown")
            if m_key not in by_model:
                by_model[m_key] = {
                    "model_name": m_key[0],
                    "provider": m_key[1],
                    "requests": 0,
                    "latency_sum": 0.0,
                    "total_tokens": 0,
                    "estimated_cost_usd": 0.0,
                }
            m_entry = by_model[m_key]
            m_entry["requests"] += 1
            m_entry["latency_sum"] += float(r["latency_ms"] or 0.0)
            m_entry["total_tokens"] += int(r["total_tokens"] or 0)
            m_entry["estimated_cost_usd"] += float(r["estimated_cost_usd"] or 0.0)

        model_breakdown = [
            {
                "model_name": item["model_name"],
                "provider": item["provider"],
                "requests": item["requests"],
                "avg_latency_ms": round(item["latency_sum"] / item["requests"], 2),
                "total_tokens": item["total_tokens"],
                "estimated_cost_usd": round(item["estimated_cost_usd"], 6),
            }
            for item in sorted(by_model.values(), key=lambda x: (-x["requests"], x["model_name"]))
        ]

        return Response({
            "days": days,
            "total_requests": total,
            "task_success_rate": round(100.0 * success_count / total, 2) if total else 0.0,
            "fallback_rate": round(100.0 * fallback_count / total, 2) if total else 0.0,
            "error_rate": round(100.0 * error_count / total, 2) if total else 0.0,
            "p50_latency_ms": round(p50, 2),
            "p95_latency_ms": round(p95, 2),
            "total_estimated_cost_usd": round(total_cost, 6),
            "total_tokens": total_tokens,
            "tool_calls_total": tool_calls_total,
            "tool_success_total": tool_success_total,
            "tool_success_rate": round(tool_success_rate, 2),
            "avg_poi_grounding_rate": round(avg_grounding, 2) if avg_grounding is not None else None,
            "daily_volume": list(daily_map.values()),
            "error_distribution": {
                "by_error_type": [
                    {"error_type": k, "count": v}
                    for k, v in error_types.most_common(10)
                ],
                "by_module": sorted(by_module.values(), key=lambda x: (-x["total"], x["module"])),
            },
            "model_breakdown": model_breakdown,
        })


class AIOpsLogsView(APIView):
    """GET /api/admin/ai-ops/logs/"""

    authentication_classes = [SessionAuthentication, JWTAuthentication]
    permission_classes = [IsAdminUser]

    def get(self, request):
        days = _parse_days(request.query_params.get("days"), default=7)
        since = timezone.now() - timedelta(days=days)
        qs = AIOperationLog.objects.filter(created_at__gte=since).order_by("-created_at", "-id")

        module = (request.query_params.get("module") or "").strip()
        if module:
            qs = qs.filter(module=module)
        status_val = (request.query_params.get("status") or "").strip()
        if status_val:
            qs = qs.filter(status=status_val)
        model_name = (request.query_params.get("model_name") or "").strip()
        if model_name:
            qs = qs.filter(model_name__icontains=model_name)

        try:
            page_num = max(1, int(request.query_params.get("page", 1)))
        except (TypeError, ValueError):
            page_num = 1
        try:
            page_size = max(1, min(100, int(request.query_params.get("page_size", 25))))
        except (TypeError, ValueError):
            page_size = 25

        paginator = Paginator(qs, page_size)
        page_obj = paginator.get_page(page_num)

        results = [
            {
                "id": item.pk,
                "created_at": item.created_at.isoformat(),
                "module": item.module,
                "endpoint": item.endpoint,
                "operation_name": item.operation_name,
                "provider": item.provider,
                "model_name": item.model_name,
                "retrieval_mode": item.retrieval_mode,
                "latency_ms": item.latency_ms,
                "prompt_tokens": item.prompt_tokens,
                "completion_tokens": item.completion_tokens,
                "total_tokens": item.total_tokens,
                "estimated_cost_usd": item.estimated_cost_usd,
                "tool_calls_count": item.tool_calls_count,
                "tool_success_count": item.tool_success_count,
                "poi_grounding_rate": item.poi_grounding_rate,
                "status": item.status,
                "error_type": item.error_type,
                "error_message": item.error_message,
                "trace_metadata": item.trace_metadata,
            }
            for item in page_obj.object_list
        ]

        return Response({
            "count": paginator.count,
            "page": page_obj.number,
            "page_size": page_size,
            "total_pages": paginator.num_pages,
            "results": results,
        })


class AIOpsBenchmarkView(APIView):
    """GET /api/admin/ai-ops/benchmark/"""

    authentication_classes = [SessionAuthentication, JWTAuthentication]
    permission_classes = [IsAdminUser]

    def get(self, request):
        path = _benchmark_file_path()
        cli_cmd = "python vivu_backend/manage.py run_ai_eval"
        if not path.exists():
            return Response({
                "available": False,
                "message": "Chưa có dữ liệu benchmark. Hãy chạy lệnh đánh giá để tạo latest_benchmark.json.",
                "cli_command": cli_cmd,
            })

        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            stat = path.stat()
            file_mtime = datetime.fromtimestamp(stat.st_mtime, tz=dt_timezone.utc).isoformat()
            experiments = data.get("experiments") or []
            best_key = None
            if experiments:
                best_exp = max(
                    experiments,
                    key=lambda e: float((e.get("overall") or {}).get("ndcg_at_10") or 0.0),
                )
                best_key = best_exp.get("key")
            return Response({
                "available": True,
                "file_mtime": file_mtime,
                "cli_command": cli_cmd,
                "best_experiment_key": best_key,
                **data,
            })
        except Exception as exc:
            return Response({
                "available": False,
                "message": f"Không đọc được file benchmark: {exc}",
                "cli_command": cli_cmd,
            })
