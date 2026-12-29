CREATE EXTENSION unaccent;  -- jamón = jamon
CREATE TEXT SEARCH CONFIGURATION food (COPY = english);
ALTER TEXT SEARCH CONFIGURATION food ALTER MAPPING FOR hword, hword_part, word WITH unaccent, english_stem;

CREATE TABLE restaurants (
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    google_id  text NOT NULL UNIQUE,
    name       text,                         -- from Overture or the menu: Google does not allow to save its own. NULL if unknown
    city       text NOT NULL,                -- only letters: 'valencia'
    address    jsonb,                        -- street, postcode, city, country
    lat        double precision,
    lng        double precision,
    attributes jsonb NOT NULL DEFAULT '{}',  -- menu_url, found_by, menu_hash, menu_version, tried_at, web_searched
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE dishes (
    id            uuid PRIMARY KEY DEFAULT uuidv7(),
    restaurant_id uuid NOT NULL REFERENCES restaurants ON DELETE CASCADE,
    name          text NOT NULL,
    name_original text NOT NULL,
    ingredients   jsonb NOT NULL DEFAULT '[]',  -- only those written on the menu
    allergens     jsonb,                        -- ["milk"]. Empty = not checked yet
    diets         jsonb,                        -- ["vegan"], only if the menu says so
    price_cents   integer,
    currency      text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    search        tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('food', name), 'A') || to_tsvector('food', name_original) || to_tsvector('food', ingredients)
    ) STORED
);
CREATE INDEX ON dishes USING gin (search);
CREATE INDEX ON dishes (restaurant_id);

CREATE TABLE searches (  -- one search, shared by all users for a week
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    city       text NOT NULL,
    dish       text NOT NULL,                -- standard name from AI
    words      jsonb NOT NULL DEFAULT '[]',  -- what users typed for it
    min_rating real NOT NULL DEFAULT 0,
    state      text NOT NULL,                -- searching, done, failed
    answer     jsonb NOT NULL DEFAULT '{}',  -- grows while searching
    error      text,
    expires_at timestamptz,                  -- 7 days, or at once after an error
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (city, dish, min_rating)
);

CREATE TABLE search_stats (  -- one row per request, also instant and rejected ones
    id          uuid PRIMARY KEY DEFAULT uuidv7(),
    search_id   uuid,                        -- no foreign key: searches are deleted
    query       text NOT NULL,               -- exactly what was typed
    city        text NOT NULL,
    source      text,                        -- cache, database, google
    state       text NOT NULL,               -- searching, done, rejected, failed
    places      integer,                     -- with a real match
    dishes      integer,                     -- real matches
    duration_ms integer,
    ai_usd      double precision NOT NULL DEFAULT 0,
    error       text,
    details     jsonb NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON search_stats (created_at);

CREATE TABLE usage (  -- for the monthly limits
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    month      text NOT NULL UNIQUE,         -- '2026-12' and '2026-12 address': one per limit
    lookups    integer NOT NULL DEFAULT 0,
    ai_usd     double precision NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
