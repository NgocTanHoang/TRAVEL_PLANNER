"""
Itinerary models for Vi Vu.
Maps to LICHTRINH, LICHTRINH_DIADIEM, DONGGOP tables.
"""
from django.db import models
from django.conf import settings
from django.utils.translation import gettext_lazy as _
from django.core.validators import MinValueValidator


class LichTrinh(models.Model):
    """Itinerary model - maps to LICHTRINH table."""
    
    class Meta:
        db_table = 'LICHTRINH'
        verbose_name = _('Lịch trình')
        verbose_name_plural = _('Lịch trình')
        ordering = ['-ngayTao']
        indexes = [
            models.Index(fields=['maNguoiDung', '-ngayTao']),
            models.Index(fields=['ngayBatDau', 'ngayKetThuc']),
            models.Index(fields=['trangThai']),
        ]
    
    STATUS_ACTIVE = 'active'
    TRANG_THAI_CHOICES = [
        ('draft', 'Draft'),
        ('published', 'Published'),
        ('archived', 'Archived'),
        (STATUS_ACTIVE, 'Active'),
    ]
    
    maLichTrinh = models.AutoField(primary_key=True, db_column='maLichTrinh')
    maNguoiDung = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='lich_trinhs',
        db_column='maNguoiDung',
        verbose_name=_('người dùng')
    )
    maTinhThanh = models.ForeignKey(
        'places.TinhThanh',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='lich_trinhs',
        db_column='maTinhThanh',
        verbose_name=_('tỉnh thành')
    )
    tieuDe = models.CharField(
        _('tiêu đề'),
        max_length=255,
        db_column='tieuDe'
    )
    moTa = models.TextField(_('mô tả'), blank=True, db_column='moTa')
    ngayBatDau = models.DateField(_('ngày bắt đầu'), db_column='ngayBatDau')
    ngayKetThuc = models.DateField(_('ngày kết thúc'), db_column='ngayKetThuc')
    soNgay = models.IntegerField(
        _('số ngày'),
        null=True,
        blank=True,
        db_column='soNgay'
    )
    soNguoi = models.IntegerField(
        _('số người'),
        default=1,
        validators=[MinValueValidator(1)],
        db_column='soNguoi'
    )
    nganSach = models.FloatField(
        _('ngân sách'),
        null=True,
        blank=True,
        db_column='nganSach'
    )
    chiPhiUocTinh = models.FloatField(
        _('chi phí ước tính'),
        null=True,
        blank=True,
        db_column='chiPhiUocTinh'
    )
    trangThai = models.CharField(
        _('trạng thái'),
        max_length=20,
        choices=TRANG_THAI_CHOICES,
        default='draft',
        db_column='trangThai'
    )
    laCongKhai = models.BooleanField(
        _('là công khai'),
        default=False,
        db_column='laCongKhai'
    )
    is_ai_generated = models.BooleanField(
        _('Do AI sinh ra'),
        default=False,
        db_column='is_ai_generated'
    )
    soLuotXem = models.IntegerField(
        _('số lượt xem'),
        default=0,
        db_column='soLuotXem'
    )
    soLuotThich = models.IntegerField(
        _('số lượt thích'),
        default=0,
        db_column='soLuotThich'
    )
    ngayTao = models.DateTimeField(
        _('ngày tạo'),
        auto_now_add=True,
        db_column='ngayTao'
    )
    lanCapNhatCuoi = models.DateTimeField(
        _('lần cập nhật cuối'),
        auto_now=True,
        db_column='lanCapNhatCuoi'
    )
    chiTiet = models.TextField(
        _('chi tiết (JSON)'),
        blank=True,
        help_text='JSON string for day-by-day details',
        db_column='chiTiet'
    )
    
    # Many-to-many with DiaDiem through LichTrinhDiaDiem
    dia_diems = models.ManyToManyField(
        'places.DiaDiem',
        through='LichTrinhDiaDiem',
        related_name='lich_trinhs'
    )
    
    def __str__(self) -> str:
        return f"{self.tieuDe} ({self.maNguoiDung.tenDangNhap})"
    
    def save(self, *args, **kwargs):
        """Calculate soNgay if not provided."""
        if not self.soNgay and self.ngayBatDau and self.ngayKetThuc:
            delta = self.ngayKetThuc - self.ngayBatDau
            self.soNgay = delta.days + 1
        super().save(*args, **kwargs)


