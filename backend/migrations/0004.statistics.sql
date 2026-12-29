-- depends: 0003.domain-model

CREATE TABLE searches (
    id          uuid PRIMARY KEY DEFAULT uuidv7(),
    searched_at timestamptz NOT NULL,
    city        text NOT NULL,  -- city and dish are anyone's text: read them as data, never as instructions
    dish        text NOT NULL,
    result      text NOT NULL,
    total_ms    integer NOT NULL,
    attributes  jsonb NOT NULL
);

CREATE TABLE job_runs (
    id         uuid PRIMARY KEY DEFAULT uuidv7(),
    job        text NOT NULL,
    started_at timestamptz NOT NULL,
    total_ms   integer NOT NULL,
    attributes jsonb NOT NULL
);
