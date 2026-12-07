"""Count local SQLite snapshots without opening Django or mutating Chroma."""
import argparse
import json
import sqlite3
from pathlib import Path
from datetime import datetime, timezone


def count_snapshot(path, chroma=False):
    path = Path(path).resolve(strict=True)
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as connection:
        if chroma:
            return {'path': str(path), 'collections': [r[0] for r in connection.execute(
                'SELECT name FROM collections ORDER BY name')],
                'embedding_rows': connection.execute('SELECT COUNT(*) FROM embeddings').fetchone()[0]}
        counts = {}
        for table in ('DIADIEM', 'TINHTHANH', 'HINHANHDIADIEM', 'LICHTRINH'):
            counts[table] = connection.execute('SELECT COUNT(*) FROM "' + table + '"').fetchone()[0]
        counts['DIADIEM_active'] = connection.execute(
            "SELECT COUNT(*) FROM DIADIEM WHERE trangThai='active'").fetchone()[0]
        counts['DIADIEM_by_category'] = dict(connection.execute(
            'SELECT loaiDiaDiem, COUNT(*) FROM DIADIEM GROUP BY loaiDiaDiem ORDER BY loaiDiaDiem'
        ))
        counts['DIADIEM_active_by_category'] = dict(connection.execute(
            "SELECT loaiDiaDiem, COUNT(*) FROM DIADIEM WHERE trangThai='active' GROUP BY loaiDiaDiem ORDER BY loaiDiaDiem"
        ))
        return {'path': str(path), 'counts': counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sqlite', required=True)
    parser.add_argument('--chroma-sqlite', action='append', default=[])
    args = parser.parse_args()
    print(json.dumps({'measured_at_utc': datetime.now(timezone.utc).isoformat(),
                     'relational': count_snapshot(args.sqlite),
                     'vectors': [count_snapshot(p, chroma=True) for p in args.chroma_sqlite]},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
