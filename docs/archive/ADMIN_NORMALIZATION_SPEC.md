## VI VU REPOSITORY GUARDRAILS (MANDATORY)
- Always run Django commands inside `.venv` with:
  `DATABASE_ENGINE=django.db.backends.sqlite3`, `SQLITE_DB_PATH=vivu_backend/vivudb.sqlite3`, `CHROMA_HOST=`, `CHROMA_PERSIST_DIRECTORY=vivu_backend/vector_db`, `REDIS_URL=`, `DEBUG=True`, `DJANGO_SECRET_KEY=local-dev-secret-key`.
- Do NOT bulk-scrape `.gov.vn` portals. If live verification of post-2025 administrative status changes (e.g., Đồng Nai, Quảng Ninh, Bắc Ninh municipality status) is unavailable in this environment, lock to the verified 2025 34-unit baseline, do NOT guess, and document the verification limitation explicitly.
- Reuse existing `TINHTHANH` (34 rows) and `DIADIEM` (`dacDiem` JSON field) wherever possible instead of adding unnecessary columns that break existing serializers or tests.
- Backups and audit/dry-run JSON reports must be written to a gitignored folder `vivu_backend/data_staging/admin_audit/`.

---

# Vi Vu — Administrative Data Audit, Normalization and Selective Migration

## 1. Role and objective

Act as a Senior Geospatial Data Engineer, Django Backend Engineer, and Data Quality Engineer.

Inspect the entire Vi Vu repository and implement a safe, accurate, versioned Vietnamese administrative data normalization system.

The objective is to ensure that all existing and newly imported POI records comply with the latest officially recognized Vietnamese administrative divisions while preserving valid historical information, existing relationships, and correctly normalized data.

This is a selective data correction task, not a destructive database rebuild.

**Core principle: Audit first, preserve correct data, and update only fields that actually require correction.**

Do not stop at generating recommendations. After completing the audit, implementing safeguards, and validating the migration plan, execute the safe corrections and verify the results.

---

## 2. Inspect the existing project

Before making any changes, inspect:

- Django models and migrations.
- SQLite database: `vivu_backend/vivudb.sqlite3`.
- Existing `TINHTHANH` and `DIADIEM` tables.
- Existing province mapping utilities.
- Address normalization services.
- Data ingestion and scraping scripts.
- Geocoding and reverse-geocoding services.
- Search and recommendation services.
- RAG retrieval pipeline.
- AI Agent tools.
- Trip planning and route optimization services.
- ChromaDB collections or Qdrant collections, depending on the current implementation.
- Evaluation datasets and benchmark scripts.
- Frontend province selectors, filters, search fields, and administrative labels.
- Existing tests, documentation, and configuration files.

Determine whether administrative normalization functionality already exists.

Reuse and improve existing implementations instead of creating duplicate services, redundant tables, or conflicting mapping dictionaries.

Do not assume that previously reported database statistics are still accurate. Recalculate them directly.

---

## 3. Verify the latest official administrative data

Retrieve and verify the latest Vietnamese administrative division information available at execution time.

Prioritize:

- National Statistics Office administrative directory: https://danhmuchanhchinh.nso.gov.vn/
- Official National Assembly resolutions.
- Government legal document portals.
- Official administrative codes and boundary datasets.

Use the 2025 restructuring from 63 to 34 province-level administrative units as the historical baseline.

Also investigate all subsequent administrative changes, including provinces that may have become centrally governed municipalities after the 2025 restructuring.

Specifically verify:

- Thừa Thiên Huế → Thành phố Huế.
- The latest administrative status of Đồng Nai.
- The latest administrative status of Quảng Ninh.
- The latest administrative status of Bắc Ninh.
- Any other administrative changes effective at execution time.

Do not treat previously supplied dates, administrative types, province counts, or resolution numbers as automatically correct.

Distinguish between:

- Proposed administrative changes.
- Approved administrative changes.
- Officially effective administrative changes.

Only apply changes that are legally effective.

Record official sources, resolution identifiers, effective dates, retrieval dates, and administrative dataset versions.

If official sources cannot be accessed or verified, report the limitation and do not guess.

---

## 4. Historical 63-to-34 province mapping

Use the following historical grouping as the initial mapping baseline. Verify it against official sources before applying it.

