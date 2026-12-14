"""Admin configuration cho analytics."""
from django.contrib import admin

from .models import AIOperationLog, YeuCauLoTrinh


@admin.register(YeuCauLoTrinh)
class YeuCauLoTrinhAdmin(admin.ModelAdmin):
    list_display = (
        "maYeuCau",
        "loaiYeuCau",
        "trangThai",
        "diemDi",
        "diemDen",
        "soNgayDi",
        "soNguoi",
        "nganSachDuKien",
        "ngayTao",
    )
    list_filter = ("loaiYeuCau", "trangThai", "ngayTao")
    search_fields = ("diemDi", "diemDen", "maNguoiDung__username")
    autocomplete_fields = ("maNguoiDung", "maTinhThanhDiemDi", "maTinhThanhDiemDen")
    readonly_fields = ("ngayTao", "lanCapNhatCuoi")


@admin.register(AIOperationLog)
class AIOperationLogAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "created_at",
        "module",
        "provider",
        "model_name",
        "retrieval_mode",
        "latency_ms",
        "total_tokens",
        "estimated_cost_usd",
        "status",
    )
    list_filter = ("module", "status", "retrieval_mode", "provider", "created_at")
    search_fields = ("endpoint", "operation_name", "model_name", "error_type", "error_message")
    readonly_fields = ("created_at",)
