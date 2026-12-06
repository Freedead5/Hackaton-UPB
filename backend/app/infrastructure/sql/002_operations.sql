CREATE TABLE destinations (code TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE);
INSERT INTO destinations VALUES
    ('SCZ','Santa Cruz'), ('LPZ','La Paz'), ('CBB','Cochabamba'), ('SRE','Sucre'),
    ('ORU','Oruro'), ('POI','Potosí'), ('TJA','Tarija'), ('TDD','Trinidad'), ('CIJ','Cobija');

CREATE TABLE warehouses (code TEXT PRIMARY KEY, city TEXT NOT NULL REFERENCES destinations, label TEXT NOT NULL);
INSERT INTO warehouses VALUES ('BIMODAL','SCZ','Terminal Bimodal');

CREATE TABLE people (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name TEXT NOT NULL, identity_number TEXT NOT NULL, complement TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL, email TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (identity_number, complement)
);
CREATE TABLE operators (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username TEXT NOT NULL UNIQUE, name TEXT NOT NULL, password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','envios','recepcion','ventanilla')),
    enabled BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE TABLE buses (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code TEXT NOT NULL UNIQUE, plate TEXT NOT NULL UNIQUE,
    max_weight_kg NUMERIC(12,3) NOT NULL CHECK (max_weight_kg > 0),
    max_volume_cm3 NUMERIC(18,3) NOT NULL CHECK (max_volume_cm3 > 0),
    enabled BOOLEAN NOT NULL DEFAULT TRUE, notes TEXT
);
CREATE TABLE departures (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    bus_id BIGINT NOT NULL REFERENCES buses,
    origin TEXT NOT NULL REFERENCES destinations, destination TEXT NOT NULL REFERENCES destinations,
    scheduled_at TIMESTAMPTZ NOT NULL, estimated_arrival_at TIMESTAMPTZ NOT NULL,
    departed_at TIMESTAMPTZ, arrived_at TIMESTAMPTZ,
    parcel_limit INTEGER NOT NULL DEFAULT 40 CHECK (parcel_limit > 0),
    status TEXT NOT NULL DEFAULT 'programada'
        CHECK (status IN ('programada','en_carga','en_transito','llegada','cancelada','inhabilitada')),
    CHECK (origin <> destination AND estimated_arrival_at > scheduled_at),
    UNIQUE (bus_id, scheduled_at)
);
CREATE INDEX departures_route ON departures (origin, destination, scheduled_at);
CREATE TABLE guide_counters (
    destination TEXT NOT NULL REFERENCES destinations, local_date DATE NOT NULL,
    last_number INTEGER NOT NULL CHECK (last_number > 0), PRIMARY KEY (destination, local_date)
);

ALTER TABLE racks ADD COLUMN warehouse_code TEXT NOT NULL DEFAULT 'BIMODAL' REFERENCES warehouses,
    ADD COLUMN exterior_width INTEGER NOT NULL DEFAULT 240,
    ADD COLUMN exterior_height INTEGER NOT NULL DEFAULT 150,
    ADD COLUMN exterior_depth INTEGER NOT NULL DEFAULT 60;
CREATE TABLE rack_levels (
    rack_code TEXT NOT NULL REFERENCES racks, level INTEGER NOT NULL CHECK (level > 0),
    PRIMARY KEY (rack_code, level)
);
CREATE TABLE locker_modules (
    code TEXT PRIMARY KEY, warehouse_code TEXT NOT NULL REFERENCES warehouses, label TEXT NOT NULL
);
INSERT INTO locker_modules VALUES ('QR-BIMODAL','BIMODAL','Casilleros inteligentes');
ALTER TABLE slots
    ADD COLUMN warehouse_code TEXT NOT NULL DEFAULT 'BIMODAL' REFERENCES warehouses,
    ADD COLUMN module_code TEXT REFERENCES locker_modules,
    ADD COLUMN size TEXT NOT NULL DEFAULT 'pequeno' CHECK (size IN ('pequeno','mediano','grande')),
    ADD COLUMN nominal_width NUMERIC NOT NULL DEFAULT 40,
    ADD COLUMN nominal_height NUMERIC NOT NULL DEFAULT 40,
    ADD COLUMN nominal_depth NUMERIC NOT NULL DEFAULT 60,
    ADD COLUMN opening_width NUMERIC NOT NULL DEFAULT 40,
    ADD COLUMN opening_height NUMERIC NOT NULL DEFAULT 40,
    ADD COLUMN enabled BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN layout_row INTEGER NOT NULL DEFAULT 1,
    ADD COLUMN layout_column INTEGER NOT NULL DEFAULT 1,
    ADD COLUMN relative_width NUMERIC NOT NULL DEFAULT 1,
    ADD COLUMN relative_height NUMERIC NOT NULL DEFAULT 1,
    ADD COLUMN x NUMERIC NOT NULL DEFAULT 0,
    ADD COLUMN y NUMERIC NOT NULL DEFAULT 0,
    ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp();

ALTER TABLE parcels DROP CONSTRAINT parcels_status_check, DROP CONSTRAINT parcels_check,
    ADD COLUMN id BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
    ADD COLUMN sender_id BIGINT REFERENCES people,
    ADD COLUMN recipient_id BIGINT REFERENCES people,
    ADD COLUMN origin TEXT REFERENCES destinations,
    ADD COLUMN destination TEXT REFERENCES destinations,
    ADD COLUMN departure_id BIGINT REFERENCES departures,
    ADD COLUMN pieces INTEGER NOT NULL DEFAULT 1 CHECK (pieces > 0),
    ADD COLUMN description TEXT,
    ADD COLUMN special_conditions BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN can_rotate BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN size TEXT NOT NULL DEFAULT 'pequeno' CHECK (size IN ('pequeno','mediano','grande')),
    ADD COLUMN volume_cm3 DOUBLE PRECISION GENERATED ALWAYS AS (width * height * depth) STORED,
    ADD COLUMN registered_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    ADD COLUMN departed_at TIMESTAMPTZ, ADD COLUMN arrived_at TIMESTAMPTZ,
    ADD COLUMN stored_at TIMESTAMPTZ, ADD COLUMN available_at TIMESTAMPTZ,
    ADD COLUMN picked_up_at TIMESTAMPTZ, ADD COLUMN pickup_mode TEXT,
    ADD COLUMN observations TEXT,
    ADD CONSTRAINT parcel_logistic_state CHECK (status IN (
        'registrada','pendiente_transporte','asignada_bus','en_carga','en_transito','recibida_destino',
        'revision','espera_espacio','pendiente_deposito','almacenada_rack','almacenada_casillero',
        'disponible','retiro_en_proceso','entregada','cancelada')),
    ADD CONSTRAINT parcel_active_location CHECK (
        status NOT IN ('pendiente_deposito','almacenada_rack','almacenada_casillero','disponible','retiro_en_proceso')
        OR slot_code IS NOT NULL);
DROP INDEX unique_active_slot;
CREATE UNIQUE INDEX unique_active_slot ON parcels(slot_code)
    WHERE slot_code IS NOT NULL AND status NOT IN ('entregada','cancelada');
CREATE INDEX parcels_departure ON parcels(departure_id);
CREATE INDEX parcels_alerts ON parcels(available_at) WHERE status = 'disponible';
CREATE INDEX parcels_waiting ON parcels(received_at) WHERE status = 'espera_espacio';

UPDATE parcels p SET registered_at = p.received_at, arrived_at = p.received_at,
    destination = 'SCZ', pieces = CASE WHEN p.single_piece THEN 1 ELSE 2 END,
    stored_at = milestones.stored, available_at = milestones.stored, picked_up_at = milestones.picked
FROM (
    SELECT guide, MIN(occurred_at) FILTER (WHERE kind='deposito_confirmado') AS stored,
        MIN(occurred_at) FILTER (WHERE kind='retiro_confirmado') AS picked
    FROM parcel_events GROUP BY guide
) milestones WHERE p.guide = milestones.guide;

CREATE TABLE payments (
    guide TEXT PRIMARY KEY REFERENCES parcels(guide),
    mode TEXT NOT NULL CHECK (mode IN ('prepago','por_pagar')),
    total NUMERIC(14,2) NOT NULL CHECK (total >= 0),
    paid NUMERIC(14,2) NOT NULL DEFAULT 0 CHECK (paid >= 0 AND paid <= total),
    cancelled BOOLEAN NOT NULL DEFAULT FALSE
);
INSERT INTO payments (guide,mode,total) SELECT guide,
    CASE WHEN prepaid THEN 'prepago' ELSE 'por_pagar' END, 0 FROM parcels;
CREATE TABLE payment_transactions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    guide TEXT NOT NULL REFERENCES payments,
    amount NUMERIC(14,2) NOT NULL CHECK (amount > 0),
    method TEXT NOT NULL, operator_id BIGINT NOT NULL REFERENCES operators,
    paid_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    request_id UUID NOT NULL UNIQUE
);

