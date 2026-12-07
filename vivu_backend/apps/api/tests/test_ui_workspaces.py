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

