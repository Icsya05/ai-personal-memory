-- Candidate D1 migration, apply via Sites build workflow, not a request handler.
CREATE TABLE shiyi_site_links (
  actor_id TEXT PRIMARY KEY NOT NULL,
  instance TEXT NOT NULL UNIQUE,
  sealed TEXT,
  expires INTEGER,
  revision INTEGER NOT NULL DEFAULT 0
);
