-- depends: 0003.domain-model

-- One state for a restaurant, and the reason in its own column. The domain has the lists of both

ALTER TABLE restaurants
    ADD COLUMN state_reason text,  -- why it is failed: 'no_menu', 'unreachable'...
    DROP COLUMN revision;          -- a check is saved only if the restaurant is still in that check

UPDATE restaurants SET
    state = 'failed',
    state_reason = CASE state WHEN 'failed' THEN 'error' ELSE state END,
    finder_version = coalesce(finder_version, 1)
WHERE state IN ('no_menu', 'blocked', 'unreachable', 'website_gone', 'failed');
