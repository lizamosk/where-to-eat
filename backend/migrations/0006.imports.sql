-- depends: 0005.statistics

CREATE TABLE imports (
    source     text PRIMARY KEY,
    next_at    timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
