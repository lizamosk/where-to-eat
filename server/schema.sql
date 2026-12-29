CREATE EXTENSION IF NOT EXISTS unaccent;    -- jamón = jamon
CREATE EXTENSION IF NOT EXISTS btree_gist;  -- for the rule against duplicates
CREATE TEXT SEARCH CONFIGURATION food (COPY = english);
ALTER TEXT SEARCH CONFIGURATION food ALTER MAPPING FOR hword, hword_part, word WITH unaccent, english_stem;

CREATE TABLE cities (  -- from cities.csv (GeoNames)
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    geoname_id integer NOT NULL UNIQUE,
    country    text NOT NULL CHECK (country ~ '^[A-Z]{2}$'),  -- ISO 3166: 'ES'
    name       text NOT NULL CHECK (name <> ''),              -- 'Valencia'
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (country, name)
);

CREATE TABLE restaurants (
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    city_id    uuid NOT NULL REFERENCES cities,
    name       text NOT NULL CHECK (btrim(name) <> ''),  -- 'Café Dalí', shown to people
    name_key   text NOT NULL GENERATED ALWAYS AS (       -- 'cafedali', only to compare names. Postgres fills it
        coalesce(nullif(regexp_replace(casefold(normalize(name, NFKD) COLLATE pg_unicode_fast), '[^[:alnum:]]', '', 'g'), ''), name)
    ) STORED,
    address    jsonb CHECK (jsonb_typeof(address) = 'object'),  -- street, postcode, city, country
    lat        double precision CHECK (lat BETWEEN -90 AND 90),
    lng        double precision CHECK (lng BETWEEN -180 AND 180),
    website    text CHECK (website ~ '^https?://'),      -- from any open source, never from Google
    state      text NOT NULL DEFAULT 'no_website'        -- where it is in our system, see states.py
        CHECK (state IN ('new', 'no_website', 'checking', 'ready', 'no_menu', 'blocked', 'unreachable', 'website_gone', 'failed')),
    checked_at timestamptz,                              -- when the last check started
    attributes jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(attributes) = 'object'),  -- web_searched, not_menus, no_domain_since, check_version
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((state IN ('new', 'no_website')) = (checked_at IS NULL)),
    CHECK ((lat IS NULL) = (lng IS NULL)),
    CONSTRAINT no_duplicates EXCLUDE USING gist (        -- the same name within about 100 m
        city_id WITH =, name_key WITH =,
        box(point(lng - 0.0005, lat - 0.0005), point(lng + 0.0005, lat + 0.0005)) WITH &&
    )
);
CREATE INDEX ON restaurants (city_id, state);

CREATE TABLE restaurant_sources (
    source        text NOT NULL CHECK (source IN ('overture', 'google')),
    source_id     text NOT NULL CHECK (source_id <> ''),
    restaurant_id uuid NOT NULL REFERENCES restaurants ON DELETE CASCADE,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),    -- last seen in the source
    PRIMARY KEY (source, source_id)
);
CREATE INDEX ON restaurant_sources (restaurant_id);

CREATE TABLE menus (
    id            uuid PRIMARY KEY DEFAULT uuidv7(),
    restaurant_id uuid NOT NULL REFERENCES restaurants ON DELETE CASCADE,
    url           text NOT NULL CHECK (url ~ '^https?://'),
    hash          text,                         -- of the menu part of the page: unchanged = no AI. NULL: read before we had hashes
    attributes    jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(attributes) = 'object'),  -- title, language, found_by, version
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (restaurant_id, hash)                -- the same menu only once
);

CREATE TABLE dishes (
    id            uuid PRIMARY KEY DEFAULT uuidv7(),
    menu_id       uuid NOT NULL REFERENCES menus ON DELETE CASCADE,
    name          text NOT NULL CHECK (btrim(name) <> ''),           -- English
    name_original text NOT NULL CHECK (btrim(name_original) <> ''),  -- as on the menu
    ingredients   jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(ingredients) = 'array'),  -- English
    allergens     jsonb CHECK (jsonb_typeof(allergens) = 'array' AND allergens <@  -- the 14 of the EU. NULL = not checked
        '["gluten","crustaceans","eggs","fish","peanuts","soy","milk","nuts","celery","mustard","sesame","sulphites","lupin","molluscs"]'),
    diets         jsonb CHECK (jsonb_typeof(diets) = 'array' AND diets <@  -- only if the menu says so
        '["vegan","vegetarian","gluten free","lactose free","dairy free"]'),
    price_cents   integer CHECK (price_cents >= 0),
    currency      text CHECK (currency ~ '^[A-Z]{3}$'),              -- ISO 4217: 'EUR'
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    search        tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('food', name), 'A') || to_tsvector('food', name_original) || to_tsvector('food', ingredients)
    ) STORED,
    CHECK (price_cents IS NULL OR currency IS NOT NULL)
);
CREATE INDEX ON dishes USING gin (search);
CREATE INDEX ON dishes (menu_id);

CREATE TABLE searches (  -- one answer, shared by all users for a week
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    city_id    uuid NOT NULL REFERENCES cities,
    dish       text NOT NULL CHECK (dish <> ''),  -- standard name from AI
    words      jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(words) = 'array'),  -- what users typed for it
    min_rating real NOT NULL DEFAULT 0 CHECK (min_rating BETWEEN 0 AND 5),
    state      text NOT NULL DEFAULT 'searching' CHECK (state IN ('searching', 'done', 'failed')),
    answer     jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(answer) = 'object'),  -- grows while searching
    error      text,
    expires_at timestamptz,                       -- 7 days, or at once after an error
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (city_id, dish, min_rating),
    CHECK ((state = 'searching') = (expires_at IS NULL)),
    CHECK ((state = 'failed') = (error IS NOT NULL))
);

CREATE TABLE usage (  -- for the monthly limits
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    month      text NOT NULL UNIQUE,         -- '2026-12' and '2026-12 address': one per limit
    lookups    integer NOT NULL DEFAULT 0,
    ai_usd     double precision NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
