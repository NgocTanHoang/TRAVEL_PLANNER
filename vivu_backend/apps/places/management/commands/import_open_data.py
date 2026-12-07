import json
import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = 'Import local OpenStreetMap POIs and optionally enrich Vietnamese Wikipedia landmarks.'

    def add_arguments(self, parser):
        parser.add_argument('--osm', required=True, type=Path)
        parser.add_argument('--boundaries', required=True, type=Path)
        parser.add_argument('--checkpoint', required=True, type=Path)
        parser.add_argument('--batch-size', type=int, default=500)
        parser.add_argument('--create-provinces', action='store_true')
        parser.add_argument('--wiki-limit', type=int, default=0)
        parser.add_argument('--user-agent', help='Application name with maintainer contact for Wikipedia')

    def handle(self, **options):
        if options['batch_size'] < 1 or options['wiki_limit'] < 0:
            raise CommandError('Batch size must be positive and wiki limit must be nonnegative.')
        if options['wiki_limit'] and not options['user_agent']:
            raise CommandError('--user-agent with maintainer contact is required for Wikipedia.')

        sys.path.insert(0, str(settings.PROJECT_ROOT))
        from vivu_scraper.services.open_data_importer import (
            OpenDataImporter, ProvinceIndex, WikipediaSummaries, digest,
        )
        osm, boundaries, checkpoint = (options[key].resolve() for key in ('osm', 'boundaries', 'checkpoint'))
        if checkpoint in (osm, boundaries):
            raise CommandError('Checkpoint path must be distinct from input files.')
        db = connection.settings_dict
        signature = {'version': 1, 'osm': digest(osm), 'boundaries': digest(boundaries),
                     'database': [db['ENGINE'], str(db['NAME']), db.get('HOST'), db.get('PORT')],
                     'wiki_limit': options['wiki_limit']}
        wiki = None
        if options['wiki_limit']:
            wiki = WikipediaSummaries(checkpoint.with_suffix('.wiki.json'), options['user_agent'], options['wiki_limit'])
        try:
            index = ProvinceIndex(boundaries, options['create_provinces'])
            importer = OpenDataImporter(index, checkpoint, signature, options['batch_size'], wiki)
            importer.apply_file(str(osm), locations=True)
            importer.flush()
        except (OSError, ValueError, RuntimeError) as exc:
            raise CommandError(str(exc)) from exc
        finally:
            if wiki:
                wiki.session.close()
        self.stdout.write(json.dumps({'processed': importer.processed, 'resumed_after': importer.resume_at,
                                      'matched_input': importer.seen, 'unmapped': importer.unmapped}))
