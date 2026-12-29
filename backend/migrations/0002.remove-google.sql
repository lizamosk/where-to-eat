-- depends: 0001.initial

-- Answers of Google and the count of its requests
DROP TABLE searches;
DROP TABLE usage;

-- Only Google knew them, they can't be shown without a location
DELETE FROM restaurants WHERE lat IS NULL;

ALTER TABLE restaurants ALTER COLUMN lat SET NOT NULL, ALTER COLUMN lng SET NOT NULL,
    DROP CONSTRAINT restaurants_check1;  -- both or none

DELETE FROM restaurant_sources WHERE source = 'google';
ALTER TABLE restaurant_sources DROP CONSTRAINT restaurant_sources_source_check;  -- a new source needs no migration
ALTER TABLE restaurant_sources RENAME TO listings;
