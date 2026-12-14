from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.itineraries.models import LichTrinh
from apps.places.models import DiaDiem, TinhThanh


@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class WorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.owner = user_model.objects.create_user(username='workspace-owner', email='owner@example.test', password='example-password')
        cls.other = user_model.objects.create_user(username='workspace-other', email='other@example.test', password='example-password')
        today = timezone.localdate()
        cls.trip = LichTrinh.objects.create(maNguoiDung=cls.owner, tieuDe='Sample trip', ngayBatDau=today,
                                           ngayKetThuc=today + timedelta(days=1), soNgay=2, trangThai='draft')
        province = TinhThanh.objects.create(tenTinhThanh='Sample province')
        cls.place = DiaDiem.objects.create(tenDiaDiem='Sample landmark', maTinhThanh=province,
                                          trangThai='active', loaiDiaDiem='dia_danh', giaVe=1000,
                                          danhGiaTrungBinh=4.5, viDo=21, kinhDo=105)
        DiaDiem.objects.create(tenDiaDiem='Distant place', maTinhThanh=province, trangThai='active',
                              loaiDiaDiem='dia_danh', giaVe=9000, danhGiaTrungBinh=4.9, viDo=15, kinhDo=106)

    def test_guest_pages_and_authenticated_menu(self):
        for route in ('home', 'travel-plan', 'place_search', 'ai-chat', 'login', 'signup'):
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'id="theme-toggle-desktop"')
        self.assertEqual(self.client.get(reverse('itineraries')).status_code, 302)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse('home')), 'Địa điểm yêu thích')
        for section in ('favorites', 'collections', 'preferences', 'notifications', 'privacy', 'support'):
            self.assertEqual(self.client.get(reverse('hub', args=[section])).status_code, 200)

    def test_duplicate_transition_and_share_ownership(self):
        self.client.force_login(self.other)
        action = reverse('trip-action', args=[self.trip.pk, 'duplicate'])
        self.assertEqual(self.client.post(action).status_code, 404)
        self.assertEqual(self.client.get(reverse('trip-share', args=[self.trip.pk])).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(action).status_code, 302)
        duplicate = LichTrinh.objects.exclude(pk=self.trip.pk).get()
        self.assertEqual((duplicate.maNguoiDung, duplicate.trangThai, duplicate.laCongKhai),
                         (self.owner, 'draft', False))
        self.client.post(reverse('trip-action', args=[self.trip.pk, 'status']), {'status':'active'})
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.trangThai, 'active')
        self.client.post(reverse('trip-action', args=[self.trip.pk, 'share']))
        self.client.logout()
        self.assertContains(self.client.get(reverse('trip-share', args=[self.trip.pk])), 'Sample trip')

    def test_explore_filters_and_favorite(self):
        response = self.client.get(reverse('explore-data'), {
            'category':'dia_danh', 'q':'Sample province', 'rating':'4', 'price':'5000',
            'radius':'10', 'lat':'21', 'lng':'105',
        })
        self.assertEqual([item['id'] for item in response.json()['places']], [self.place.pk])
        self.client.force_login(self.owner)
        self.assertTrue(self.client.post(reverse('place-action', args=[self.place.pk, 'favorite'])).json()['saved'])
        self.assertContains(self.client.get(reverse('hub', args=['favorites'])), 'Sample landmark')

    def test_place_detail_handles_zero_images_and_links_to_explore(self):
        response = self.client.get(reverse('place_detail', args=[self.place.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f"{reverse('explore')}?place={self.place.pk}")

    def test_explore_data_is_favorited_and_deeplink(self):
        self.client.force_login(self.owner)
        browse_before = self.client.get(reverse('explore-data'), {'category': 'dia_danh'}).json()['places']
        place_before = next(item for item in browse_before if item['id'] == self.place.pk)
        self.assertFalse(place_before['is_favorited'])

        self.assertTrue(self.client.post(reverse('place-action', args=[self.place.pk, 'favorite'])).json()['saved'])

        browse_after = self.client.get(reverse('explore-data'), {'category': 'dia_danh'}).json()['places']
        place_after = next(item for item in browse_after if item['id'] == self.place.pk)
        self.assertTrue(place_after['is_favorited'])

        direct_after = self.client.get(reverse('explore-data'), {'place': self.place.pk}).json()
        self.assertEqual(direct_after['retrieval_mode'], 'direct_place')
        self.assertEqual([item['id'] for item in direct_after['places']], [self.place.pk])
        self.assertTrue(direct_after['places'][0]['is_favorited'])
        self.assertTrue(direct_after['places'][0]['image_url'].startswith('/static/img/'))

        from apps.places.models import HinhAnhDiaDiem
        HinhAnhDiaDiem.objects.create(
            maDiaDiem=self.place,
            urlHinhAnh='https://upload.wikimedia.org/wikipedia/commons/sample.jpg',
            laChinh=True,
        )
        direct_with_img = self.client.get(reverse('explore-data'), {'place': self.place.pk}).json()
        self.assertEqual(
            direct_with_img['places'][0]['image_url'],
            'https://upload.wikimedia.org/wikipedia/commons/sample.jpg',
        )

        search_after = self.client.get(reverse('explore-data'), {'q': 'Sample landmark'}).json()['places']
        self.assertTrue(next(item for item in search_after if item['id'] == self.place.pk)['is_favorited'])

        api_detail = self.client.get(f'/api/v1/places/{self.place.pk}/').json()
        self.assertTrue(api_detail['is_favorited'])

        hub_resp = self.client.get(reverse('hub', args=['favorites']))
        self.assertContains(hub_resp, f"{reverse('explore')}?place={self.place.pk}")
        self.assertContains(hub_resp, 'data-hub-favorite-btn')
        self.assertContains(hub_resp, 'https://upload.wikimedia.org/wikipedia/commons/sample.jpg')

    def test_enrich_place_images_helpers_and_dry_run(self):
        from unittest.mock import patch
        from django.core.management import call_command
        from apps.places.management.commands.enrich_place_images import _is_good_image_url, _title_match_score
        from apps.places.models import HinhAnhDiaDiem

        self.assertTrue(_is_good_image_url('https://upload.wikimedia.org/wikipedia/commons/a/ab/Photo.jpg'))
        self.assertFalse(_is_good_image_url('https://upload.wikimedia.org/wikipedia/commons/Flag_of_Vietnam.svg'))
        self.assertGreater(_title_match_score('Chùa Cầu', 'Chùa Cầu', 'Quảng Nam'), 0.8)
        self.assertEqual(_title_match_score('Chùa Cầu', 'Quảng Nam', 'Quảng Nam'), 0.0)

        with patch(
            'apps.places.management.commands.enrich_place_images.resolve_wikimedia_image_for_poi',
            return_value=('https://upload.wikimedia.org/wikipedia/commons/mocked.jpg', 'Sample landmark'),
        ):
            call_command('enrich_place_images', '--limit', '2', '--sleep', '0')
        self.assertTrue(HinhAnhDiaDiem.objects.filter(maDiaDiem=self.place, laChinh=True).exists())

    def test_coordinate_verified_province_overrides_stale_hcmc_label(self):
        from apps.places.models import DiaDiemYeuThich, TinhThanh
        from services.admin_normalization import extract_provinces_from_address, resolve_display_province

        matches = extract_provinces_from_address('Nguyễn Huệ, Bến Nghé, Quận 1, Thành phố Hồ Chí Minh 700000')
        self.assertTrue(matches and matches[0][1] == '79')
        self.assertEqual(
            resolve_display_province(
                'Thành phố Đà Nẵng',
                '9/8 Đường số 10, Bình Khánh, Thủ Đức, Thành phố Hồ Chí Minh 713530',
                10.795925,
                106.7322793,
            ),
            'Thành phố Hồ Chí Minh',
        )

        da_nang = TinhThanh.objects.create(tenTinhThanh='Thành phố Đà Nẵng')
        stale_hcmc = DiaDiem.objects.create(
            tenDiaDiem='Bamos Coffee Thủ Đức',
            maTinhThanh=da_nang,
            trangThai='active',
            loaiDiaDiem='nha_hang',
            diaChi='9/8 Đường số 10, Bình Khánh, Thủ Đức, Thành phố Hồ Chí Minh 713530',
            viDo=10.795925,
            kinhDo=106.7322793,
        )
        DiaDiemYeuThich.objects.create(maNguoiDung=self.owner, maDiaDiem=stale_hcmc)

        self.client.force_login(self.owner)
        direct = self.client.get(reverse('explore-data'), {'place': stale_hcmc.pk}).json()
        self.assertEqual(direct['places'][0]['province'], 'Thành phố Hồ Chí Minh')
        hub_resp = self.client.get(reverse('hub', args=['favorites']))
        self.assertContains(hub_resp, 'Thành phố Hồ Chí Minh')
        self.assertContains(hub_resp, 'max-w-[1380px]')

    def test_landing_intent_serializer_and_templates_contract(self):
        from apps.api.travel_plan_serializers import TravelPlanRequestSerializer
        from apps.api.travel_plan_views import _build_travel_plan_state

        ser = TravelPlanRequestSerializer(data={
            'origin': 'Đồng Nai',
            'destination': 'Vũng Tàu',
            'start_date': timezone.localdate().isoformat(),
            'days': 3,
            'travelers': 3,
            'travel_style': 'wellness',
            'budget': 5000000,
            'interests': ['Nghỉ dưỡng', 'Biển', 'Nhiếp ảnh'],
            'special_notes': '2 người lớn và 1 trẻ em dưới 6 tuổi, thú cưng: mèo, có xe ô tô',
            'prompt_context': 'Tạo lịch trình du lịch từ Đồng Nai đi TPHCM khu vực Vũng Tàu',
            'transport_preference': 'car',
        })
        self.assertTrue(ser.is_valid(), ser.errors)
        state = _build_travel_plan_state(ser.validated_data)
        self.assertEqual(state['special_notes'], '2 người lớn và 1 trẻ em dưới 6 tuổi, thú cưng: mèo, có xe ô tô')
        self.assertEqual(state['transport_preference'], 'car')
        self.assertIn('Vũng Tàu', state['prompt_context'])

        self.assertContains(self.client.get(reverse('home')), 'vivu-intent-parser.js')
        planner_resp = self.client.get(reverse('planner'))
        self.assertContains(planner_resp, 'id="landing-intent-banner"')
        self.assertContains(planner_resp, 'vivu-intent-parser.js')
        assistant_resp = self.client.get(reverse('assistant'))
        self.assertContains(assistant_resp, 'auto_send')

    def test_manual_itinerary_saves_cost_and_grounded_stop(self):
        self.client.force_login(self.owner)
        today = timezone.localdate().isoformat()
        response = self.client.post(reverse('manual-trip'), {
            'title':'Manual route', 'start':today, 'end':today, 'budget':500,
            'days':[[{'name':'Sample landmark', 'cost':400, 'place_id':self.place.pk}]],
        }, content_type='application/json')
        self.assertEqual(response.status_code, 200)
        trip = LichTrinh.objects.get(pk=response.json()['id'])
        self.assertEqual(trip.chiPhiUocTinh, 400)
        self.assertEqual(trip.lich_trinh_dia_diems.get().maDiaDiem_id, self.place.pk)

    def test_trip_detail_formats_integer_vnd_parses_legacy_dict_and_renders_map(self):
        today = timezone.localdate()
        legacy_chi_tiet = repr({
            'destination': 'Thành phố Vũng Tàu',
            'itinerary': [
                {
                    'day': 1,
                    'theme': 'Khám phá biển',
                    'timeline': [
                        {
                            'time': '08:30',
                            'type': 'activity',
                            'activity': 'Sample landmark',
                            'activity_details': {
                                'name': 'Sample landmark',
                                'category': 'dia_danh',
                                'price': 150000,
                                'duration_hours': 2.0,
                                'address': 'Số 1 Đường Biển, Vũng Tàu',
                                'latitude': 10.346,
                                'longitude': 107.084,
                                'maDiaDiem': self.place.pk,
                            },
                        }
                    ],
                }
            ],
            'vivu_tracker': {'expense': '1250000.0', 'done': ['0']},
        })
        rich_trip = LichTrinh.objects.create(
            maNguoiDung=self.owner,
            tieuDe='Vũng Tàu 1 ngày',
            ngayBatDau=today,
            ngayKetThuc=today,
            soNgay=1,
            nganSach=25079302.0,
            chiPhiUocTinh=25079302.0,
            chiTiet=legacy_chi_tiet,
            trangThai='published',
        )
        self.client.force_login(self.owner)
        resp = self.client.get(reverse('trip-detail', args=[rich_trip.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, '25.079.302 ₫')
        self.assertNotContains(resp, '25079302.0')
        self.assertContains(resp, '150.000 ₫')
        self.assertContains(resp, '08:30 – 10:30')
        self.assertContains(resp, 'Tham quan')
        self.assertContains(resp, 'td-check-pill')
        self.assertContains(resp, 'id="trip-detail-map"')
        self.assertContains(resp, 'id="trip-days-data"')

