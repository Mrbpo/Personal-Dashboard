CREATE TABLE recording_titles (
  owner_id text NOT NULL,
  recording_id text NOT NULL CHECK (recording_id ~ '^[a-f0-9]{64}$'),
  display_title text NOT NULL CHECK (char_length(display_title) BETWEEN 1 AND 200),
  previous_titles text[] NOT NULL DEFAULT '{}',
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (owner_id, recording_id)
);