| Current province-level name | Historical province-level names |
|---|---|
| Hà Nội | Hà Nội |
| Cao Bằng | Cao Bằng |
| Tuyên Quang | Tuyên Quang, Hà Giang |
| Điện Biên | Điện Biên |
| Lai Châu | Lai Châu |
| Sơn La | Sơn La |
| Lào Cai | Lào Cai, Yên Bái |
| Thái Nguyên | Thái Nguyên, Bắc Kạn |
| Lạng Sơn | Lạng Sơn |
| Quảng Ninh | Quảng Ninh |
| Bắc Ninh | Bắc Ninh, Bắc Giang |
| Phú Thọ | Phú Thọ, Vĩnh Phúc, Hòa Bình |
| Hải Phòng | Hải Phòng, Hải Dương |
| Hưng Yên | Hưng Yên, Thái Bình |
| Ninh Bình | Ninh Bình, Hà Nam, Nam Định |
| Thanh Hóa | Thanh Hóa |
| Nghệ An | Nghệ An |
| Hà Tĩnh | Hà Tĩnh |
| Quảng Trị | Quảng Trị, Quảng Bình |
| Huế | Thừa Thiên Huế |
| Đà Nẵng | Đà Nẵng, Quảng Nam |
| Quảng Ngãi | Quảng Ngãi, Kon Tum |
| Gia Lai | Gia Lai, Bình Định |
| Khánh Hòa | Khánh Hòa, Ninh Thuận |
| Đắk Lắk | Đắk Lắk, Phú Yên |
| Lâm Đồng | Lâm Đồng, Đắk Nông, Bình Thuận |
| Đồng Nai | Đồng Nai, Bình Phước |
| Hồ Chí Minh | Hồ Chí Minh, Bình Dương, Bà Rịa - Vũng Tàu |
| Tây Ninh | Tây Ninh, Long An |
| Đồng Tháp | Đồng Tháp, Tiền Giang |
| Vĩnh Long | Vĩnh Long, Bến Tre, Trà Vinh |
| An Giang | An Giang, Kiên Giang |
| Cần Thơ | Cần Thơ, Hậu Giang, Sóc Trăng |
| Cà Mau | Cà Mau, Bạc Liêu |

Maintain a single authoritative, versioned mapping dataset.

Support historical names, current names, official codes, Vietnamese names without accents, common spelling variants, and administrative prefixes.

Do not confuse internal Django primary keys with official administrative codes.

Store official administrative codes as strings to preserve leading zeros.

---

## 5. Mandatory selective update policy

Every existing record must be evaluated individually.

Classify each record into one of the following categories:

| Classification | Required action |
|---|---|
| `VALID_UNCHANGED` | Preserve the entire record |
| `PROVINCE_MAPPING_REQUIRED` | Update outdated province references |
| `ADMIN_TYPE_UPDATE_REQUIRED` | Update administrative type only |
| `ADDRESS_UPDATE_REQUIRED` | Update verified outdated address components |
| `METADATA_SYNC_REQUIRED` | Synchronize outdated vector metadata |
| `MISSING_ADMIN_DATA` | Populate only verified missing fields |
| `COORDINATE_CONFLICT` | Flag for verification |
| `AMBIGUOUS_MAPPING` | Preserve and queue for manual review |
| `INVALID_SOURCE_DATA` | Flag and investigate without fabrication |

### Rule A — Correct data must remain unchanged

If a POI already belongs to the correct current province, has the correct administrative type, and contains valid address information:

- Do not rewrite its province name.
- Do not change its foreign key.
- Do not rewrite its address.
- Do not regenerate its description.
- Do not modify its coordinates.
- Do not regenerate its embedding.
- Do not update its modification timestamp unnecessarily.
- Do not delete and recreate the record.

Avoid unnecessary database writes.

### Rule B — Same province name after restructuring

Example:

- Historical province: Đồng Nai.
- Current province-level name: Đồng Nai.

If the existing province reference already points to the correct canonical Đồng Nai record, preserve that reference.

If the officially effective administrative type has changed from province to centrally governed municipality, update only the administrative type and outdated administrative prefixes where applicable.

Do not replace every occurrence of the text "Đồng Nai" throughout the repository.

Do not rewrite valid descriptions, POI names, historical addresses, or unrelated text.

### Rule C — Historical province merged into another province

Example:

- Historical province: Bình Phước.
- Current province-level name: Đồng Nai.

If the POI is still assigned to the obsolete Bình Phước administrative record:

- Update its current province foreign key.
- Preserve Bình Phước as historical administrative information when supported by the source.
- Update the current address only where the mapping is verified.
- Preserve the original source address.
- Synchronize affected vector metadata.

Do not modify the POI's primary key, name, coordinates, images, ratings, or unrelated attributes.

### Rule D — Province mapping is correct but address text is outdated

Example:

- Current province reference: Lâm Đồng.
- Existing source address: Phan Thiết, Bình Thuận.

The province foreign key is already correct.

Preserve the existing foreign key.

