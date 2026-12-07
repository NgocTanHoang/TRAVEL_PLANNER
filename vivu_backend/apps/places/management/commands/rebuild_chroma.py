import os
import uuid
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from agents.travel_agents.vector_db import _resolve_persist_directory, province_index_key
from apps.places.models import DiaDiem


COLLECTION = 'vietnam_places'


def build_document(place):
    return '\n'.join(filter(None, (
        place.tenDiaDiem, place.maTinhThanh.tenTinhThanh, place.get_loaiDiaDiem_display(),
        place.diaChi, place.moTa[:1500],
    )))


def build_metadata(place):
    metadata = {
        'place_id': place.pk, 'name': place.tenDiaDiem, 'city': place.maTinhThanh.tenTinhThanh,
        'city_key': province_index_key(place.maTinhThanh.tenTinhThanh),
        'province_id': place.maTinhThanh_id, 'category': place.get_loaiDiaDiem_display(),
        'category_code': place.loaiDiaDiem, 'latitude': place.viDo, 'longitude': place.kinhDo,
        'address': place.diaChi, 'description': place.moTa[:500], 'rating': place.danhGiaTrungBinh,
        'price': place.giaVe or 0.0, 'price_level': 0,
    }
    return {key: value for key, value in metadata.items() if value is not None}


class Command(BaseCommand):
    help = 'Build an offline Chroma index from active relational POIs. Stop readers during replacement.'

    def add_arguments(self, parser):
        parser.add_argument('--persist-directory', type=Path)
        parser.add_argument('--batch-size', type=int, default=100)
        parser.add_argument('--allow-empty', action='store_true')

    def handle(self, **options):
        if options['batch_size'] < 1:
            raise CommandError('Batch size must be positive.')
        if os.environ.get('CHROMA_HOST') and options['persist_directory'] is None:
            raise CommandError('Set --persist-directory to explicitly select a local index when CHROMA_HOST is set.')
        import chromadb

        path = _resolve_persist_directory(options['persist_directory'])
        places = DiaDiem.objects.filter(trangThai='active').select_related('maTinhThanh').order_by('pk')
        size = places.count()
        if not size and not options['allow_empty']:
            raise CommandError('No active places; refusing to replace the index without --allow-empty.')

        client = chromadb.PersistentClient(path=str(path))
        suffix = uuid.uuid4().hex
        staging_name = f'vivu_build_{suffix}'
        backup_name = f'vivu_backup_{suffix}'
        staging = client.create_collection(staging_name, metadata={'hnsw:space': 'cosine'})
        backup = None
        try:
            from itertools import islice

            rows = places.iterator(chunk_size=options['batch_size'])
            batch_size = min(options['batch_size'], client.get_max_batch_size())
            while batch := list(islice(rows, batch_size)):
                staging.add(ids=[str(place.pk) for place in batch],
                            documents=[build_document(place) for place in batch],
                            metadatas=[build_metadata(place) for place in batch])
            if staging.count() != size:
                raise CommandError('Index count differs from the source count; retry with source writes stopped.')
            if COLLECTION in {item if isinstance(item, str) else item.name for item in client.list_collections()}:
                backup = client.get_collection(COLLECTION)
                backup.modify(name=backup_name)
            try:
                staging.modify(name=COLLECTION)
            except Exception:
                if backup:
                    backup.modify(name=COLLECTION)
                raise
        except Exception:
            client.delete_collection(staging_name)
            raise
        if backup:
            client.delete_collection(backup_name)
        self.stdout.write(f'{COLLECTION}: {size} embeddings at {path}')
