import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import chromadb
from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.places.models import DiaDiem, TinhThanh


class OpenDataTests(TestCase):
    def test_import_checkpoint_and_unique_source_upsert(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            osm = root / 'sample.osm'
            boundary = root / 'boundary.geojson'
            checkpoint = root / 'resume.json'
            osm.write_text(
                '<osm version="0.6"><node id="1" lat="21.0" lon="105.0" version="1">'
                '<tag k="name" v="Coffee fixture"/><tag k="amenity" v="cafe"/></node></osm>',
                encoding='utf-8',
            )
            boundary.write_text(json.dumps({'type': 'FeatureCollection', 'features': [{
                'type': 'Feature', 'properties': {'db_province': 'Fixture Province'},
                'geometry': {'type': 'Polygon', 'coordinates': [[
                    [104, 20], [106, 20], [106, 22], [104, 22], [104, 20],
                ]]},
            }]}), encoding='utf-8')
            args = ['--osm', str(osm), '--boundaries', str(boundary), '--checkpoint', str(checkpoint),
                    '--create-provinces', '--batch-size', '1']
            call_command('import_open_data', *args)
            self.assertEqual(json.loads(checkpoint.read_text())['processed'], 1)
            call_command('import_open_data', *args)
            checkpoint.unlink()
            call_command('import_open_data', *args)
            place = DiaDiem.objects.get(osm_source_id='node/1')
            self.assertEqual(place.loaiDiaDiem, 'nha_hang')
            self.assertEqual(place.maTinhThanh.tenTinhThanh, 'Fixture Province')
            self.assertEqual(DiaDiem.objects.count(), 1)

    def test_rebuild_replaces_stale_ids_and_preserves_index_on_empty_source(self):
        province = TinhThanh.objects.create(tenTinhThanh='Thành phố Hà Nội')
        place = DiaDiem.objects.create(tenDiaDiem='Museum', maTinhThanh=province, loaiDiaDiem='dia_danh')

        def fake_embeddings(self, input):
            return [[1.0, 0.0, 0.0] for _ in input]

        from services.chroma_embeddings import MultilingualOnnxEmbeddingFunction

        with TemporaryDirectory(ignore_cleanup_errors=True) as tmp, patch.object(
            DefaultEmbeddingFunction, '__call__', fake_embeddings
        ), patch.object(
            MultilingualOnnxEmbeddingFunction, '_encode_batch', lambda self, texts, **kw: [[1.0, 0.0, 0.0] for _ in texts]
        ):
            call_command('rebuild_chroma', '--persist-directory', tmp, '--batch-size', '1')
            client = chromadb.PersistentClient(path=tmp)
            collection = client.get_collection('vietnam_places')
            self.assertEqual(collection.get(where={'city_key': 'hanoi'})['ids'], [str(place.pk)])
            place.trangThai = 'inactive'
            place.save(update_fields=['trangThai'])
            with self.assertRaises(CommandError):
                call_command('rebuild_chroma', '--persist-directory', tmp)
            self.assertEqual(client.get_collection('vietnam_places').count(), 1)
            call_command('rebuild_chroma', '--persist-directory', tmp, '--allow-empty')
            self.assertEqual(client.get_collection('vietnam_places').count(), 0)
            self.assertEqual([collection.name for collection in client.list_collections()], ['vietnam_places'])

    def test_export_jsonl_and_import_embeddings_roundtrip(self):
        import gzip
        import numpy as np

        province = TinhThanh.objects.create(tenTinhThanh='Thành phố Đà Nẵng')
        place = DiaDiem.objects.create(
            tenDiaDiem='Cầu Rồng',
            maTinhThanh=province,
            loaiDiaDiem='dia_danh',
            diaChi='Đà Nẵng',
            moTa='Biểu tượng du lịch Đà Nẵng',
            trangThai='active',
        )

        with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            jsonl_path = root / 'pois.jsonl.gz'
            npz_path = root / 'vecs.npz'
            chroma_dir = root / 'chroma'

            call_command('rebuild_chroma', '--export-jsonl', str(jsonl_path))
            self.assertTrue(jsonl_path.exists())
            with gzip.open(jsonl_path, 'rt', encoding='utf-8') as f:
                lines = [json.loads(line) for line in f if line.strip()]
            self.assertEqual(len(lines), 1)
            self.assertEqual(lines[0]['id'], str(place.pk))
            self.assertTrue(lines[0]['text'].startswith('passage: Cầu Rồng'))

            np.savez(
                npz_path,
                ids=np.array([str(place.pk)]),
                embeddings=np.array([[0.6, 0.8, 0.0]], dtype=np.float16),
            )
            call_command(
                'rebuild_chroma',
                '--persist-directory',
                str(chroma_dir),
                '--import-embeddings',
                str(npz_path),
            )
            client = chromadb.PersistentClient(path=str(chroma_dir))
            collection = client.get_collection('vietnam_places')
            self.assertEqual(collection.count(), 1)
            self.assertEqual(collection.get(ids=[str(place.pk)])['ids'], [str(place.pk)])
