-- depends: 0003.domain-model

CREATE TABLE searches (
    id          uuid PRIMARY KEY DEFAULT uuidv7(),
    searched_at timestamptz NOT NULL,
    city        text NOT NULL,
    dish        text NOT NULL,
    result      text NOT NULL,
    total_ms    integer NOT NULL,
    attributes  jsonb NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE job_runs (
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    job        text NOT NULL,
    started_at timestamptz NOT NULL,
    total_ms   integer NOT NULL,
    attributes jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
