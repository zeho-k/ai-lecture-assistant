CREATE TABLE IF NOT EXISTS courses (
    owner bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE, name text NOT NULL,
    PRIMARY KEY(owner, name)
);
CREATE TABLE IF NOT EXISTS lecture_details (
    lecture bigint PRIMARY KEY REFERENCES lectures(id) ON DELETE CASCADE,
    created text NOT NULL, files integer NOT NULL, has_notes integer NOT NULL, bytes bigint NOT NULL
);
CREATE TABLE IF NOT EXISTS quiz_runs (
    id text PRIMARY KEY, owner bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status text NOT NULL, body text NOT NULL, created text NOT NULL
);
CREATE TABLE IF NOT EXISTS quiz_sources (
    run text NOT NULL REFERENCES quiz_runs(id) ON DELETE CASCADE,
    lecture bigint NOT NULL REFERENCES lectures(id) ON DELETE CASCADE, PRIMARY KEY(run,lecture)
);
CREATE TABLE IF NOT EXISTS quiz_usage (
    owner bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day text NOT NULL, used integer NOT NULL, PRIMARY KEY(owner,day)
);
CREATE TABLE IF NOT EXISTS attempt_meta (
    attempt bigint PRIMARY KEY REFERENCES attempts(id) ON DELETE CASCADE,
    day text, reviewed integer NOT NULL DEFAULT 0
);
