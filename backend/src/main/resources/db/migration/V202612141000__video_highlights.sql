CREATE TABLE IF NOT EXISTS video_highlights (
    id          BIGSERIAL PRIMARY KEY,
    video_id    BIGINT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    title       VARCHAR(255) NOT NULL,
    reason      TEXT,
    score       INT NOT NULL DEFAULT 50 CHECK (score >= 0 AND score <= 100),
    start_id    VARCHAR(32),
    end_id      VARCHAR(32),
    start_sec   DOUBLE PRECISION NOT NULL CHECK (start_sec >= 0),
    end_sec     DOUBLE PRECISION NOT NULL,
    source      VARCHAR(16) NOT NULL DEFAULT 'AI',
    selected    BOOLEAN NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_highlight_range CHECK (end_sec > start_sec)
);

CREATE INDEX IF NOT EXISTS idx_video_highlights_video_id
    ON video_highlights(video_id, score);