Record Bình Thuận as the historical province.

Normalize the current province component to Lâm Đồng.

Do not invent a current commune or ward name if the exact lower-level administrative mapping cannot be verified.

### Rule E — Province becomes a municipality

If a province officially becomes a centrally governed municipality without requiring a change to its canonical identity:

- Preserve the existing internal primary key.
- Preserve the province name where unchanged.
- Update `administrative_type`.
- Update the official full name.
- Update outdated prefixes in verified current-address fields.
- Preserve historical administrative information.
- Update affected UI labels and vector metadata.

Do not recreate the entire province record solely because its administrative type changes.

### Rule F — Address and coordinates conflict

If textual administrative information conflicts with geographic coordinates:

- Do not blindly trust either source.
- Compare against verified administrative boundaries.
- Check source provenance and coordinate quality.
- Record the conflict.
- Resolve automatically only when sufficient reliable evidence exists.
- Otherwise, preserve the record and mark it for manual review.

Never move a POI to a different location simply to make its coordinates match an expected province.

---

## 6. Preserve original data and historical addresses

Inspect the existing schema before introducing new fields.

Where appropriate, reuse or introduce equivalent fields for:

- `address_raw`
- `address_current`
- `legacy_province`
- `legacy_district`
- `legacy_commune`
- `official_province_code`
- `administrative_type`
- `administrative_version`
- `normalization_status`
- `normalization_confidence`
- `source`
- `verified_at`

These are conceptual requirements, not mandatory new columns.

Use existing fields or structured metadata when they already satisfy the requirements.

Do not fabricate historical province information for records imported after administrative restructuring.

A POI currently located in Đồng Nai must not automatically be assigned Đồng Nai as its historical province. It could have belonged to Bình Phước.

Only assign historical administrative information when supported by:

- Original source addresses.
- Historical administrative codes.
- Verified historical geographic boundaries.
- Reliable source metadata.

Preserve historical addresses for search compatibility, data provenance, and future audits.

---

## 7. Commune, ward, district and special-zone normalization

Vietnamese address normalization must not stop at province-level mapping.

Investigate the latest officially effective administrative structure, including:

- Xã.
- Phường.
- Đặc khu.
- Historical districts.
- Historical district-level cities.
- Historical towns.
- Merged or renamed commune-level units.

Use official administrative mapping datasets whenever available.

Implement address normalization at the most precise verified administrative level.

Do not assume that replacing an old province name automatically produces a fully correct current address.

Do not blindly remove historical district names.

If a current commune-level address cannot be resolved:

- Preserve the original address.
- Store the verified province-level result.
- Mark the remaining address as partially normalized.
- Record the unresolved components.

Never fabricate commune names, ward names, street addresses, or administrative codes.

---

## 8. Separate administrative geography from tourism geography

Vi Vu is a travel planning platform, not merely an administrative directory.

Preserve independent tourism destinations and historical geographic identities.

Examples:

| Tourism destination | Historical province | Current province-level name |
|---|---|---|
| Đà Lạt | Lâm Đồng | Lâm Đồng |
| Phan Thiết | Bình Thuận | Lâm Đồng |
| Mũi Né | Bình Thuận | Lâm Đồng |
| Gia Nghĩa | Đắk Nông | Lâm Đồng |
| Hội An | Quảng Nam | Đà Nẵng |
| Vũng Tàu | Bà Rịa - Vũng Tàu | Hồ Chí Minh |
| Phú Quốc | Kiên Giang | An Giang |
| Quy Nhơn | Bình Định | Gia Lai |
| Tuy Hòa | Phú Yên | Đắk Lắk |
| Nha Trang | Khánh Hòa | Khánh Hòa |
| Hà Giang | Hà Giang | Tuyên Quang |
| Đồng Xoài | Bình Phước | Đồng Nai |
| Biên Hòa | Đồng Nai | Đồng Nai |

Do not rename tourism destinations simply because their administrative province has changed.

For example:

- A request for Đà Lạt must not retrieve POIs across the entire expanded Lâm Đồng province.
- A request for Vũng Tàu must not retrieve unrelated POIs in central Hồ Chí Minh City.
- A request for Hà Giang must not automatically retrieve unrelated destinations across Tuyên Quang.
- A request for Bình Dương should still resolve to the historical Bình Dương geographic area.

Use destination aliases, historical boundaries, geographic polygons, bounding boxes, and distance constraints where appropriate.

Inspect whether the project already implements destination-level filtering before introducing additional models or services.

---

## 9. Coordinate validation and spatial consistency

Audit all existing POI coordinates.

Detect:

