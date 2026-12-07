import asyncio
import importlib
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import AsyncRequestFactory, SimpleTestCase, TestCase
from rest_framework.test import force_authenticate

from agents.base_agent import BaseAgent
from agents.state import FullTravelPlanOutput
from agents.travel_agents.planning_agent import PlanningAgent
from apps.api.tests.test_end_to_end_workflows import _sample_full_travel_plan_output
from apps.api.travel_plan_views import TravelPlanStreamView
from apps.places.models import TinhThanh, DiaDiem
from utils.itinerary_saver import save_itinerary_to_database


class FlightBudgetTests(SimpleTestCase):
    def test_asgi_stream_yields_connected_and_result_frames(self):
        request = AsyncRequestFactory().get('/api/v1/travel-plans/stream/test-run/')
        force_authenticate(request, user=SimpleNamespace(is_authenticated=True, id=41))
        usage = {'unit': 'token', 'total_count': 100, 'estimated_cost_usd': None}
        with patch('apps.api.travel_plan_views.get_run', return_value={'status': 'completed'}), patch(
            'apps.api.travel_plan_views._is_authorized_for_run', return_value=True,
        ), patch(
            'apps.api.travel_plan_views.get_events_since',
            return_value=[{'id': 1, 'event': 'result', 'data': {'estimated_structured_llm_usage': usage}}],
        ), patch('apps.api.travel_plan_views.release_streaming_connections'):
            response = TravelPlanStreamView.as_view()(request, thread_id='test-run')
            self.assertTrue(response.is_async)

            async def collect():
                return [chunk async for chunk in response.streaming_content]

            frames = asyncio.run(collect())
            self.assertEqual(len(frames), 2)
            self.assertIn(b'event: connected', frames[0])
            self.assertIn(b'event: result', frames[1])
            self.assertIn(b'"total_count": 100', frames[1])

    def test_production_defaults_and_required_secret(self):
        code = (
            'import dotenv, redis; dotenv.load_dotenv = lambda *a, **k: False; '
            'redis.Redis.ping = lambda self: True; '
            'from vivu_core import settings; print("DEBUG_VALUE", settings.DEBUG)'
        )
        for debug, secret, expected in [(None, 'fixture-only', 'False'),
                                         ('true', 'fixture-only', 'False'),
                                         ('True', None, 'True'), (None, None, None)]:
            with self.subTest(debug=debug, secret_present=bool(secret)):
                env = os.environ.copy()
                env.pop('DEBUG', None)
                env.pop('DJANGO_SECRET_KEY', None)
                if debug is not None:
                    env['DEBUG'] = debug
                if secret is not None:
                    env['DJANGO_SECRET_KEY'] = secret
                env['PYTHONIOENCODING'] = 'utf-8'
                result = subprocess.run([sys.executable, '-c', code], env=env,
                                        cwd=Path(__file__).resolve().parents[3],
                                        capture_output=True, text=True, encoding='utf-8', timeout=30)
                if expected is None:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('Set DJANGO_SECRET_KEY', result.stderr)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('DEBUG_VALUE ' + expected, result.stdout)

    def test_flight_budget_is_counted_once_including_buffer(self):
        agent = PlanningAgent()
        state = {'flight': {'price_vnd': 2000000}, 'transport_cost': 2000000,
                 'accommodation_cost': 1000000, 'dining_cost': 300000, 'activities_cost': 200000}
        budget = agent._build_budget_analytics(state)
        self.assertEqual(budget, {'transportation_total': 2000000, 'accommodation_total': 1000000,
                                 'food_total': 300000, 'activities_total': 200000, 'emergency_buffer': 420000})
        self.assertEqual(sum(budget.values()), 3920000)

    def test_ticket_fallback_and_inclusive_ground_transfer_total(self):
        agent = PlanningAgent()
        for transport, expected in [(None, 2000000), (0, 0), (2300000, 2300000)]:
            with self.subTest(transport=transport):
                budget = agent._build_budget_analytics({'flight': {'price_vnd': 2000000},
                                                       'transport_cost': transport})
                self.assertEqual(budget['transportation_total'], expected)

    def test_latency_is_recorded_when_agent_raises(self):
        class FailingAgent(BaseAgent):
            async def execute(self, state):
                raise RuntimeError('fixture')
        state = {}
        with self.assertRaises(RuntimeError):
            asyncio.run(FailingAgent('fixture_agent').execute(state))
        self.assertEqual(state['agent_metrics']['fixture_agent']['status'], 'error')
        self.assertGreaterEqual(state['agent_metrics']['fixture_agent']['latency_ms'], 0)


class PersistenceAndGroundingTests(TestCase):
    def test_saver_and_legacy_status_migration(self):
        user = get_user_model().objects.create_user(username='status_fixture', password='fixture-only')
        itinerary = save_itinerary_to_database({}, user=user, start_date='2026-12-07', days=1)
        self.assertIsNotNone(itinerary)
        self.assertEqual(itinerary.trangThai, 'draft')
        itinerary.trangThai = 'active'
        itinerary.save(update_fields=['trangThai'])
        migration = importlib.import_module('apps.itineraries.migrations.0004_normalize_legacy_status')
        migration.normalize_active(apps, SimpleNamespace(connection=SimpleNamespace(alias='default')))
        itinerary.refresh_from_db()
        self.assertEqual(itinerary.trangThai, 'draft')

    def test_grounding_rate_uses_database_ids_and_counts_unmatched_items(self):
        province = TinhThanh.objects.create(tenTinhThanh='Grounding fixture')
        poi = DiaDiem.objects.create(tenDiaDiem='Cong vien Bien Hoa', maTinhThanh=province,
                                    diaChi='Fixture', loaiDiaDiem='dia_danh', trangThai='active')
        from apps.places.management.commands.embed_places import Command
        self.assertNotIn(None, Command()._create_metadata(poi).values())
        agent = PlanningAgent()
        payload = _sample_full_travel_plan_output()
        payload['daily_itinerary'][0]['timeline'][0]['place_id'] = str(poi.pk)
        payload['daily_itinerary'][0]['timeline'][1]['place_id'] = 'not-in-db'
        state = {'destination': province.tenTinhThanh}
        agent._post_process_structured_output(FullTravelPlanOutput.model_validate(payload), state)
        metrics = state['agent_metrics']['planning_agent']
        self.assertEqual(metrics['poi_items'], 2)
        self.assertEqual(metrics['poi_input_matches'], 1)
        self.assertEqual(metrics['poi_input_match_rate'], 0.5)
        # A destination with no database POIs must never report perfect grounding.
        state = {'destination': 'Unknown destination fixture'}
        agent._post_process_structured_output(FullTravelPlanOutput.model_validate(payload), state)
        self.assertEqual(state['agent_metrics']['planning_agent']['poi_grounding_match_rate'], 0)