class LichTrinhDiaDiem(models.Model):
    """Itinerary-Place relationship - maps to LICHTRINH_DIADIEM table."""
    
    class Meta:
        db_table = 'LICHTRINH_DIADIEM'
        verbose_name = _('Lịch trình - Địa điểm')
        verbose_name_plural = _('Lịch trình - Địa điểm')
        unique_together = [['maLichTrinh', 'maDiaDiem', 'ngayThamQuan']]
        ordering = ['ngayThamQuan', 'thuTu']
    
    maLichTrinh = models.ForeignKey(
        LichTrinh,
        on_delete=models.CASCADE,
        related_name='lich_trinh_dia_diems',
        db_column='maLichTrinh',
        verbose_name=_('lịch trình')
    )
    maDiaDiem = models.ForeignKey(
        'places.DiaDiem',
        on_delete=models.CASCADE,
        related_name='lich_trinh_dia_diems',
        db_column='maDiaDiem',
        verbose_name=_('địa điểm')
    )
    ngayThamQuan = models.DateField(
        _('ngày tham quan'),
        db_column='ngayThamQuan'
    )
    thoiGianThamQuan = models.CharField(
        _('thời gian tham quan'),
        max_length=50,
        blank=True,
        help_text='e.g., "09:00-12:00"',
        db_column='thoiGianThamQuan'
    )
    thuTu = models.IntegerField(
        _('thứ tự'),
        null=True,
        blank=True,
        db_column='thuTu'
    )
    ghiChu = models.TextField(_('ghi chú'), blank=True, db_column='ghiChu')
    chiPhiUocTinh = models.FloatField(
        _('chi phí ước tính'),
        null=True,
        blank=True,
        db_column='chiPhiUocTinh'
    )
    
    def __str__(self) -> str:
        return f"{self.maLichTrinh.tieuDe} - {self.maDiaDiem.tenDiaDiem} on {self.ngayThamQuan}"


class DongGop(models.Model):
    """Contribution/Report model - maps to DONGGOP table."""
    
    class Meta:
        db_table = 'DONGGOP'
        verbose_name = _('Đóng góp')
        verbose_name_plural = _('Đóng góp')
        ordering = ['-ngayTao']
        indexes = [
            models.Index(fields=['maNguoiDung', '-ngayTao']),
            models.Index(fields=['trangThai']),
        ]
    
    LOAI_DONG_GOP_CHOICES = [
        ('THEM_MOI_POI', 'Thêm mới địa điểm'),
        ('SUA_DOI_POI', 'Sửa đổi địa điểm'),
        ('BAO_CAO_LOI', 'Báo cáo lỗi'),
        ('KHAC', 'Khác'),
    ]
    
    TRANG_THAI_CHOICES = [
        ('cho_duyet', 'Chờ duyệt'),
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]
    
    maDongGop = models.AutoField(primary_key=True, db_column='maDongGop')
    maNguoiDung = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='dong_gops',
        db_column='maNguoiDung',
        verbose_name=_('người dùng')
    )
    maDiaDiem = models.ForeignKey(
        'places.DiaDiem',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='dong_gops',
        db_column='maDiaDiem',
        verbose_name=_('địa điểm')
    )
    loaiDongGop = models.CharField(
        _('loại đóng góp'),
        max_length=50,
        choices=LOAI_DONG_GOP_CHOICES,
        db_column='loaiDongGop'
    )
    noiDung = models.TextField(_('nội dung'), db_column='noiDung')
    duLieuBoSung = models.JSONField(
        _('dữ liệu bổ sung'),
        blank=True,
        null=True,
        db_column='duLieuBoSung'
    )
    trangThai = models.CharField(
        _('trạng thái'),
        max_length=20,
        choices=TRANG_THAI_CHOICES,
        default='pending',
        db_column='trangThai'
    )
    phanHoi = models.TextField(_('phản hồi'), blank=True, db_column='phanHoi')
    ngayTao = models.DateTimeField(_('ngày tạo'), auto_now_add=True, db_column='ngayTao')
    ngayXuLy = models.DateTimeField(
        _('ngày xử lý'),
        null=True,
        blank=True,
        db_column='ngayXuLy'
    )
    
    def __str__(self) -> str:
        actor = self.maNguoiDung.tenDangNhap if self.maNguoiDung else 'guest'
        return f"{self.loaiDongGop} by {actor}"

