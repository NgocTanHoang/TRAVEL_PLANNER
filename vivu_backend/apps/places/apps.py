"""Places app configuration."""
import os
import sys

from django.apps import AppConfig


class PlacesConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.places'
    verbose_name = 'Địa điểm'

    def ready(self):
        if 'runserver' not in sys.argv:
            return
        if 'test' in sys.argv or 'PYTEST_CURRENT_TEST' in os.environ:
            return
        if os.getenv('DISABLE_SEARCH_WARMUP', '').lower() in {'1', 'true', 'yes'}:
            return
        if '--noreload' not in sys.argv and os.environ.get('RUN_MAIN') != 'true':
            return
        from services.hybrid_search import schedule_hybrid_search_warmup

        schedule_hybrid_search_warmup()
