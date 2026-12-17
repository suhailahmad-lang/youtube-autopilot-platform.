CREATE TABLE channel_profiles (
  channel_id UUID PRIMARY KEY REFERENCES channels(id) ON DELETE CASCADE,
  niche VARCHAR(160) NOT NULL,
  target_audience TEXT NOT NULL DEFAULT '',
  primary_language VARCHAR(64) NOT NULL DEFAULT 'English',
  content_pillars JSONB NOT NULL DEFAULT '[]'::jsonb,
  brand_voice VARCHAR(120) NOT NULL DEFAULT 'Clear and engaging',
  default_video_format VARCHAR(24) NOT NULL DEFAULT 'short'
    CHECK (default_video_format IN ('short', 'long_form', 'both')),
  videos_per_week INTEGER NOT NULL DEFAULT 5 CHECK (videos_per_week BETWEEN 1 AND 21),
  timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Kolkata',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE channel_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE channel_profiles FORCE ROW LEVEL SECURITY;
CREATE POLICY channel_profiles_owner_policy ON channel_profiles
  USING (EXISTS (
    SELECT 1 FROM channels c
    WHERE c.id = channel_id
      AND c.owner_id = nullif(current_setting('app.owner_id', true), '')::uuid
  ))
  WITH CHECK (EXISTS (
    SELECT 1 FROM channels c
    WHERE c.id = channel_id
      AND c.owner_id = nullif(current_setting('app.owner_id', true), '')::uuid
  ));

GRANT SELECT, INSERT, UPDATE ON channel_profiles TO youtube_api;
GRANT SELECT ON channel_profiles TO youtube_worker;
