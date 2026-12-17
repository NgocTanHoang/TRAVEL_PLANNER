import gzip
import json
import os
import time
import uuid
from itertools import islice
from pathlib import Path

import numpy as np
from django.core.management.base import BaseCommand, CommandError

from agents.travel_agents.vector_db import _resolve_persist_directory, province_index_key
from apps.places.models import DiaDiem
from services.chroma_embeddings import (
    build_place_document_text,
    build_place_metadata,
    format_e5_passage,
    get_chroma_embedding_function,
    get_configured_embedding_model,
)

COLLECTION = 'vietnam_places'


def build_document(place):
    return build_place_document_text(place)


def build_metadata(place):
    return build_place_metadata(place, province_key_fn=province_index_key)


class Command(BaseCommand):
    help = 'Build an offline Chroma index from all active relational POIs using configured multilingual embeddings.'

    def add_arguments(self, parser):
        parser.add_argument('--persist-directory', type=Path)
        parser.add_argument('--batch-size', type=int, default=256)
        parser.add_argument('--model', type=str, default=None)
        parser.add_argument('--allow-empty', action='store_true')
        parser.add_argument('--export-jsonl', type=Path, default=None)
        parser.add_argument('--import-embeddings', type=Path, default=None)

    def handle(self, **options):
        if options['batch_size'] < 1:
            raise CommandError('Batch size must be positive.')
        if options['export_jsonl'] and options['import_embeddings']:
            raise CommandError('Specify either --export-jsonl or --import-embeddings, not both.')
        if not options['export_jsonl'] and os.environ.get('CHROMA_HOST') and options['persist_directory'] is None:
            raise CommandError('Set --persist-directory to explicitly select a local index when CHROMA_HOST is set.')

        model_name = get_configured_embedding_model(options.get('model'))
        places = DiaDiem.objects.filter(trangThai='active').select_related('maTinhThanh').order_by('pk')
        size = places.count()
        if not size and not options['allow_empty']:
            raise CommandError('No active places; refusing to replace the index without --allow-empty.')

        if options['export_jsonl']:
            out_path = Path(options['export_jsonl'])
            out_path.parent.mkdir(parents=True, exist_ok=True)
            opener = gzip.open if out_path.suffix == '.gz' else open
            exported = 0
            t0 = time.perf_counter()
            with opener(out_path, 'wt', encoding='utf-8') as f:
                for place in places.iterator(chunk_size=options['batch_size']):
                    doc_text = build_document(place)
                    rec = {
                        'id': str(place.pk),
                        'text': format_e5_passage(doc_text, model_name),
                        'document': doc_text,
                        'metadata': build_metadata(place),
                    }
                    f.write(json.dumps(rec, ensure_ascii=False) + '\n')
                    exported += 1
            size_mb = out_path.stat().st_size / (1024.0 * 1024.0)
            elapsed = time.perf_counter() - t0
            self.stdout.write(
                self.style.SUCCESS(
                    f'Exported {exported} active POIs to {out_path} ({size_mb:.2f} MB) in {elapsed:.1f}s (model={model_name})'
                )
            )
            return

        id_to_idx = None
        precomputed_embeddings = None
        if options['import_embeddings']:
            npz_path = Path(options['import_embeddings'])
            if not npz_path.exists():
                raise CommandError(f'Embeddings file not found: {npz_path}')
            with np.load(npz_path, allow_pickle=False) as data:
                if 'ids' not in data or 'embeddings' not in data:
                    raise CommandError('Embeddings .npz must contain "ids" and "embeddings" arrays.')
                raw_ids = data['ids'].tolist()
                precomputed_embeddings = np.asarray(data['embeddings'], dtype=np.float32)
            if precomputed_embeddings.ndim != 2 or precomputed_embeddings.shape[0] != len(raw_ids):
                raise CommandError('Invalid embeddings shape or length mismatch with ids.')
            if not np.isfinite(precomputed_embeddings).all():
                raise CommandError('Precomputed embeddings contain NaN or Inf values.')
            id_to_idx = {str(x): i for i, x in enumerate(raw_ids)}

        import chromadb
        from chromadb.config import Settings as ChromaSettings

        ef = get_chroma_embedding_function(model_name)
        path = _resolve_persist_directory(options['persist_directory'])

        self.stdout.write(
            f'Rebuilding ChromaDB collection "{COLLECTION}" at {path} '
            f'({size} active POIs, model={model_name}, batch_size={options["batch_size"]})...'
        )
        client = chromadb.PersistentClient(
            path=str(path),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        suffix = uuid.uuid4().hex
        staging_name = f'vivu_build_{suffix}'
        backup_name = f'vivu_backup_{suffix}'
        staging = client.create_collection(
            staging_name,
            metadata={'hnsw:space': 'cosine', 'embedding_model': model_name},
            embedding_function=ef,
        )
        backup = None
        t0 = time.perf_counter()
        indexed = 0
        try:
            rows = places.iterator(chunk_size=options['batch_size'])
            batch_size = min(options['batch_size'], client.get_max_batch_size())
            batch_num = 0
            while batch := list(islice(rows, batch_size)):
                batch_ids = [str(place.pk) for place in batch]
                add_kwargs = {
                    'ids': batch_ids,
                    'documents': [build_document(place) for place in batch],
                    'metadatas': [build_metadata(place) for place in batch],
                }
                if id_to_idx is not None and precomputed_embeddings is not None:
                    missing = [pid for pid in batch_ids if pid not in id_to_idx]
                    if missing:
                        raise CommandError(f'Missing precomputed embeddings for place IDs: {missing[:5]}')
                    add_kwargs['embeddings'] = [
                        precomputed_embeddings[id_to_idx[pid]].tolist() for pid in batch_ids
                    ]
                staging.add(**add_kwargs)
                indexed += len(batch)
                batch_num += 1
                if batch_num == 1 or batch_num % 10 == 0 or indexed >= size:
                    elapsed = time.perf_counter() - t0
                    rate = indexed / elapsed if elapsed > 0 else 0.0
                    pct = (indexed * 100.0 / size) if size else 100.0
                    self.stdout.write(
                        f'  [{indexed}/{size} | {pct:.1f}%] {elapsed:.1f}s ({rate:.1f} POIs/s)'
                    )
                    self.stdout.flush()

            if staging.count() != size:
                raise CommandError('Index count differs from the source count; retry with source writes stopped.')
            existing_names = {item if isinstance(item, str) else item.name for item in client.list_collections()}
            if COLLECTION in existing_names:
                backup = client.get_collection(COLLECTION)
                backup.modify(name=backup_name)
            try:
                staging.modify(name=COLLECTION)
            except Exception:
                if backup:
                    backup.modify(name=COLLECTION)
                raise
        except Exception:
            try:
                client.delete_collection(staging_name)
            except Exception:
                pass
            raise
        if backup:
            client.delete_collection(backup_name)
        total_sec = time.perf_counter() - t0
        self.stdout.write(
            self.style.SUCCESS(f'{COLLECTION}: {size} embeddings rebuilt at {path} in {total_sec:.1f}s (model={model_name})')
        )