- Null coordinates.
- Zero coordinates.
- Invalid latitude or longitude.
- Reversed latitude and longitude.
- Coordinates outside valid geographic boundaries.
- Coordinates inconsistent with the assigned province.
- Coordinates inconsistent with the historical province.
- Duplicate or suspiciously repeated coordinates.

Use verified administrative polygons and point-in-polygon validation when available.

Do not use a simple mainland bounding box as the sole validation criterion, because legitimate Vietnamese islands and offshore territories may fall outside simplified bounds.

Do not automatically delete invalid POIs.

Exclude unresolved invalid coordinates from routing and distance-based recommendations until verified.

Keep administrative validity and routing eligibility as separate concepts.

---

## 10. Data quality and provenance

Administrative normalization must not introduce fabricated data.

Do not:

- Generate fake ratings or reviews.
- Replace missing prices with invented values.
- Interpret an unknown price as free admission.
- Invent opening hours.
- Generate fake contact details.
- Invent coordinates.
- Replace verified descriptions with generic AI-generated descriptions.
- Change image URLs without evidence.
- Remove legitimate POIs merely because their data is incomplete.

Preserve all verified information.

If a field is missing, populate it only from reliable and permitted sources.

Keep unknown values distinguishable from actual zero values.

Record provenance for every corrected or newly enriched field where practical.

---

## 11. Vector database synchronization

Inspect the actual vector database currently used by Vi Vu.

The relational database must remain the canonical source of truth.

Compare vector records against the corresponding `DIADIEM` records.

Detect:

- Outdated province names.
- Incorrect province codes.
- Outdated administrative types.
- Historical province metadata.
- Incorrect destination metadata.
- Invalid coordinates.
- Orphaned vectors.
- Missing vectors.
- Duplicate vector IDs.
- Stale embedding source documents.

Apply selective synchronization:

| Change | Required vector operation |
|---|---|
| No data change | No operation |
| Metadata-only change | Update metadata only |
| Embedding source text changed | Re-embed affected record |
| Missing eligible vector | Generate missing vector |
| Invalid or orphaned vector | Flag and apply verified cleanup policy |
| Unresolved administrative conflict | Preserve and flag or exclude from retrieval as appropriate |

Do not rebuild the entire vector collection unnecessarily.

Preserve existing vector IDs and POI relationships.

Inspect how province names and addresses are included in the embedding source text before deciding whether re-embedding is necessary.

For Qdrant, use payload updates when only metadata changes.

For ChromaDB, use supported metadata update operations without regenerating embeddings when unnecessary.

Verify synchronization after migration.

---

## 12. Search, RAG and AI Agent compatibility

Inspect and update all affected components:

- Province resolution.
- Destination resolution.
- Semantic retrieval.
- Keyword retrieval.
- Hybrid retrieval.
- Geographic filtering.
- Recommendation services.
- AI Agent tool parameters.
- Trip planning.
- Route optimization.
- Budget estimation.
- Explore map filters.
- Province selectors.
- Frontend administrative labels.

Support both historical and current administrative names.

Do not rely exclusively on LLM prompting to resolve administrative names.

Implement deterministic administrative resolution before retrieval whenever possible.

Preserve backward compatibility with existing saved trips, API requests, evaluation queries, and user preferences.

Historical province names should remain valid search aliases but must not appear as independent current province-level administrative units in official current-province selectors.

---

## 13. Migration safety

Before executing database changes:

1. Inspect Git status and existing uncommitted changes.
2. Do not overwrite unrelated user modifications.
3. Create a verified database backup.
4. Back up affected vector collections or create recoverable snapshots.
5. Generate a read-only administrative audit.
6. Generate a field-level dry-run migration report.
7. Verify official administrative sources.
8. Validate the migration plan on an isolated database copy.
9. Run relevant tests before modifying the main database.
10. Execute only validated, deterministic corrections.
11. Run post-migration validation and regression tests.

Use database transactions where supported.

Implement rollback and recovery procedures.

Do not delete existing database tables or recreate the database from scratch.

Preserve:

- POI primary keys.
- Province primary keys where canonical identities remain valid.
- Foreign key relationships.
- Existing user accounts.
- Saved trips.
- Itinerary-place relationships.
- Favorites.
- Reviews.
- Images.
- Evaluation references.
- Existing API contracts.

Do not perform unrelated cleanup, dependency upgrades, architecture rewrites, or frontend redesigns.

---

## 14. Idempotent normalization pipeline

The administrative normalization process must be idempotent.

Running it multiple times against already normalized data must not produce unnecessary changes.

Implement or extend a Django management command following existing project conventions.

Example interface:

