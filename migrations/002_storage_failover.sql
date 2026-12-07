-- Additive metadata for bounded Upstash checkpoints. Existing application
-- tables and their ids are preserved. Apply only to the selected database.
CREATE TABLE IF NOT EXISTS triada_storage_versions (
    scope text PRIMARY KEY,
    version text NOT NULL,
    recovered text
);

CREATE TABLE IF NOT EXISTS triada_storage_receipts (
    scope text NOT NULL,
    id text NOT NULL,
    fingerprint text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (scope, id)
);
CREATE INDEX IF NOT EXISTS idx_triada_receipts_created ON triada_storage_receipts (scope, created_at DESC);
