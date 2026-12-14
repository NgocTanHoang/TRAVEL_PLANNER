"""DRF Serializers for Vi Vu API."""
from rest_framework import serializers
from apps.users.models import NguoiDung
from apps.places.models import TinhThanh, DiaDiem, HinhAnhDiaDiem, DanhGia
from apps.itineraries.models import LichTrinh, LichTrinhDiaDiem
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password as django_validate_password
from django.core.exceptions import ValidationError as DjangoValidationError


class RegisterSerializer(serializers.ModelSerializer):
    """User registration."""
    password = serializers.CharField(write_only=True)
    
    class Meta:
        model = NguoiDung
        fields = ['username', 'email', 'password', 'hoTen']
        extra_kwargs = {'password': {'write_only': True}}

    def validate_password(self, value):
        candidate_user = NguoiDung(
            username=self.initial_data.get('username', ''),
            email=self.initial_data.get('email', ''),
        )
        try:
            django_validate_password(value, user=candidate_user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages))
        return value
    
    def create(self, validated_data):
        user = NguoiDung.objects.create_user(
            username=validated_data['username'],
            email=validated_data['email'],
            password=validated_data['password'],
            hoTen=validated_data.get('hoTen', '')
        )
        return user


class NguoiDungSerializer(serializers.ModelSerializer):
    """User profile."""
    maNguoiDung = serializers.IntegerField(source='id', read_only=True)
    tenDangNhap = serializers.CharField(source='username', read_only=True)
    
    class Meta:
        model = NguoiDung
        fields = ['maNguoiDung', 'tenDangNhap', 'email', 'hoTen', 'soDienThoai', 'vaiTro']
        read_only_fields = ['maNguoiDung', 'tenDangNhap']


class TinhThanhSerializer(serializers.ModelSerializer):
    """City."""
    class Meta:
        model = TinhThanh
        fields = '__all__'


class HinhAnhDiaDiemSerializer(serializers.ModelSerializer):
    """Place image."""
    class Meta:
        model = HinhAnhDiaDiem
        fields = ['maHinhAnh', 'urlHinhAnh', 'moTa', 'laChinh']


def _format_rating_display(value) -> str:
    if value is None or float(value) <= 0:
        return 'Chưa có đánh giá'
    return f'{float(value):.1f}/5'


def _compute_serializer_score_meta(obj) -> dict:
    from services.recommendation_score import (
        compute_data_completeness_q,
        compute_freshness_f,
        compute_recommendation_score,
    )

    q_score = compute_data_completeness_q(obj)
    f_score = compute_freshness_f(getattr(obj, 'dacDiem', None))
    return compute_recommendation_score(
        relevance_r=70.0,
        completeness_q=q_score,
        preference_p=60.0,
        accessibility_a=75.0 if (getattr(obj, 'viDo', None) is not None and getattr(obj, 'kinhDo', None) is not None) else 45.0,
        freshness_f=f_score,
        category=getattr(obj, 'loaiDiaDiem', 'khac') or 'khac',
    )


class DiaDiemListSerializer(serializers.ModelSerializer):
    """Place list (summary)."""
    tenTinhThanh = serializers.CharField(source='maTinhThanh.tenTinhThanh', read_only=True)
    hinhAnhChinh = serializers.SerializerMethodField()
    rating_display = serializers.SerializerMethodField()
    recommendation_score = serializers.SerializerMethodField()
    recommendation_label = serializers.SerializerMethodField()
    data_quality_score = serializers.SerializerMethodField()
    data_tier = serializers.SerializerMethodField()
    provenance_sources = serializers.SerializerMethodField()
    
    class Meta:
        model = DiaDiem
        fields = ['maDiaDiem', 'tenDiaDiem', 'moTa', 'tenTinhThanh', 'loaiDiaDiem', 
                  'danhGiaTrungBinh', 'rating_display', 'soLuotDanhGia', 'giaVe', 'hinhAnhChinh', 
                  'viDo', 'kinhDo', 'diaChi', 'gioMoCua', 'gioDongCua', 'dienThoai', 'website',
                  'recommendation_score', 'recommendation_label', 'data_quality_score',
                  'data_tier', 'provenance_sources']
    
    def get_rating_display(self, obj):
        return _format_rating_display(obj.danhGiaTrungBinh)

    def get_recommendation_score(self, obj):
        return _compute_serializer_score_meta(obj)['score']

    def get_recommendation_label(self, obj):
        return 'Độ phù hợp đề xuất'

    def get_data_quality_score(self, obj):
        return _compute_serializer_score_meta(obj)['quality_score']

    def get_data_tier(self, obj):
        return _compute_serializer_score_meta(obj)['tier']

    def get_provenance_sources(self, obj):
        from services.open_place_enrichment import collect_provenance_sources
        return collect_provenance_sources(getattr(obj, 'dacDiem', None), getattr(obj, 'osm_source_id', None))

    def get_hinhAnhChinh(self, obj):
        try:
            # Use prefetched hinh_anhs if available
            if hasattr(obj, '_prefetched_objects_cache') and 'hinh_anhs' in obj._prefetched_objects_cache:
                hinh = next((h for h in obj.hinh_anhs.all() if h.laChinh), None)
            else:
                hinh = obj.hinh_anhs.filter(laChinh=True).first()
            return hinh.urlHinhAnh if hinh else None
        except Exception:
            return None


