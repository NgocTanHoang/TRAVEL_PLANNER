from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.places.management.commands.clean_place_addresses import clean_place_address
from apps.places.models import DiaDiem, TinhThanh


class AddressCleanerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.province = TinhThanh.objects.create(tenTinhThanh='Tỉnh Vĩnh Long')
        cls.p1 = DiaDiem.objects.create(
            tenDiaDiem='Bánh Kem Hưng Phát',
            maTinhThanh=cls.province,
            loaiDiaDiem='nha_hang',
            diaChi='Nguyễn Văn Thảnh/421 A, Phường, Bình Minh, Vĩnh Long 85000',
            trangThai='active',
        )
        cls.p2 = DiaDiem.objects.create(
            tenDiaDiem='JOKI ENKAI',
            maTinhThanh=cls.province,
            loaiDiaDiem='nha_hang',
            diaChi='JOKI ENKAI, 98 Đ.Tôn Đức Thắng, P. Mỹ Bình, Xã, , Quận, TP. Long Xuyên',
            trangThai='active',
        )

    def test_clean_place_address_rules_and_non_regression(self):
        # 1. Combined inverted + empty admin token
        self.assertEqual(
            clean_place_address(
                'Bánh Kem Hưng Phát',
                'Nguyễn Văn Thảnh/421 A, Phường, Bình Minh, Vĩnh Long 85000',
            ),
            '421A Nguyễn Văn Thảnh, Bình Minh, Vĩnh Long 85000',
        )
        # 2. Duplicate prefix + abbreviations + empty tokens + stray commas
        self.assertEqual(
            clean_place_address(
                'JOKI ENKAI',
                'JOKI ENKAI, 98 Đ.Tôn Đức Thắng, P. Mỹ Bình, Xã, , Quận, TP. Long Xuyên',
            ),
            '98 Đường Tôn Đức Thắng, Phường Mỹ Bình, TP. Long Xuyên',
        )
        # 3. Normal alleys and numbered streets remain intact
        self.assertEqual(
            clean_place_address('Hội Quán', '900/4 Trần Nhân Tông, Cẩm Thanh, Hội An'),
            '900/4 Trần Nhân Tông, Cẩm Thanh, Hội An',
        )
        self.assertEqual(
            clean_place_address('Cafe 3/2', '12 Đ. 3 Tháng 2, Phường 10, TP. Hồ Chí Minh'),
            '12 Đường 3 Tháng 2, Phường 10, TP. Hồ Chí Minh',
        )
        # 4. Leading/trailing commas & whitespace
        self.assertEqual(
            clean_place_address('Quán A', ' , 08  Đ. Hoà Bình , , Cần Thơ , '),
            '08 Đường Hoà Bình, Cần Thơ',
        )
        # 5. Idempotency
        once = clean_place_address(
            'JOKI ENKAI',
            'JOKI ENKAI, 98 Đ.Tôn Đức Thắng, P. Mỹ Bình, Xã, , Quận, TP. Long Xuyên',
        )
        twice = clean_place_address('JOKI ENKAI', once)
        self.assertEqual(once, twice)

    def test_command_dry_run_and_apply_idempotency(self):
        out_dry = StringIO()
        call_command('clean_place_addresses', '--dry-run', stdout=out_dry)
        self.assertIn('affected=2', out_dry.getvalue())
        self.p1.refresh_from_db()
        self.assertIn('Nguyễn Văn Thảnh/421 A', self.p1.diaChi)

        out_apply = StringIO()
        call_command('clean_place_addresses', '--apply', stdout=out_apply)
        self.assertIn('Updated 2 DiaDiem rows.', out_apply.getvalue())
        self.p1.refresh_from_db()
        self.p2.refresh_from_db()
        self.assertEqual(self.p1.diaChi, '421A Nguyễn Văn Thảnh, Bình Minh, Vĩnh Long 85000')
        self.assertEqual(self.p2.diaChi, '98 Đường Tôn Đức Thắng, Phường Mỹ Bình, TP. Long Xuyên')

        out_recheck = StringIO()
        call_command('clean_place_addresses', '--dry-run', stdout=out_recheck)
        self.assertIn('affected=0', out_recheck.getvalue())
