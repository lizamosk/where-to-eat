-- depends: 0006.imports

-- The state of a restaurant says only if a source lists it. How the last check of its menus went is in menu_checks,
-- which replaces restaurants.state_reason, checked_at, finder_version and no_domain_since

CREATE TABLE menu_checks (  -- the last one of a restaurant. No row: its website was never checked
    restaurant_id uuid PRIMARY KEY REFERENCES restaurants ON DELETE CASCADE,
    state         text NOT NULL,         -- 'running', 'found' or 'failed'
    reason        text,                  -- why it failed: 'no_menu', 'unreachable'...
    started_at    timestamptz NOT NULL,
    attributes    jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(attributes) = 'object'),
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

INSERT INTO menu_checks (restaurant_id, state, reason, started_at, attributes)
SELECT
    id,
    CASE state WHEN 'ready' THEN 'found' ELSE 'failed' END,
    CASE WHEN no_domain_since IS NULL THEN state_reason ELSE 'no_domain' END,
    checked_at,
    jsonb_build_object(
        'finder_version', finder_version,
        'times_down', (state_reason IN ('unreachable', 'website_gone'))::integer,
        'error', NULL
    )
FROM restaurants r
WHERE state IN ('ready', 'failed')
    AND (website IS NOT NULL OR EXISTS (SELECT 1 FROM menus WHERE restaurant_id = r.id))
    -- 'no_menu' without a page that was read has another, unknown reason
    AND (state_reason IS DISTINCT FROM 'no_menu' OR EXISTS (SELECT 1 FROM pages_without_menu WHERE restaurant_id = r.id));

ALTER TABLE restaurants
    ALTER COLUMN state SET DEFAULT 'active',
    ADD COLUMN version integer NOT NULL DEFAULT 1;  -- of two savers of the same version, the second one is refused
UPDATE restaurants SET state = 'active' WHERE state <> 'deleted';
