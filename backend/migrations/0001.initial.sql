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

-- From GeoNames, CC BY 4.0
INSERT INTO cities (geoname_id, country, name) VALUES
    (3183875, 'AL', 'Tirana'),
    (2775220, 'AT', 'Innsbruck'),
    (2766824, 'AT', 'Salzburg'),
    (2761369, 'AT', 'Vienna'),
    (3191281, 'BA', 'Sarajevo'),
    (2803138, 'BE', 'Antwerp'),
    (2800931, 'BE', 'Bruges'),
    (2800866, 'BE', 'Brussels'),
    (2797656, 'BE', 'Ghent'),
    (728193, 'BG', 'Plovdiv'),
    (727011, 'BG', 'Sofia'),
    (2661604, 'CH', 'Basel'),
    (2660646, 'CH', 'Geneva'),
    (2657896, 'CH', 'Zurich'),
    (146384, 'CY', 'Limassol'),
    (146214, 'CY', 'Paphos'),
    (3067696, 'CZ', 'Prague'),
    (2950159, 'DE', 'Berlin'),
    (2944388, 'DE', 'Bremen'),
    (2886242, 'DE', 'Cologne'),
    (2935517, 'DE', 'Dortmund'),
    (2935022, 'DE', 'Dresden'),
    (2934691, 'DE', 'Duisburg'),
    (2934246, 'DE', 'Düsseldorf'),
    (2928810, 'DE', 'Essen'),
    (2925533, 'DE', 'Frankfurt'),
    (2911298, 'DE', 'Hamburg'),
    (2910831, 'DE', 'Hannover'),
    (2879139, 'DE', 'Leipzig'),
    (2867714, 'DE', 'Munich'),
    (2861650, 'DE', 'Nuremberg'),
    (2825297, 'DE', 'Stuttgart'),
    (2618425, 'DK', 'Copenhagen'),
    (588409, 'EE', 'Tallinn'),
    (2521978, 'ES', 'Alicante'),
    (3128760, 'ES', 'Barcelona'),
    (3128026, 'ES', 'Bilbao'),
    (2517117, 'ES', 'Granada'),
    (3117735, 'ES', 'Madrid'),
    (2514256, 'ES', 'Malaga'),
    (2512989, 'ES', 'Palma'),
    (3110044, 'ES', 'San Sebastián'),
    (2510911, 'ES', 'Seville'),
    (2509954, 'ES', 'Valencia'),
    (3104324, 'ES', 'Zaragoza'),
    (658225, 'FI', 'Helsinki'),
    (3031582, 'FR', 'Bordeaux'),
    (2996944, 'FR', 'Lyon'),
    (2995469, 'FR', 'Marseille'),
    (2990440, 'FR', 'Nice'),
    (2988507, 'FR', 'Paris'),
    (2973783, 'FR', 'Strasbourg'),
    (2972315, 'FR', 'Toulouse'),
    (2655603, 'GB', 'Birmingham'),
    (2650225, 'GB', 'Edinburgh'),
    (2648579, 'GB', 'Glasgow'),
    (2644688, 'GB', 'Leeds'),
    (2644210, 'GB', 'Liverpool'),
    (2643743, 'GB', 'London'),
    (2643123, 'GB', 'Manchester'),
    (2638077, 'GB', 'Sheffield'),
    (264371, 'GR', 'Athens'),
    (261745, 'GR', 'Heraklion'),
    (734077, 'GR', 'Thessaloniki'),
    (3201047, 'HR', 'Dubrovnik'),
    (3190261, 'HR', 'Split'),
    (3186952, 'HR', 'Zadar'),
    (3186886, 'HR', 'Zagreb'),
    (3054643, 'HU', 'Budapest'),
    (2964574, 'IE', 'Dublin'),
    (2964180, 'IE', 'Galway'),
    (3413829, 'IS', 'Reykjavik'),
    (3181928, 'IT', 'Bologna'),
    (3176959, 'IT', 'Florence'),
    (3176219, 'IT', 'Genoa'),
    (3173435, 'IT', 'Milan'),
    (3172394, 'IT', 'Naples'),
    (2523920, 'IT', 'Palermo'),
    (3170647, 'IT', 'Pisa'),
    (3169070, 'IT', 'Rome'),
    (3165524, 'IT', 'Turin'),
    (3164603, 'IT', 'Venice'),
    (3164527, 'IT', 'Verona'),
    (593116, 'LT', 'Vilnius'),
    (2960316, 'LU', 'Luxembourg City'),
    (456172, 'LV', 'Riga'),
    (2993458, 'MC', 'Monaco'),
    (618426, 'MD', 'Chisinau'),
    (3197538, 'ME', 'Kotor'),
    (785842, 'MK', 'Skopje'),
    (2562305, 'MT', 'Valletta'),
    (2759794, 'NL', 'Amsterdam'),
    (2747891, 'NL', 'Rotterdam'),
    (2747373, 'NL', 'The Hague'),
    (2745912, 'NL', 'Utrecht'),
    (3161732, 'NO', 'Bergen'),
    (3143244, 'NO', 'Oslo'),
    (3099434, 'PL', 'Gdansk'),
    (3094802, 'PL', 'Krakow'),
    (3088171, 'PL', 'Poznań'),
    (756135, 'PL', 'Warsaw'),
    (3081368, 'PL', 'Wroclaw'),
    (3093133, 'PL', 'Łódź'),
    (2267057, 'PT', 'Lisbon'),
    (2735943, 'PT', 'Porto'),
    (683506, 'RO', 'Bucharest'),
    (681290, 'RO', 'Cluj-Napoca'),
    (792680, 'RS', 'Belgrade'),
    (2711537, 'SE', 'Gothenburg'),
    (2673730, 'SE', 'Stockholm'),
    (3196359, 'SI', 'Ljubljana'),
    (3060972, 'SK', 'Bratislava'),
    (745044, 'TR', 'Istanbul'),
    (786714, 'XK', 'Pristina');
