# Vi Vu · Vietnam Travel Planner

Vi Vu turns a destination, dates, travel preferences and budget into a day-by-day itinerary. It combines POI retrieval, travel and cost estimates, and a structured plan that the browser can stream and the user can save.

```mermaid
flowchart LR
    Browser -->|Wizard, chat, SSE| API[Django REST Framework]
    API --> Graph[LangGraph]
    Graph --> DB[(PostgreSQL or SQLite)]
    Graph --> Chroma[(Chroma POI index)]
    API --> Redis[(Redis run state and cache)]
    Graph --> Planning[Validated Pydantic itinerary]
    Planning --> API
    OSM[Local OpenStreetMap extract] -->|import_open_data| DB
    DB -->|rebuild_chroma| Chroma
```

The graph runs transport, optional flight lookup, accommodation, activities, budgeting and planning. Planning can use Groq, Gemini, OpenRouter or OpenAI and falls back to a rule-based itinerary. Django templates and browser JavaScript drive the wizard. In containers, Gunicorn runs Django ASGI using Uvicorn workers.

## Verified data

Read-only counts measured on 7 December 2026 at 22:39 Vietnam time. The project snapshots and the isolated import demonstration are separate databases.

| Snapshot | Provinces | POIs | Active POIs | Itineraries | Chroma embedding rows |
| --- | ---: | ---: | ---: | ---: | ---: |
| Existing local SQLite and legacy Chroma directory | 34 | 20,760 | 20,752 | 61 | 15,603 |
| Default local Chroma directory `vector_db_data` | — | — | — | — | 0 |
| Isolated open-data sample | 63 boundary records | 113 | 113 | 0 | 113 |

The sample used two OpenStreetMap extracts in Hà Nội and Hồ Chí Minh City. It produced 5 attractions, 42 accommodation POIs and 66 food POIs, including cafés. An earlier enrichment run added a Vietnamese Wikipedia summary to one landmark. The latest verification used cached OSM extracts and the local embedding model. Replaying the Hồ Chí Minh City checkpoint processed zero additional POIs. A PBF replay kept 113 records, and a city-filtered retrieval returned three Hà Nội POIs. The 63 rows identify the historical boundary catalog loaded for the sample. POIs were imported in two cities.

To measure an existing database and its local Chroma index:

```bash
python vivu_backend/scripts/count_local_records.py --sqlite vivu_backend/vivudb.sqlite3 --chroma-sqlite vector_db_data/chroma.sqlite3
```

## Local setup

Python 3.11 is used by CI and Docker. The following commands start a new local instance from the repository root on PowerShell.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set these values in the copied `.env`. Paste the generated value for `DJANGO_SECRET_KEY`.

```dotenv
DJANGO_SECRET_KEY=change_me_in_production
DEBUG=True
DATABASE_ENGINE=django.db.backends.sqlite3
SQLITE_DB_PATH=vivu_backend/vivudb.sqlite3
CHROMA_HOST=
CHROMA_PERSIST_DIRECTORY=vivu_backend/vector_db
```

Use an absolute `SQLITE_DB_PATH` if you launch Django from a different working directory. Create the schema, import POIs as shown below, and start the browser UI at `http://127.0.0.1:8000/`.

```powershell
python vivu_backend/manage.py migrate
python vivu_backend/manage.py runserver
```

Configure an LLM key only for a provider you want to use. A clean clone starts with an empty local database. Run `python vivu_backend/manage.py createsuperuser` to set up an admin account.

## Import open data and rebuild Chroma

