-- depends: 0008.active-cities

-- menu_checks has replaced them
ALTER TABLE restaurants
    DROP COLUMN state_reason,
    DROP COLUMN checked_at,
    DROP COLUMN finder_version,
    DROP COLUMN no_domain_since;
