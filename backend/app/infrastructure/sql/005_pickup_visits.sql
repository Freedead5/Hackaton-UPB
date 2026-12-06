CREATE TABLE pickup_visits (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    guide TEXT NOT NULL UNIQUE REFERENCES parcels(guide),
    scheduled_at TIMESTAMPTZ,
    arrived_at TIMESTAMPTZ,
    acknowledged_at TIMESTAMPTZ,
    CHECK (scheduled_at IS NOT NULL OR arrived_at IS NOT NULL),
    CHECK (acknowledged_at IS NULL OR (arrived_at IS NOT NULL AND acknowledged_at >= arrived_at))
);

CREATE INDEX pickup_visits_by_arrival ON pickup_visits (arrived_at)
    WHERE arrived_at IS NOT NULL AND acknowledged_at IS NULL;