1. Download a Vietnam `.osm.pbf` extract from Geofabrik. Use a WGS84 province polygon FeatureCollection. For the historical layout, the Natural Earth download below contains 63 features. For an existing database, set each feature’s `properties.db_province` to the exact existing Django province name. Multiple historical polygons can map to a single current province. Use `--create-provinces` when bootstrapping a database for the chosen boundary catalog. [Geofabrik Vietnam](https://download.geofabrik.de/asia/vietnam.html) · [Natural Earth 63-area GeoJSON via PiSpace](https://maps.pispace.eu/data/vietnam/)
2. Put the files under `open_data_work/`. Pass a separate checkpoint per extract and database. The importer accepts local OSM XML for small samples. It filters named POIs, maps coordinates to polygons and commits batches keyed by OSM element type and ID.
3. Stop index readers during rebuild, and run the importer followed by the rebuild command.

```powershell
python vivu_backend/manage.py import_open_data --osm open_data_work/vietnam.osm.pbf --boundaries open_data_work/vietnam-provinces.geojson --checkpoint open_data_work/import.json --create-provinces
python vivu_backend/manage.py rebuild_chroma --persist-directory vector_db_data
python vivu_backend/scripts/count_local_records.py --sqlite vivu_backend/vivudb.sqlite3 --chroma-sqlite vector_db_data/chroma.sqlite3
```

For selected cultural landmarks tagged with Vietnamese Wikipedia article titles, append `--wiki-limit 20 --user-agent "ViVuOpenData/1.0 (YOUR_CONTACT)"` to the first import. The importer waits 1.5 seconds before each single-threaded request and caches the results alongside the checkpoint. Use a new checkpoint to reprocess an extract after changing enrichment settings. Keep the source database stable during the Chroma build. The command stages the replacement collection and checks its count before activating it. The first rebuild may download Chroma’s embedding model.

POIs are derived from © OpenStreetMap contributors and available under ODbL 1.0. Geofabrik distributes the extracts. Imported Wikipedia excerpts carry their article link and CC BY-SA attribution in their provenance. Respect the applicable dataset terms when publishing extracts or excerpts. [OpenStreetMap copyright and ODbL](https://www.openstreetmap.org/copyright) · [Wikimedia reuse terms](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use)

## Deploy and observe

For Docker Compose, set `DEBUG=False`, a generated `DJANGO_SECRET_KEY`, new database passwords, PostgreSQL database settings, and an explicit `ALLOWED_HOSTS` for the deployment. Then run `docker compose up --build -d`. The web container migrates the database before starting Gunicorn. Use Redis across workers and configure the reverse proxy to pass SSE without buffering. For a public HTTPS deployment, configure trusted origins, secure cookies, HTTPS redirects and an appropriate HSTS policy. The local Chroma rebuild operates on a persistent directory. Rebuild before starting readers that share that directory.

A completed streaming response includes `telemetry.duration_ms` and `telemetry.agent_metrics`. The planning agent reports the successful structured-output provider and model, direct POI matches, category-based replacements, unmatched items and destination DB coverage. An empty timeline yields a null rate. Token counts use an approximation of four UTF-8 bytes per token for the successful planning prompt and structured response. `estimated_cost_usd` is null unless `PLANNING_LLM_USD_PER_MTOK` supplies input/output rates for the provider and model. The estimate excludes retry attempts, provider overhead and auxiliary description or chat calls.

The itinerary status choices are draft, published, archived and active. The itinerary saver writes active. The interactive wizard saves drafts.

## Verification

The UI overhaul passed **35 Django tests in 15.510 seconds** on SQLite, including all 31 existing tests and four workspace tests for access, trip duplication and status changes, Explore filters and favorites, and manual trip persistence. Headless Edge returned HTTP 200 for the landing page, login, sign-up, Trip Planner, Explore, and Vivu AI. It observed no browser console errors or failed images on those pages. CARTO returned 45 dark and 15 Voyager tiles in that run. Chat history reopened and the draft command updated the UI with stubbed API responses.

For a local PowerShell preview with the existing database and index:

```powershell
$env:DATABASE_ENGINE = 'django.db.backends.sqlite3'
$env:SQLITE_DB_PATH = (Resolve-Path 'vivu_backend/vivudb.sqlite3').Path
$env:CHROMA_HOST = ''
$env:CHROMA_PERSIST_DIRECTORY = (Resolve-Path 'vivu_backend/vector_db').Path
$env:DEBUG = 'True'
.\.venv\Scripts\python.exe vivu_backend/manage.py check
.\.venv\Scripts\python.exe vivu_backend/manage.py runserver 127.0.0.1:8000
```

The four workspace entry points are `/travel-plan/`, `/places/search/`, `/accounts/itineraries/`, and `/ai-chat/`. Trip edits and actions require the owner. A trip owner can enable the read-only URL at `/trips/shared/<id>/`. Chat threads persist in the browser. PDF export opens the browser's print dialog. Photo attribution and tokens are in [DESIGN.md](DESIGN.md).

The suite uses the Redis fallback and mocks external providers. It also covers flight budgets, route algorithms, API pagination, guest chat isolation, SSE delivery, import checkpoint replay, and Chroma rebuild. A separate run used the default Chroma model for the 113-record sample.

```bash
python vivu_backend/manage.py check
python vivu_backend/manage.py check --deploy
python vivu_backend/manage.py makemigrations --check --dry-run
cd vivu_backend
python manage.py test apps.api.tests.test_end_to_end_workflows apps.api.tests.test_database_crud apps.api.tests.test_travel_plan_auth apps.api.tests.test_routing_algorithms apps.api.tests.test_production_hardening apps.api.tests.test_access_and_pagination apps.api.tests.test_open_data apps.api.tests.test_ui_workspaces tests.test_save_travel_plan_view
```

See the [Vietnamese technical audit](PROJECT_AUDIT_REPORT.md) for scope, data breakdowns and deployment limits. Source-code licensing has yet to be declared in a repository license file.
