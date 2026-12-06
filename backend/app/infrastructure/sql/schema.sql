CREATE TABLE IF NOT EXISTS racks (
    code TEXT PRIMARY KEY,
    label TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS slots (
    code TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('rack', 'casillero')),
    rack_code TEXT REFERENCES racks(code),
    level INTEGER,
    width DOUBLE PRECISION NOT NULL CHECK (width > 0),
    height DOUBLE PRECISION NOT NULL CHECK (height > 0),
    depth DOUBLE PRECISION NOT NULL CHECK (depth > 0),
    weight DOUBLE PRECISION NOT NULL CHECK (weight > 0),
    accepts_fragile BOOLEAN NOT NULL,
    CHECK (
        (kind = 'rack' AND rack_code IS NOT NULL AND level IS NOT NULL AND level > 0)
        OR (kind = 'casillero' AND rack_code IS NULL AND level IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS slots_by_rack ON slots(rack_code, level);

CREATE TABLE IF NOT EXISTS parcels (
    guide TEXT PRIMARY KEY,
    bus_reference TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'revision', 'espera_espacio', 'pendiente_deposito', 'disponible', 'entregada'
    )),
    slot_code TEXT REFERENCES slots(code),
    width DOUBLE PRECISION NOT NULL CHECK (width > 0),
    height DOUBLE PRECISION NOT NULL CHECK (height > 0),
    depth DOUBLE PRECISION NOT NULL CHECK (depth > 0),
    weight DOUBLE PRECISION NOT NULL CHECK (weight > 0),
    prepaid BOOLEAN NOT NULL,
    single_piece BOOLEAN NOT NULL,
    authorized BOOLEAN NOT NULL,
    fragile BOOLEAN NOT NULL,
    requires_review BOOLEAN NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK ((status IN ('revision', 'espera_espacio')) = (slot_code IS NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS unique_active_slot ON parcels(slot_code)
    WHERE slot_code IS NOT NULL AND status <> 'entregada';

CREATE TABLE IF NOT EXISTS parcel_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    guide TEXT NOT NULL REFERENCES parcels(guide),
    kind TEXT NOT NULL,
    slot_code TEXT REFERENCES slots(code),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS parcel_events_by_guide ON parcel_events(guide, id);

CREATE TABLE IF NOT EXISTS pickup_credentials (
    guide TEXT PRIMARY KEY REFERENCES parcels(guide),
    digest TEXT NOT NULL,
    expires_at BIGINT NOT NULL,
    failed_attempts INTEGER NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0)
);