class DiaDiemDetailSerializer(serializers.ModelSerializer):
    """Place detail."""
    tenTinhThanh = serializers.CharField(source='maTinhThanh.tenTinhThanh', read_only=True)
    hinhAnhs = HinhAnhDiaDiemSerializer(many=True, read_only=True, source='hinh_anhs')
    rating_display = serializers.SerializerMethodField()
    recommendation_score = serializers.SerializerMethodField()
    recommendation_label = serializers.SerializerMethodField()
    data_quality_score = serializers.SerializerMethodField()
    data_tier = serializers.SerializerMethodField()
    provenance_sources = serializers.SerializerMethodField()
    is_favorited = serializers.SerializerMethodField()
    
    class Meta:
        model = DiaDiem
        fields = '__all__'

    def get_rating_display(self, obj):
        return _format_rating_display(obj.danhGiaTrungBinh)

    def get_recommendation_score(self, obj):
        return _compute_serializer_score_meta(obj)['score']

    def get_recommendation_label(self, obj):
        return 'Độ phù hợp đề xuất'

    def get_data_quality_score(self, obj):
        return _compute_serializer_score_meta(obj)['quality_score']

    def get_data_tier(self, obj):
        return _compute_serializer_score_meta(obj)['tier']

    def get_provenance_sources(self, obj):
        from services.open_place_enrichment import collect_provenance_sources
        return collect_provenance_sources(getattr(obj, 'dacDiem', None), getattr(obj, 'osm_source_id', None))

    def get_is_favorited(self, obj):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated:
            raw_request = getattr(request, '_request', None)
            user = getattr(raw_request, 'user', None)
        if not user or not user.is_authenticated:
            return False
        from apps.places.models import DiaDiemYeuThich
        return DiaDiemYeuThich.objects.filter(maNguoiDung=user, maDiaDiem=obj).exists()


class DanhGiaSerializer(serializers.ModelSerializer):
    """Review."""
    tenNguoiDung = serializers.CharField(source='maNguoiDung.hoTen', read_only=True)
    
    class Meta:
        model = DanhGia
        fields = ['maDanhGia', 'diemDanhGia', 'tieuDe', 'noiDung', 'tenNguoiDung', 'ngayTao']
        read_only_fields = ['maDanhGia', 'ngayTao']


class LichTrinhDiaDiemSerializer(serializers.ModelSerializer):
    """Itinerary place."""
    tenDiaDiem = serializers.CharField(source='maDiaDiem.tenDiaDiem', read_only=True)
    
    class Meta:
        model = LichTrinhDiaDiem
        fields = ['maDiaDiem', 'tenDiaDiem', 'ngayThamQuan', 'thoiGianThamQuan', 'thuTu']


class LichTrinhSerializer(serializers.ModelSerializer):
    """Itinerary."""
    tenNguoiDung = serializers.CharField(source='maNguoiDung.tenDangNhap', read_only=True)
    dia_diems_detail = LichTrinhDiaDiemSerializer(many=True, read_only=True, source='lich_trinh_dia_diems')
    
    class Meta:
        model = LichTrinh
        fields = ['maLichTrinh', 'tieuDe', 'moTa', 'ngayBatDau', 'ngayKetThuc', 'soNgay', 
                  'soNguoi', 'nganSach', 'trangThai', 'tenNguoiDung', 'dia_diems_detail']
        read_only_fields = ['maLichTrinh', 'soNgay']