ALTER TABLE parcel_events
    ADD COLUMN operator_id BIGINT REFERENCES operators,
    ADD COLUMN previous_state TEXT,
    ADD COLUMN next_state TEXT,
    ADD COLUMN previous_slot TEXT REFERENCES slots,
    ADD COLUMN notes TEXT;
CREATE TABLE storage_assignments (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    guide TEXT NOT NULL REFERENCES parcels(guide), slot_code TEXT NOT NULL REFERENCES slots,
    orientation JSONB, reserved_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    stored_at TIMESTAMPTZ, released_at TIMESTAMPTZ, operator_id BIGINT REFERENCES operators
);
CREATE UNIQUE INDEX assignment_active_slot ON storage_assignments(slot_code) WHERE released_at IS NULL;
CREATE UNIQUE INDEX assignment_active_guide ON storage_assignments(guide) WHERE released_at IS NULL;
INSERT INTO storage_assignments (guide,slot_code,reserved_at,stored_at,released_at)
SELECT guide,slot_code,received_at,stored_at,
    CASE WHEN status='entregada' THEN COALESCE(picked_up_at,received_at) END
FROM parcels WHERE slot_code IS NOT NULL;

CREATE TABLE locker_state (
    slot_code TEXT PRIMARY KEY REFERENCES slots, door_open BOOLEAN NOT NULL DEFAULT FALSE,
    parcel_present BOOLEAN NOT NULL DEFAULT FALSE, opened_at TIMESTAMPTZ,
    fail_next BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE qr_tokens (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, digest TEXT NOT NULL UNIQUE,
    guide TEXT NOT NULL REFERENCES parcels(guide), slot_code TEXT NOT NULL REFERENCES locker_state,
    expires_at TIMESTAMPTZ NOT NULL, used_at TIMESTAMPTZ, revoked_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX qr_one_active ON qr_tokens(guide) WHERE used_at IS NULL AND revoked_at IS NULL;
CREATE TABLE qr_limits (client_key TEXT NOT NULL, bucket BIGINT NOT NULL, attempts INTEGER NOT NULL,
    PRIMARY KEY (client_key,bucket));

CREATE TABLE alerts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, guide TEXT NOT NULL REFERENCES parcels(guide),
    kind TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    resolved_at TIMESTAMPTZ, UNIQUE (guide,kind)
);
CREATE TABLE notifications (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, guide TEXT NOT NULL REFERENCES parcels(guide),
    recipient_id BIGINT REFERENCES people, alert_id BIGINT REFERENCES alerts,
    channel TEXT NOT NULL CHECK (channel IN ('sms','whatsapp','email')),
    kind TEXT NOT NULL, message TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pendiente',
    attempts INTEGER NOT NULL DEFAULT 0, error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(), sent_at TIMESTAMPTZ, resolved_at TIMESTAMPTZ,
    UNIQUE (guide, channel, kind)
);
CREATE TABLE simulation_events (
    id UUID PRIMARY KEY, scenario TEXT NOT NULL, kind TEXT NOT NULL, occurred_at TIMESTAMPTZ NOT NULL,
    guide TEXT, slot_code TEXT REFERENCES slots, data JSONB NOT NULL
);
CREATE TABLE demo_runs (name TEXT PRIMARY KEY, seeded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp());
