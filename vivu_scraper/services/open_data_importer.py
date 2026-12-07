"""Import named OSM POIs from a local extract, using explicit province boundaries."""
import hashlib
import json
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote

import osmium
import requests
from django.db import transaction
from shapely.geometry import Point, shape
from shapely.strtree import STRtree

from apps.places.models import DiaDiem, TinhThanh


CATEGORIES = {'restaurant': 'nha_hang', 'cafe': 'nha_hang',
              'hotel': 'khach_san', 'attraction': 'dia_danh', 'museum': 'dia_danh',
              'gallery': 'dia_danh', 'viewpoint': 'dia_danh', 'guest_house': 'khach_san'}
WRITE_FIELDS = ['tenDiaDiem', 'maTinhThanh', 'loaiDiaDiem', 'viDo', 'kinhDo',
                'diaChi', 'moTa', 'dacDiem', 'lanCapNhatCuoi']


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


class ProvinceIndex:
    def __init__(self, path, create_provinces):
        self.province_ids = []
        geometries = []
        for feature in json.loads(Path(path).read_text(encoding='utf-8-sig'))['features']:
            properties = feature['properties']
            name = properties.get('db_province') or properties.get('name') or properties.get('shapeName')
            if not isinstance(name, str) or not name.strip():
                raise ValueError('Each boundary needs db_province, name or shapeName')
            geom = shape(feature['geometry'])
            if geom.geom_type not in ('Polygon', 'MultiPolygon') or not geom.is_valid or geom.is_empty:
                raise ValueError(f'Invalid polygon for {name}')
            name = unicodedata.normalize('NFC', name.strip())
            province = TinhThanh.objects.filter(tenTinhThanh__iexact=name).first()
            if province is None:
                if not create_provinces:
                    raise ValueError(f'Unknown province {name!r}; set db_province or --create-provinces')
                province, _ = TinhThanh.objects.get_or_create(tenTinhThanh=name)
            self.province_ids.append(province.pk)
            geometries.append(geom)
        if not geometries:
            raise ValueError('No province boundaries found')
        self.tree = STRtree(geometries)

    def lookup(self, lon, lat):
        candidates = {self.province_ids[i] for i in self.tree.query(Point(lon, lat), predicate='covered_by')}
        # An ambiguous boundary is skipped instead of choosing an arbitrary province.
        return next(iter(candidates)) if len(candidates) == 1 else None


class WikipediaSummaries:
    def __init__(self, cache_path, user_agent, limit):
        self.cache_path = cache_path
        self.cache = json.loads(cache_path.read_text(encoding='utf-8')) if cache_path.exists() else {}
        self.remaining = limit
        self.session = requests.Session()
        self.session.headers['User-Agent'] = user_agent

    def get(self, tag):
        if not tag.startswith('vi:') or not tag[3:].strip():
            return {}
        title = tag[3:].strip().replace(' ', '_')
        if title in self.cache:
            return self.cache[title]
        if self.remaining <= 0:
            return {}
        self.remaining -= 1
        time.sleep(1.5)
        response = self.session.get(
            'https://vi.wikipedia.org/api/rest_v1/page/summary/' + quote(title, safe=''),
            timeout=15, allow_redirects=False,
        )
        result = {}
        if response.status_code != 404:
            if response.status_code != 200:
                raise ValueError(f'Wikipedia returned HTTP {response.status_code}; retry after provider guidance')
            data = response.json()
            if data.get('type') == 'standard' and data.get('extract'):
                result = {
                    'summary': data['extract'][:1500],
                    'title': data.get('title', title),
                    'url': 'https://vi.wikipedia.org/wiki/' + quote(title, safe=''),
                    'license': 'CC BY-SA 4.0',
                    'revision': data.get('revision'),
                }
        self.cache[title] = result
        atomic_json(self.cache_path, self.cache)
        return result


class OpenDataImporter(osmium.SimpleHandler):
    def __init__(self, boundaries, checkpoint, source_signature, batch_size, wikipedia=None):
        super().__init__()
        self.boundaries = boundaries
        self.checkpoint = checkpoint
        self.signature = source_signature
        self.batch_size = batch_size
        self.wikipedia = wikipedia
        self.batch = {}
        self.seen = 0
        self.unmapped = 0
        self.processed = 0
        self.resume_at = 0
        if checkpoint.exists():
            state = json.loads(checkpoint.read_text(encoding='utf-8'))
            if state['signature'] != self.signature:
                raise ValueError('Checkpoint belongs to different inputs or database; choose a new checkpoint')
            self.resume_at = state['processed']

    def node(self, node):
        if node.location.valid():
            self.collect('node', node.id, node.tags, node.location.lon, node.location.lat)

    def area(self, area):
        if not (area.tags.get('name:vi') or area.tags.get('name')):
            return
        if not (area.tags.get('amenity') in CATEGORIES or area.tags.get('tourism') in CATEGORIES):
            return
        try:
            geometry = shape(json.loads(osmium.geom.GeoJSONFactory().create_multipolygon(area)))
            point = geometry.representative_point()
        except (RuntimeError, ValueError):
            return
        if not point.is_empty:
            self.collect('way' if area.from_way() else 'relation', area.orig_id(), area.tags, point.x, point.y)

    def collect(self, kind, osm_id, tags, lon, lat):
        name = tags.get('name:vi') or tags.get('name')
        category = CATEGORIES.get(tags.get('amenity')) or CATEGORIES.get(tags.get('tourism'))
        if not name or not name.strip() or not category:
            return
        province = self.boundaries.lookup(lon, lat)
        if province is None:
            self.unmapped += 1
            return
        self.seen += 1
        if self.seen <= self.resume_at:
            return
        source_id = f'{kind}/{osm_id}'
        wiki = {}
        if self.wikipedia and category == 'dia_danh':
            wiki = self.wikipedia.get(tags.get('wikipedia', ''))
        provenance = {'osm': {'url': f'https://www.openstreetmap.org/{source_id}', 'license': 'ODbL 1.0'}}
        if wiki:
            provenance['wikipedia'] = {key: value for key, value in wiki.items() if key != 'summary'}
        self.batch[source_id] = DiaDiem(
            osm_source_id=source_id, tenDiaDiem=unicodedata.normalize('NFC', name.strip())[:255],
            maTinhThanh_id=province, loaiDiaDiem=category, viDo=lat, kinhDo=lon,
            diaChi=(tags.get('addr:street') or tags.get('addr:place') or '')[:500],
            moTa=wiki.get('summary') or tags.get('description:vi') or tags.get('description') or '',
            dacDiem=json.dumps(provenance, ensure_ascii=False),
        )
        if len(self.batch) >= self.batch_size:
            self.flush()

    def flush(self):
        if not self.batch:
            return
        with transaction.atomic():
            DiaDiem.objects.bulk_create(
                list(self.batch.values()), update_conflicts=True,
                unique_fields=['osm_source_id'], update_fields=WRITE_FIELDS,
            )
        self.processed += len(self.batch)
        atomic_json(self.checkpoint, {'signature': self.signature, 'processed': self.seen})
        self.batch.clear()