```bash
python manage.py normalize_administrative_data --audit
python manage.py normalize_administrative_data --dry-run
python manage.py normalize_administrative_data --apply
python manage.py normalize_administrative_data --verify
```

Use existing command names if equivalent functionality already exists.

The default execution mode must be read-only.

Require explicit apply mode for persistent changes.

After successful normalization, running dry-run again against the same administrative dataset version should report zero pending deterministic corrections.

Do not count unresolved manual-review records as successfully normalized.

Ensure that future imported POIs pass through the same normalization and validation pipeline.

Avoid one-time hardcoded SQL fixes that cannot be reproduced.

---

## 15. Required tests

Add or update tests covering:

- Complete historical 63-to-34 province mapping.
- Official administrative code uniqueness.
- Current administrative type verification.
- Historical and current province aliases.
- Vietnamese accent-insensitive matching.
- Same-name province preservation.
- Province-to-municipality conversion.
- Province foreign key correction.
- Preservation of correct foreign keys.
- Preservation of correct addresses.
- Preservation of historical addresses.
- Commune-level ambiguity handling.
- Coordinate conflict detection.
- Invalid coordinate handling.
- Tourism destination isolation.
- Metadata-only vector updates.
- Selective re-embedding.
- Migration rollback.
- Idempotency.
- Existing API compatibility.
- Existing itinerary and retrieval behavior.

Explicitly test that valid records are not modified.

Compare pre-migration and post-migration values for all unrelated fields.

Run:

```bash
python manage.py check
python manage.py test
```

Also run the existing retrieval, RAG, AI Agent, and route-planning benchmarks where available.

Do not claim that tests passed unless they were actually executed successfully.

---

## 16. Required audit and migration reports

Generate a detailed report containing:

### Administrative baseline

- Official administrative dataset version.
- Official effective date.
- Current province-level unit count.
- Province count.
- Centrally governed municipality count.
- Official sources.
- Historical mapping coverage.

### Existing database audit

- Total POIs.
- Correct and unchanged POIs.
- POIs requiring province correction.
- POIs requiring administrative type correction.
- POIs requiring address correction.
- POIs requiring missing metadata enrichment.
- POIs with coordinate conflicts.
- Ambiguous records.
- Invalid source records.

### Field-level change log

For every modified record, record:

- POI ID.
- POI name.
- Modified field.
- Previous value.
- New value.
- Reason for modification.
- Source of verification.
- Administrative dataset version.
- Resolution method.

### Vector synchronization report

- Total vectors before migration.
- Total vectors after migration.
- Unchanged vectors.
- Metadata-only updates.
- Re-embedded records.
- Missing vectors.
- Orphaned vectors.
- Unresolved inconsistencies.

### Regression and safety report

- Database integrity.
- Foreign key integrity.
- Existing tests before migration.
- Existing tests after migration.
- Retrieval benchmark comparison.
- Route-planning benchmark comparison.
- Idempotency verification.
- Backup and rollback locations.
- Remaining limitations.

Export machine-readable JSON or CSV reports alongside a concise Markdown summary.

Do not expose credentials, API keys, private user information, or sensitive configuration values in reports.

---

## 17. Deliverables

Deliver:

1. Verified and versioned administrative mapping dataset.
2. Reusable administrative normalization service.
3. Selective database migration implementation.
4. Administrative normalization management command.
5. Updated data ingestion validation.
6. Historical and current address compatibility.
7. Updated search, RAG, and AI Agent integration where required.
8. Selective vector database synchronization.
9. Unit and integration tests.
10. Before-and-after data quality reports.
11. Field-level migration change log.
12. Technical documentation and rollback instructions.

Keep the implementation consistent with the existing repository architecture and naming conventions.

---

## 18. Final acceptance criteria

The task is complete only when:

- All current administrative units match verified official information.
- Historical province names resolve correctly.
- Already correct records remain unchanged.
- Only verified outdated or incorrect fields are modified.
- Historical addresses remain available.
- Existing POI primary keys remain intact.
- Existing foreign key relationships remain valid.
- No new fabricated data is introduced.
- Ambiguous records are reported rather than guessed.
- Tourism destinations remain geographically meaningful.
- Vector metadata is consistent with canonical database records.
- Unnecessary re-embedding is avoided.
- Existing functionality continues to operate.
- The normalization process is reproducible and idempotent.
- All actual changes and remaining limitations are documented.

**Start by inspecting the repository and performing a read-only audit. Then verify the official administrative dataset, implement the smallest necessary changes, validate them on an isolated database copy, and execute the safe selective migration.**

**Do not modify data simply for the sake of standardization. If a field is already correct, leave it untouched.**
