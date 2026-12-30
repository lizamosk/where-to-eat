-- depends: 0004.restaurant-state

CREATE TABLE searches (
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    city       text NOT NULL,
    dish       text NOT NULL,
    result     text NOT NULL,
    total_ms   integer NOT NULL,
    attributes jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE job_runs (
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    job        text NOT NULL,
    total_ms   integer NOT NULL,
    attributes jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
