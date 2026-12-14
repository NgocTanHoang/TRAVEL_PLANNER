"""Deterministic generator for verified Vi Vu retrieval evaluation dataset (80 queries)."""
from __future__ import annotations

import json
import sqlite3
import unicodedata
from pathlib import Path
from typing import Any


def _fold_accents(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _inject_single_typo(text: str) -> str:
    words = text.split()
    for i, w in enumerate(words):
        if len(w) >= 5 and w.isalpha():
            # Swap two middle characters for a realistic keyboard typo
            mid = len(w) // 2
            words[i] = w[:mid] + w[mid + 1] + w[mid] + w[mid + 2 :]
            return " ".join(words)
    return text


def generate_dataset(sqlite_path: Path, output_path: Path) -> dict[str, Any]:
    conn = sqlite3.connect(str(sqlite_path))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    def _query_rows(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        return cur.execute(sql, params).fetchall()

    dataset: list[dict[str, Any]] = []
    qid = 1

    # 1. Exact landmark / restaurant / hotel lookups (20 queries across diverse provinces)
    exact_candidates = _query_rows(
        """
        SELECT d.maDiaDiem, d.tenDiaDiem, t.tenTinhThanh, d.loaiDiaDiem
        FROM DIADIEM d
        JOIN TINHTHANH t ON d.maTinhThanh = t.maTinhThanh
        WHERE d.trangThai = 'active'
          AND length(d.tenDiaDiem) BETWEEN 10 AND 45
          AND d.danhGiaTrungBinh >= 4.0
        GROUP BY t.tenTinhThanh, d.loaiDiaDiem
        ORDER BY d.danhGiaTrungBinh DESC, d.soLuotDanhGia DESC, d.maDiaDiem ASC
        LIMIT 25
        """
    )
    seen_names: set[str] = set()
    for row in exact_candidates:
        if len(dataset) >= 20:
            break
        name = row["tenDiaDiem"].strip()
        if name.lower() in seen_names:
            continue
        seen_names.add(name.lower())
        dataset.append({
            "id": f"Q{qid:03d}",
            "category": "exact_lookup",
            "query": name,
            "filters": {},
            "relevant_place_ids": [int(row["maDiaDiem"])],
            "notes": f"Exact lookup in {row['tenTinhThanh']}",
        })
        qid += 1

    # 2. Natural-language semantic intent queries (20 queries)
    semantic_specs = [
        ("quán cà phê yên tĩnh có không gian đẹp ở Đà Nẵng", "Thành phố Đà Nẵng", "nha_hang", ("cà phê", "cafe", "coffee")),
        ("phở bò hoặc phở gà ngon tại Hà Nội", "Thành phố Hà Nội", "nha_hang", ("phở",)),
        ("bãi biển đẹp để tắm biển ở Hải Phòng", "Thành phố Hải Phòng", "dia_danh", ("bãi", "biển", "cát bà")),
        ("chùa cổ thanh tịnh tham quan tại Hà Nội", "Thành phố Hà Nội", "dia_danh", ("chùa",)),
        ("bảo tàng lịch sử văn hóa tại Hồ Chí Minh", "Thành phố Hồ Chí Minh", "dia_danh", ("bảo tàng",)),
        ("khách sạn nghỉ dưỡng gần biển ở Khánh Hòa", "Tỉnh Khánh Hòa", "khach_san", ("khách sạn", "resort", "hotel")),
        ("chợ địa phương mua sắm đặc sản ở Cần Thơ", "Thành phố Cần Thơ", "mua_sam", ("chợ",)),
        ("nhà hàng hải sản tươi ngon tại Đà Nẵng", "Thành phố Đà Nẵng", "nha_hang", ("hải sản", "nhà hàng")),
        ("cảnh đẹp thiên nhiên núi rừng ở Hà Giang", "Tỉnh Hà Giang", "dia_danh", ("đèo", "núi", "thác", "hang")),
        ("quán cà phê view đẹp để thư giãn ở Hồ Chí Minh", "Thành phố Hồ Chí Minh", "nha_hang", ("cà phê", "coffee", "cafe")),
        ("khu vui chơi giải trí cho gia đình ở Đà Nẵng", "Thành phố Đà Nẵng", "giai_tri", ("công viên", "khu", "vui chơi")),
        ("địa điểm tham quan nổi tiếng tại Bình Thuận", "Tỉnh Bình Thuận", "dia_danh", ("đồi", "mũi", "bãi", "tháp")),
        ("quán ăn đặc sản địa phương ở An Giang", "Tỉnh An Giang", "nha_hang", ("quán", "cơm", "bún", "phở")),
        ("di tích lịch sử nổi bật tại Điện Biên", "Tỉnh Điện Biên", "dia_danh", ("đồi", "bảo tàng", "tượng", "di tích")),
        ("chùa hoặc đền linh thiêng ở Hà Nam", "Tỉnh Hà Nam", "dia_danh", ("chùa", "đền")),
        ("homestay hoặc khách sạn view đẹp ở Hà Giang", "Tỉnh Hà Giang", "khach_san", ("homestay", "hotel", "khách sạn")),
        ("nhà hàng ăn trưa ngon ở Đồng Nai", "Tỉnh Đồng Nai", "nha_hang", ("nhà hàng", "quán")),
        ("bãi biển và khu nghỉ dưỡng tại Bà Rịa Vũng Tàu", "Tỉnh Bà Rịa - Vũng Tàu", "dia_danh", ("bãi", "biển", "mũi")),
        ("bảo tàng hoặc phòng trưng bày nghệ thuật ở Đà Nẵng", "Thành phố Đà Nẵng", "dia_danh", ("bảo tàng",)),
        ("điểm tham quan thiên nhiên ở Kiên Giang", "Tỉnh Kiên Giang", "dia_danh", ("đảo", "bãi", "vườn", "chùa")),
    ]
    for q_text, prov_name, cat_code, kws in semantic_specs:
        like_clauses = " OR ".join(
            ["(lower(d.tenDiaDiem) LIKE ? OR lower(d.moTa) LIKE ?)"] * len(kws)
        )
        params: list[Any] = [prov_name, cat_code]
        for kw in kws:
            params.extend([f"%{kw}%", f"%{kw}%"])
        rows = _query_rows(
            f"""
            SELECT d.maDiaDiem
            FROM DIADIEM d
            JOIN TINHTHANH t ON d.maTinhThanh = t.maTinhThanh
            WHERE d.trangThai = 'active'
              AND t.tenTinhThanh = ?
              AND d.loaiDiaDiem = ?
              AND ({like_clauses})
            ORDER BY d.danhGiaTrungBinh DESC, d.soLuotDanhGia DESC, d.maDiaDiem ASC
            LIMIT 8
            """,
            tuple(params),
        )
        if not rows:
            rows = _query_rows(
                """
                SELECT d.maDiaDiem
                FROM DIADIEM d
                JOIN TINHTHANH t ON d.maTinhThanh = t.maTinhThanh
                WHERE d.trangThai = 'active' AND t.tenTinhThanh = ? AND d.loaiDiaDiem = ?
                ORDER BY d.danhGiaTrungBinh DESC, d.maDiaDiem ASC
                LIMIT 5
                """,
                (prov_name, cat_code),
            )
        dataset.append({
            "id": f"Q{qid:03d}",
            "category": "semantic_intent",
            "query": q_text,
            "filters": {},
            "relevant_place_ids": [int(r["maDiaDiem"]) for r in rows],
            "notes": f"Semantic intent in {prov_name} ({cat_code})",
        })
        qid += 1

    # 3. Multi-constraint queries (15 queries with province + category + min_rating / max_price / geo radius)
    constraint_specs = [
        ("cà phê ở Đà Nẵng đánh giá cao", "Thành phố Đà Nẵng", "nha_hang", 4.0, None, None, "cà phê"),
        ("khách sạn ở Hà Nội đánh giá trên 4 sao", "Thành phố Hà Nội", "khach_san", 4.0, None, None, "khách sạn"),
        ("nhà hàng ở Hồ Chí Minh ngân sách dưới 200k", "Thành phố Hồ Chí Minh", "nha_hang", 3.5, 200000, None, "nhà hàng"),
        ("bảo tàng tại Hà Nội đánh giá tốt", "Thành phố Hà Nội", "dia_danh", 4.0, None, None, "bảo tàng"),
        ("quán ăn hải sản ở Hải Phòng giá hợp lý", "Thành phố Hải Phòng", "nha_hang", 4.0, 300000, None, "hải sản"),
        ("chùa ở Đà Nẵng yên tĩnh đánh giá cao", "Thành phố Đà Nẵng", "dia_danh", 4.0, None, None, "chùa"),
        ("khách sạn gần biển ở Khánh Hòa chất lượng cao", "Tỉnh Khánh Hòa", "khach_san", 4.0, None, None, "khách sạn"),
        ("chợ đặc sản ở Cần Thơ mua sắm", "Thành phố Cần Thơ", "mua_sam", 3.5, None, None, "chợ"),
        ("công viên giải trí ở Hồ Chí Minh", "Thành phố Hồ Chí Minh", "giai_tri", 3.5, None, None, "công viên"),
        ("quán phở ngon ở Hà Nội", "Thành phố Hà Nội", "nha_hang", 4.0, 200000, None, "phở"),
        ("địa điểm tham quan gần trung tâm Đà Nẵng trong bán kính 15km", "Thành phố Đà Nẵng", "dia_danh", 4.0, None, (16.0544, 108.2022, 15.0), "biển"),
        ("nhà hàng gần trung tâm Hà Nội trong bán kính 10km", "Thành phố Hà Nội", "nha_hang", 4.0, None, (21.0285, 105.8542, 10.0), "cà phê"),
        ("địa điểm gần trung tâm Hồ Chí Minh bán kính 12km", "Thành phố Hồ Chí Minh", "dia_danh", 4.0, None, (10.7769, 106.7009, 12.0), "bảo tàng"),
        ("khách sạn gần trung tâm Hải Phòng bán kính 20km", "Thành phố Hải Phòng", "khach_san", 4.0, None, (20.8449, 106.6881, 20.0), "khách sạn"),
        ("quán ăn ở Bình Thuận đánh giá tốt", "Tỉnh Bình Thuận", "nha_hang", 4.0, None, None, "quán"),
    ]
    for q_text, prov_name, cat_code, min_r, max_p, geo, kw in constraint_specs:
        sql = """
            SELECT d.maDiaDiem, d.viDo, d.kinhDo
            FROM DIADIEM d
            JOIN TINHTHANH t ON d.maTinhThanh = t.maTinhThanh
            WHERE d.trangThai = 'active'
              AND t.tenTinhThanh = ?
              AND d.loaiDiaDiem = ?
              AND d.danhGiaTrungBinh >= ?
              AND (lower(d.tenDiaDiem) LIKE ? OR lower(d.moTa) LIKE ?)
        """
        q_params: list[Any] = [prov_name, cat_code, min_r, f"%{kw}%", f"%{kw}%"]
        if max_p is not None:
            sql += " AND (d.giaVe IS NULL OR d.giaVe <= ?)"
            q_params.append(max_p)
        sql += " ORDER BY d.danhGiaTrungBinh DESC, d.soLuotDanhGia DESC, d.maDiaDiem ASC LIMIT 20"
        rows = _query_rows(sql, tuple(q_params))

        rel_ids: list[int] = []
        if geo is not None:
            import math
            clat, clng, rad = geo
            for r in rows:
                if r["viDo"] is None or r["kinhDo"] is None:
                    continue
                dphi = math.radians(r["viDo"] - clat)
                dlam = math.radians(r["kinhDo"] - clng)
                a = math.sin(dphi / 2) ** 2 + math.cos(math.radians(clat)) * math.cos(math.radians(r["viDo"])) * math.sin(dlam / 2) ** 2
                dist = 12742.0 * math.asin(min(1.0, math.sqrt(a)))
                if dist <= rad:
                    rel_ids.append(int(r["maDiaDiem"]))
                if len(rel_ids) >= 8:
                    break
        else:
            rel_ids = [int(r["maDiaDiem"]) for r in rows[:8]]

        if not rel_ids:
            fb_sql = """
                SELECT d.maDiaDiem, d.viDo, d.kinhDo
                FROM DIADIEM d
                JOIN TINHTHANH t ON d.maTinhThanh = t.maTinhThanh
                WHERE d.trangThai = 'active'
                  AND t.tenTinhThanh = ?
                  AND d.loaiDiaDiem = ?
                  AND d.danhGiaTrungBinh >= ?
                ORDER BY d.danhGiaTrungBinh DESC, d.soLuotDanhGia DESC, d.maDiaDiem ASC
                LIMIT 25
            """
            fb_rows = _query_rows(fb_sql, (prov_name, cat_code, min_r))
            if geo is not None:
                import math
                clat, clng, rad = geo
                for r in fb_rows:
                    if r["viDo"] is None or r["kinhDo"] is None:
                        continue
                    dphi = math.radians(r["viDo"] - clat)
                    dlam = math.radians(r["kinhDo"] - clng)
                    a = math.sin(dphi / 2) ** 2 + math.cos(math.radians(clat)) * math.cos(math.radians(r["viDo"])) * math.sin(dlam / 2) ** 2
                    dist = 12742.0 * math.asin(min(1.0, math.sqrt(a)))
                    if dist <= rad:
                        rel_ids.append(int(r["maDiaDiem"]))
                    if len(rel_ids) >= 8:
                        break
            else:
                rel_ids = [int(r["maDiaDiem"]) for r in fb_rows[:8]]

        filt: dict[str, Any] = {
            "province": prov_name,
            "category": cat_code,
            "min_rating": min_r,
        }
        if max_p is not None:
            filt["max_price_vnd"] = max_p
        if geo is not None:
            filt["lat"] = geo[0]
            filt["lng"] = geo[1]
            filt["radius_km"] = geo[2]

        dataset.append({
            "id": f"Q{qid:03d}",
            "category": "multi_constraint",
            "query": q_text,
            "filters": filt,
            "relevant_place_ids": rel_ids,
            "notes": f"Multi-constraint in {prov_name}",
        })
        qid += 1

    # 4. Unaccented Vietnamese & typo-tolerant queries (15 queries)
    typo_candidates = _query_rows(
        """
        SELECT d.maDiaDiem, d.tenDiaDiem, t.tenTinhThanh
        FROM DIADIEM d
        JOIN TINHTHANH t ON d.maTinhThanh = t.maTinhThanh
        WHERE d.trangThai = 'active'
          AND length(d.tenDiaDiem) BETWEEN 12 AND 40
          AND d.danhGiaTrungBinh >= 4.2
        ORDER BY d.soLuotDanhGia DESC, d.maDiaDiem ASC
        LIMIT 60
        """
    )
    typo_count = 0
    for idx, row in enumerate(typo_candidates):
        if typo_count >= 15:
            break
        name = row["tenDiaDiem"].strip()
        if name.lower() in seen_names:
            continue
        seen_names.add(name.lower())
        folded_name = _fold_accents(name).lower()
        q_variant = _inject_single_typo(folded_name) if idx % 3 == 0 else folded_name
        dataset.append({
            "id": f"Q{qid:03d}",
            "category": "unaccented_typo",
            "query": q_variant,
            "filters": {},
            "relevant_place_ids": [int(row["maDiaDiem"])],
            "notes": f"Unaccented/typo variant of '{name}'",
        })
        qid += 1
        typo_count += 1

    # 5. Edge cases / out-of-scope / nonexistent locations (10 queries)
    edge_queries = [
        "Lâu đài băng tuyết ở Nam Cực",
        "Quán phở trên mặt trăng",
        "Tháp Eiffel trung tâm Paris Pháp",
        "Hồ Loch Ness ở Scotland",
        "Bảo tàng khủng long Sao Hỏa",
        "Khách sạn dưới đáy đại dương Atlantis",
        "Cầu Cổng Vàng San Francisco California",
        "Đấu trường La Mã Colosseum Rome",
        "Núi Phú Sĩ Nhật Bản trượt tuyết",
        "Sòng bạc Las Vegas Nevada",
    ]
    for eq in edge_queries:
        dataset.append({
            "id": f"Q{qid:03d}",
            "category": "edge_out_of_scope",
            "query": eq,
            "filters": {},
            "relevant_place_ids": [],
            "notes": "Out-of-scope query; expected empty / low-confidence rejection",
        })
        qid += 1

    # Strict verification: every ground-truth ID must exist in active SQLite
    all_gt_ids = {pid for item in dataset for pid in item["relevant_place_ids"]}
    if all_gt_ids:
        placeholders = ",".join("?" for _ in all_gt_ids)
        found = {
            r[0]
            for r in cur.execute(
                f"SELECT maDiaDiem FROM DIADIEM WHERE trangThai = 'active' AND maDiaDiem IN ({placeholders})",
                sorted(all_gt_ids),
            ).fetchall()
        }
        missing = all_gt_ids - found
        if missing:
            raise ValueError(f"Ground truth IDs missing from active SQLite: {missing}")

    conn.close()

    payload = {
        "version": "1.0",
        "description": "Curated Vietnamese travel retrieval evaluation dataset grounded against vivudb.sqlite3",
        "total_queries": len(dataset),
        "queries": dataset,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    res = generate_dataset(root / "vivudb.sqlite3", root / "evaluation" / "eval_dataset.json")
    print(f"Generated {res['total_queries']} verified queries")
