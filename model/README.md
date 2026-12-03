# Digital-use model component

This Python component is an **academic, synthetic-only pipeline validation**. It generates 300 synthetic participants with two 14-day periods, builds participant-period features from app-category usage, compares logistic regression with LightGBM, and reports grouped cross-validation and a later-cohort time hold-out. It is not a diagnostic tool, does not use real participant data, and its score and label must not be interpreted as clinical risk or a validated questionnaire result.

Addiction is defined by eight app categories: gaming, binge watching, gambling, stock market, e-shopping, doom scrolling, social media and online dating. Age, gender and profession are not used. The categories, per-category thresholds and package mapping are in [config/app_categories.json](./src/model_component/config/app_categories.json), packaged with the Python module so installed/container jobs use the same configuration. The assumptions and planted label rule are recorded in [assumptions.json](./assumptions.json). The generated `synthetic_questionnaire_score` is a noisy rule-based proxy, not a real questionnaire. Because the label is deliberately derived from usage features, model performance only confirms that the implementation can recover a planted relationship; it does not demonstrate predictive validity or effectiveness.

## Requirements and local validation

Use Python 3.11–3.14. From this directory:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python scripts\generate_synthetic_data.py
python scripts\train_model.py
python scripts\export_openapi.py
pytest
```

The default outputs are written under ignored `artifacts\synthetic\`. To run sensitivity checks with weaker and stronger planted effects:

```powershell
python scripts\train_model.py --sensitivity
```

All generated dataset rows and reports include `source = synthetic`. The pipeline rejects non-synthetic sources and inputs containing `registration_id`, `user_id`, or `payload_enc`. Synthetic and real records must never be combined. Age, gender, profession and identifiers are not generated.

## Feature availability

Features use fields already represented by daily snapshots: screen-on seconds, unlock count, per-app foreground seconds, and app launch count, plus the per-category minutes derived from the per-app data. Unlocks and launches are documented proxies, not literal pickups or session durations. Night-time-use share cannot be computed from the current daily aggregate contract and is deliberately omitted; time of day is reported only by the usage-pattern job.

## Training and output

Training is an offline job. It uses participant-grouped nested cross-validation for hyperparameter selection, class weights, average precision (PR-AUC), and Brier score. It holds out the latest enrollment cohort, which must enrol after the training window ends, for final evaluation. It checks calibration and metrics by primary addiction type. The training report records the model/feature versions, data cut, selected parameters, metrics, synthetic source, and the top three per-row model-contribution drivers for hold-out examples. Contribution values explain the synthetic model in log-odds space; they are not clinical explanations.

The committed OpenAPI contract documents the only currently designed HTTP operation: `GET /api/v1/health`. Documentation routes are enabled in `dev` and `test`, and disabled in other environments. No scoring, model-info, data-ingest, or participant endpoint is exposed. Training and nightly scoring jobs are not HTTP APIs.

Run the local health API with `uvicorn model_component.api:app --host 127.0.0.1 --port 8000`.

## Synthetic usage dataset (`data/synthetic`)

The project ships a generated dataset of phone use by app category and hour. It covers 300 synthetic participants, each observed for 28 days, for 716,943 hourly rows. It is not participant data.

- `participants.csv`: `synthetic_id`, `enrollment_date`.
- `hourly_usage.csv`: `synthetic_id`, `usage_date`, `hour` (0-23, local time), `category` (one of the eight addiction categories or `other`), `screen_minutes` (0-60, whole minutes).
- `schema.sql` creates the separate Postgres schema `synthetic`. `load.sql` (re)loads the CSVs in one transaction and grants read access to `usage_model_reader` if that role exists. Synthetic rows never go into `public` or `registry` tables.

Each participant has a personal daily routine across the four dayparts. Dayparts are morning (06:00–11:59), afternoon (12:00–16:59), evening (17:00–20:59) and night (21:00–05:59). Hourly profiles blend 75% broadened category-specific rhythms with 25% original peaks, with low overnight usage. Participant peak shifts and day-to-day variation remain. Stock-market usage is concentrated around weekday Indian market hours (09:15-15:30 local time), accounting for partial hours in the 09:00 and 15:00 bins. Outside these hours there is limited checking; weekend baseline volume is 10% of weekdays before sampling and recording floors. Exchange holidays are not modelled. Gaming, binge watching and dating retain evening-leaning patterns rather than a shared daytime baseline. These distributions are synthetic assumptions, not measured behaviour. A participant's primary addiction type is the category with the highest ratio of mean daily minutes to its threshold, if that ratio is at least 1. Otherwise the type is `none`.

Per-category thresholds (minutes per day): gaming 90, binge watching 120, gambling 30, stock market 45, e-shopping 45, doom scrolling 90, social media 90, online dating 45.

The data is deterministic, so regenerate it after changing `src/model_component/synthetic.py` or the config:

```powershell
.\.venv\Scripts\python.exe scripts\generate_synthetic_data.py --participants 300
```

Load it into Postgres with `docker compose --profile model run --rm synthetic-loader`. Without Docker, run `psql -v ON_ERROR_STOP=1 -f load.sql` from `data/synthetic` as the database owner.

## Usage-pattern dashboard (read-only Postgres job)

`scripts/run_usage_patterns.py` is a one-shot job that writes `index.html`, `data/*.json`, and `run_manifest.json` to the output directory. It has four sections:

1. **Real daily pattern.** It reads scheduled daily snapshots through a read-only connection and learns how daily screen-on time varies by weekday. The dashboard shows the weekday profile and validation metrics, without a run summary line. If the real model is skipped or has too little data, the section is hidden; its status stays in `run_manifest.json` and `data/real_daily_patterns.json`. The day-by-day trend is written only to `data/real_daily_patterns.json` and is not displayed.
2. **Time of day by addiction type (synthetic).** It reads the `synthetic` schema and produces, for everyone and for each primary addiction type:
   - average daily minutes and hours, and how they fall across the four dayparts, with the peak daypart and peak hour;
   - the minutes per day in each addiction category, overall and by daypart.
   - a full-width hourly chart with all 24 labels (00:00-23:00), showing each app category's own usage across all participants. Each line sums to 100%; it is not total phone use by addiction-type group.
3. **Heat maps (synthetic).** Colour-scaled grids of average minutes per participant-day for hour of day by addiction type, and category by daypart. Rows or cells with fewer than 5 participants are suppressed.

Details:

- Real rows come only from `usage_snapshots` joined to `registry.registrations` with `status = 'activated'` and `trigger = 'scheduled'`. Deactivated participants and manual snapshots are excluded. Participants are numbered inside the query, so registration IDs never leave the database. Groups with fewer than 5 participants are suppressed.
- The stored real snapshots contain daily totals only, so real time-of-day patterns cannot be learned yet. The time-of-day section is labelled synthetic and never mixes in real rows.
- The night daypart spans 9 hours and the others span 4 to 6 hours, so night looks larger partly because of its width. The dashboard notes this.
- The connection uses `default_transaction_read_only=on`. Use a least-privilege role:

```sql
CREATE ROLE usage_model_reader LOGIN PASSWORD '<set-a-secret>';
GRANT CONNECT ON DATABASE usage TO usage_model_reader;
GRANT USAGE ON SCHEMA public, registry, synthetic TO usage_model_reader;
GRANT SELECT ON usage_snapshots TO usage_model_reader;
GRANT SELECT (registration_id, status) ON registry.registrations TO usage_model_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA synthetic TO usage_model_reader;
```

Local run without a database (requires `pip install -e ".[dev]"`). This reads the committed CSVs and skips the real section:

```powershell
.\.venv\Scripts\python.exe scripts\run_usage_patterns.py --skip-real --synthetic-csv data\synthetic --output-dir artifacts\patterns
```

Without `--synthetic-csv`, the job reads the `synthetic` schema and needs the `MODEL_DB_*` variables, including `MODEL_DB_PASSWORD`.

The local Python HTTP server used during development on port 8091 is separate from the Docker dashboard on port 8090. Its generated files are ignored artifacts; committing Python changes does not update the HTML saved in Docker's `pattern_output` volume.

Container run from the repository root (the `model` profile keeps these services out of a plain `docker compose up`). Configure the database reader credentials first. The dashboard waits for `model-job` to succeed; `model-job` runs `synthetic-loader` first:

```powershell
docker compose --profile model up --build -d pattern-dashboard
```

After pulling/committing model or CSV changes, explicitly regenerate the persisted output with the latest image:

```powershell
docker compose --profile model run --rm synthetic-loader
if ($LASTEXITCODE -ne 0) { throw "Synthetic data load failed" }
docker compose --profile model run --rm --no-deps --build model-job
if ($LASTEXITCODE -ne 0) { throw "Dashboard generation failed" }
docker compose --profile model up -d --no-deps pattern-dashboard
```

These commands replace generated output without deleting database volumes. Reload `http://localhost:8090` after the job succeeds. If generation fails, inspect the command output before restarting the dashboard; an already-running nginx container may still serve its previous files.

The internal health API exposes no participant or scoring endpoints. Set `MODEL_API_HOST_PORT` to change its host port.

Open `http://localhost:8090`. The page loads Chart.js from a CDN, so the browser needs internet access.

## Deliberate integration boundary

The component does not write participant data to PostgreSQL, write scores, link model IDs to registration IDs, or return recommendations. Its only database write is `data/synthetic/load.sql`, which replaces generated rows in the separate `synthetic` schema. The usage-pattern job reads PostgreSQL only through the read-only role. The data plan leaves the de-identified linkage, withdrawal/write coordination, retention, scoring staleness, and participant-removal policy unresolved; the model plan leaves API authentication and deployment unresolved. These must be designed and approved before real-data scoring or participant-facing output is implemented.

The remediation library is also not populated or served: each item requires clinician review, and no reviewer or approved content is specified. Risk estimates are not diagnoses. Ethics approval and the study team's questionnaire, thresholds, escalation, and consent decisions are prerequisites to real use.
