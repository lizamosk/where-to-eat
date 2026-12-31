-- depends: 0007.menu-checks

ALTER TABLE cities ADD COLUMN state text NOT NULL DEFAULT 'inactive';  -- 'active': has a restaurant that is not deleted
UPDATE cities SET state = 'active'
WHERE EXISTS (SELECT 1 FROM restaurants WHERE city_id = cities.id AND state <> 'deleted');
