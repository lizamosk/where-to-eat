-- depends: 0002.remove-google

-- Facts that were hidden in JSON become columns and tables. The domain checks the business rules.

-- The lists of allowed values and the rules between columns are in the code, so they are easy to change
ALTER TABLE restaurants DROP CONSTRAINT restaurants_check, DROP CONSTRAINT restaurants_state_check;
ALTER TABLE dishes
    DROP CONSTRAINT dishes_check, DROP CONSTRAINT dishes_allergens_check, DROP CONSTRAINT dishes_diets_check;

-- A restaurant without a website is one with website IS NULL, not a state. A check is not saved while it runs: an old one never ended
UPDATE restaurants SET state = CASE state WHEN 'no_website' THEN 'new' ELSE 'failed' END
WHERE state IN ('no_website', 'checking');
ALTER TABLE restaurants ALTER COLUMN state SET DEFAULT 'new';

ALTER TABLE restaurants
    ADD COLUMN finder_version  integer,  -- of the rules that looked for its menus
    ADD COLUMN no_domain_since timestamptz,
    ADD COLUMN revision        integer NOT NULL DEFAULT 1;          -- a late save does not overwrite a newer one
UPDATE restaurants SET
    finder_version = coalesce((attributes->>'check_version')::integer, 1)
WHERE state IN ('ready', 'no_menu', 'blocked', 'unreachable', 'website_gone');
UPDATE restaurants SET
    no_domain_since = coalesce((attributes->>'no_domain_since')::timestamptz, CASE state WHEN 'website_gone' THEN checked_at END)
WHERE state IN ('unreachable', 'website_gone');

CREATE TABLE pages_without_menu (  -- the AI has read them: it is not paid again
    restaurant_id  uuid NOT NULL REFERENCES restaurants ON DELETE CASCADE,
    page_hash      text NOT NULL,
    reader_version integer NOT NULL,
    PRIMARY KEY (restaurant_id, page_hash)
);
CREATE INDEX ON pages_without_menu (page_hash);
INSERT INTO pages_without_menu
SELECT id, split_part(page, ':', 2), max(split_part(page, ':', 1)::integer)
FROM restaurants, jsonb_array_elements_text(coalesce(attributes->'not_menus', '[]')) AS page
WHERE page ~ '^[0-9]+:.' GROUP BY 1, 2;
ALTER TABLE restaurants DROP COLUMN attributes;
CREATE INDEX ON restaurants USING gin (to_tsvector('food', name));

-- A menu has a known page, and dishes
ALTER TABLE menus ADD COLUMN reader_version integer, ADD COLUMN language text;
UPDATE menus SET
    reader_version = coalesce((attributes->>'version')::integer, 0),
    language = substring(attributes->>'language' FROM '^[a-z]{2}$'),
    hash = coalesce(hash, 'not known, menu ' || id);
ALTER TABLE menus RENAME COLUMN hash TO page_hash;
ALTER TABLE menus
    ALTER COLUMN reader_version SET NOT NULL,
    ALTER COLUMN page_hash SET NOT NULL,
    DROP COLUMN attributes;
CREATE INDEX ON menus (page_hash);
CREATE INDEX ON menus (url);
DELETE FROM menus m WHERE NOT EXISTS (SELECT 1 FROM dishes d WHERE d.menu_id = m.id);
UPDATE restaurants r SET state = 'failed', finder_version = NULL
WHERE state = 'ready' AND NOT EXISTS (SELECT 1 FROM menus m WHERE m.restaurant_id = r.id);

-- The domain refuses to load these: a currency without a price, a huge price, a diet that the allergens rule out
UPDATE dishes SET price_cents = NULL WHERE price_cents >= 100000000;
UPDATE dishes SET currency = NULL WHERE price_cents IS NULL;
UPDATE dishes SET diets = diets - 'vegan' WHERE allergens ?| '{milk,eggs,fish,crustaceans,molluscs}';
UPDATE dishes SET diets = diets - 'vegetarian' WHERE allergens ?| '{fish,crustaceans,molluscs}';
UPDATE dishes SET diets = diets - 'gluten free' WHERE allergens ? 'gluten';
UPDATE dishes SET diets = diets - 'dairy free' WHERE allergens ? 'milk';

-- What kind of place it is decides whether we read its menu. NULL: not known until the next import
ALTER TABLE listings ADD COLUMN kinds text[];
