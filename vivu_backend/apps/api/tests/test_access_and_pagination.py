from types import SimpleNamespace

from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import resolve

from apps.api.chat_views import _load_conversation_history, _record_conversation_turn, _scoped_conversation_id
from apps.api.travel_plan_views import TravelPlanCreateView
from apps.places.models import DiaDiem, TinhThanh


class AccessAndPaginationTests(TestCase):
    def test_conversation_is_isolated_between_users_and_guest_sessions(self):
        cache.clear()
        identifier = 'shared-client-id'
        user_a = SimpleNamespace(user=SimpleNamespace(is_authenticated=True, pk=1))
        user_b = SimpleNamespace(user=SimpleNamespace(is_authenticated=True, pk=2))
        guest_a = SimpleNamespace(user=SimpleNamespace(is_authenticated=False), session={})
        guest_b = SimpleNamespace(user=SimpleNamespace(is_authenticated=False), session={})
        for owner in (user_a, guest_a):
            _record_conversation_turn(_scoped_conversation_id(owner, identifier), 'user', 'private message')
            self.assertEqual(len(_load_conversation_history(_scoped_conversation_id(owner, identifier))), 1)
        for stranger in (user_b, guest_b):
            self.assertEqual(_load_conversation_history(_scoped_conversation_id(stranger, identifier)), [])

    def test_default_maximum_and_offset_bound_place_results(self):
        province = TinhThanh.objects.create(tenTinhThanh='Pagination fixture')
        DiaDiem.objects.bulk_create([
            DiaDiem(tenDiaDiem=f'Place {n}', maTinhThanh=province, loaiDiaDiem='dia_danh')
            for n in range(105)
        ])
        for query, length in (('', 20), ('?limit=999999', 100), ('?limit=20&offset=100', 5)):
            with self.subTest(query=query):
                response = Client().get('/api/v1/places/' + query)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['count'], 105)
                self.assertEqual(len(response.json()['results']), length)

    def test_routes_resolve_to_active_views(self):
        self.assertIs(resolve('/api/v1/travel-plans/').func.cls, TravelPlanCreateView)
        self.assertEqual(resolve('/api/v1/travel-styles/combine/').url_name, 'travel-styles-combine')
