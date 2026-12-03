-- Generated (synthetic) hourly phone usage. Never joined to real study tables.
CREATE SCHEMA IF NOT EXISTS synthetic;
COMMENT ON SCHEMA synthetic IS
    'Generated demo data only (model/data/synthetic). Not participant data; never mix with public or registry tables.';

CREATE TABLE IF NOT EXISTS synthetic.participants (
    synthetic_id TEXT PRIMARY KEY,
    enrollment_date DATE NOT NULL
);

-- One row per participant, day, hour and app category. Categories follow config/app_categories.json.
CREATE TABLE IF NOT EXISTS synthetic.hourly_usage (
    synthetic_id TEXT NOT NULL REFERENCES synthetic.participants(synthetic_id) ON DELETE CASCADE,
    usage_date DATE NOT NULL,
    hour SMALLINT NOT NULL CHECK (hour BETWEEN 0 AND 23),
    category TEXT NOT NULL CHECK (category IN (
        'gaming', 'binge_watching', 'gambling', 'stock_market', 'e_shopping',
        'doom_scrolling', 'social_media', 'online_dating', 'other'
    )),
    screen_minutes NUMERIC(4, 1) NOT NULL CHECK (screen_minutes BETWEEN 0 AND 60),
    PRIMARY KEY (synthetic_id, usage_date, hour, category)
);
