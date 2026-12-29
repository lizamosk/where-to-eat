-- Copies the data from the tables of December 2026, which db.move_data() put into the schema "old".
-- Delete this file when the real database is moved.

INSERT INTO usage SELECT * FROM old.usage;

-- Not moved: restaurants without a name. Saved twice: the one with a menu wins, then the newest
INSERT INTO restaurants (id, city_id, name, address, lat, lng, state, checked_at, attributes, created_at)
SELECT r.id, c.id, r.name, r.address, r.lat, r.lng,
       CASE WHEN tried_at IS NULL THEN 'no_website' WHEN has_dishes THEN 'ready' ELSE 'no_menu' END, tried_at,
       jsonb_strip_nulls(jsonb_build_object('web_searched', r.attributes->'web_searched')), r.created_at
FROM old.restaurants r LEFT JOIN cities c ON lower(c.name) = r.city,  -- an unknown city stops the script
     LATERAL (SELECT (r.attributes->>'tried_at')::timestamptz AS tried_at,
                     EXISTS (SELECT 1 FROM old.dishes d WHERE d.restaurant_id = r.id) AS has_dishes) checked
WHERE r.name IS NOT NULL
ORDER BY has_dishes DESC, tried_at DESC NULLS LAST
ON CONFLICT DO NOTHING;

INSERT INTO restaurant_sources (source, source_id, restaurant_id)
SELECT 'google', o.google_id, coalesce(r.id, twin.id)
FROM old.restaurants o LEFT JOIN restaurants r USING (id)
LEFT JOIN restaurants twin ON r.id IS NULL AND (twin.name, twin.lat, twin.lng) = (o.name, o.lat, o.lng)
WHERE o.name IS NOT NULL;

INSERT INTO menus (restaurant_id, url, hash, attributes)
SELECT r.id, a->>'menu_url', a->>'menu_hash', jsonb_build_object('found_by', a->'found_by', 'version', a->'menu_version')
FROM restaurants r JOIN (SELECT id, attributes AS a FROM old.restaurants) o USING (id) WHERE r.state = 'ready';

INSERT INTO dishes (id, menu_id, name, name_original, ingredients, allergens, diets, price_cents, currency, created_at)
SELECT d.id, m.id, d.name, coalesce(nullif(btrim(d.name_original), ''), d.name), d.ingredients, d.allergens, d.diets, d.price_cents, d.currency, d.created_at
FROM old.dishes d JOIN menus m USING (restaurant_id);
