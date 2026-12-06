DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='smartlocker_app') THEN
        CREATE ROLE smartlocker_app NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOREPLICATION NOBYPASSRLS;
    END IF;
END
$$;

CREATE TABLE companies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    website_url TEXT,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

INSERT INTO companies (id, name, website_url) VALUES
    ('trans-copacabana', 'Trans Copacabana S.A.', NULL),
    ('el-dorado', 'El Dorado', 'https://www.flotaeldorado.com/'),
    ('boa-cargo', 'Boliviana de Aviación · BoA Cargo', 'https://www.boa.bo/')
ON CONFLICT (id) DO NOTHING;

ALTER TABLE warehouses
    ADD COLUMN company_id TEXT REFERENCES companies,
    ADD COLUMN site_type TEXT NOT NULL DEFAULT 'terminal'
        CHECK (site_type IN ('terminal', 'airport', 'other')),
    ADD COLUMN opening_time TIME NOT NULL DEFAULT '06:00',
    ADD COLUMN closing_time TIME NOT NULL DEFAULT '22:00',
    ADD COLUMN pickup_window_hours INTEGER NOT NULL DEFAULT 24 CHECK (pickup_window_hours > 0),
    ADD COLUMN timezone TEXT NOT NULL DEFAULT 'America/La_Paz',
    ADD COLUMN website_url TEXT,
    ADD COLUMN active BOOLEAN NOT NULL DEFAULT TRUE;
UPDATE warehouses SET company_id='trans-copacabana' WHERE company_id IS NULL;
ALTER TABLE warehouses ALTER COLUMN company_id SET NOT NULL;
UPDATE warehouses SET label='Terminal Bimodal · Trans Copacabana S.A.' WHERE code='BIMODAL';

CREATE TABLE site_company_access (
    site_code TEXT NOT NULL REFERENCES warehouses(code) ON DELETE CASCADE,
    company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    PRIMARY KEY (site_code, company_id)
);

ALTER TABLE operators
    ADD COLUMN company_id TEXT DEFAULT 'trans-copacabana' REFERENCES companies,
    ADD COLUMN site_code TEXT REFERENCES warehouses;
UPDATE operators SET company_id='trans-copacabana',site_code='BIMODAL'
WHERE role <> 'admin' AND company_id IS NULL;
UPDATE operators SET company_id='trans-copacabana',site_code='BIMODAL'
WHERE role='admin' AND company_id IS NULL;

ALTER TABLE people ADD COLUMN company_id TEXT REFERENCES companies;
UPDATE people SET company_id='trans-copacabana' WHERE company_id IS NULL;
ALTER TABLE people ALTER COLUMN company_id SET NOT NULL;
ALTER TABLE people DROP CONSTRAINT people_identity_number_complement_key;
ALTER TABLE people ADD CONSTRAINT people_company_identity_unique
    UNIQUE (company_id, identity_number, complement);

ALTER TABLE parcels
    ADD COLUMN company_id TEXT REFERENCES companies,
    ADD COLUMN site_code TEXT REFERENCES warehouses,
    ADD COLUMN air_ready_at TIMESTAMPTZ;
UPDATE parcels SET company_id='trans-copacabana',site_code='BIMODAL'
WHERE company_id IS NULL;
ALTER TABLE parcels ALTER COLUMN company_id SET NOT NULL;
CREATE INDEX parcels_company_status ON parcels(company_id,status,registered_at DESC);

ALTER TABLE buses
    ADD COLUMN company_id TEXT DEFAULT 'trans-copacabana' REFERENCES companies,
    ADD COLUMN website_url TEXT;
UPDATE buses SET company_id='trans-copacabana' WHERE company_id IS NULL;
ALTER TABLE buses ALTER COLUMN company_id SET NOT NULL;
ALTER TABLE buses DROP CONSTRAINT buses_code_key;
ALTER TABLE buses DROP CONSTRAINT buses_plate_key;
ALTER TABLE buses ADD CONSTRAINT buses_company_code_unique UNIQUE(company_id,code);
ALTER TABLE buses ADD CONSTRAINT buses_company_plate_unique UNIQUE(company_id,plate);

ALTER TABLE departures
    ADD COLUMN company_id TEXT DEFAULT 'trans-copacabana' REFERENCES companies,
    ADD COLUMN source_url TEXT,
    ADD COLUMN external_reference TEXT;
UPDATE departures d SET company_id=b.company_id FROM buses b
WHERE d.bus_id=b.id AND d.company_id IS NULL;
ALTER TABLE departures ALTER COLUMN company_id SET NOT NULL;
CREATE INDEX departures_company_route ON departures(company_id,origin,destination,scheduled_at);

ALTER TABLE demo_tariffs ADD COLUMN company_id TEXT REFERENCES companies;
UPDATE demo_tariffs SET company_id='trans-copacabana' WHERE company_id IS NULL;
ALTER TABLE demo_tariffs ALTER COLUMN company_id SET NOT NULL;
ALTER TABLE demo_tariffs DROP CONSTRAINT demo_tariffs_pkey;
ALTER TABLE demo_tariffs ADD PRIMARY KEY(company_id,mode);
INSERT INTO demo_tariffs (company_id,mode,operator,base_amount,per_kg,minimum,dimensional_divisor,
                          valid_from,valid_until)
SELECT 'el-dorado',mode,operator,base_amount,per_kg,minimum,dimensional_divisor,valid_from,valid_until
FROM demo_tariffs WHERE company_id='trans-copacabana'
ON CONFLICT DO NOTHING;

CREATE TABLE commercial_contracts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id TEXT NOT NULL REFERENCES companies(id),
    site_code TEXT NOT NULL REFERENCES warehouses(code),
    modality TEXT NOT NULL CHECK (modality IN ('dedicated_monthly','shared_monthly')),
    contracted_capacity INTEGER NOT NULL CHECK (contracted_capacity > 0),
    monthly_fee NUMERIC(12,2) NOT NULL CHECK (monthly_fee >= 0),
    setup_fee NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (setup_fee >= 0),
    pickup_fee NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (pickup_fee >= 0),
    active_from DATE NOT NULL DEFAULT ((CURRENT_TIMESTAMP AT TIME ZONE 'America/La_Paz')::date),
    active_until DATE CHECK (active_until >= active_from),
    UNIQUE(company_id,site_code,active_from)
);

CREATE TABLE capacity_requests (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    guide TEXT NOT NULL REFERENCES parcels(guide),
    company_id TEXT NOT NULL REFERENCES companies(id),
    site_code TEXT NOT NULL REFERENCES warehouses(code),
    size TEXT NOT NULL CHECK (size IN ('pequeno','mediano','grande')),
    requested_from TIMESTAMPTZ NOT NULL,
    requested_until TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'solicitada','confirmada','sin_cupo','cancelada','vencida','retirada','retornada_rack'
    )),
    slot_code TEXT REFERENCES slots(code),
    reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    confirmed_at TIMESTAMPTZ,
    CHECK (requested_until > requested_from)
);
CREATE UNIQUE INDEX capacity_request_active_guide
    ON capacity_requests(guide) WHERE status IN ('solicitada','confirmada');
CREATE INDEX capacity_requests_site_window
    ON capacity_requests(site_code,size,requested_from,requested_until,status);

CREATE FUNCTION smartlocker_site_capacity(
    p_site TEXT, p_size TEXT, p_from TIMESTAMPTZ, p_until TIMESTAMPTZ
) RETURNS INTEGER
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE available INTEGER;
DECLARE schema_name TEXT := current_schema();
DECLARE permitted BOOLEAN;
BEGIN
    EXECUTE format(
        'SELECT EXISTS (SELECT 1 FROM %I.warehouses w WHERE w.code=$1 AND (
            %I.smartlocker_is_admin() OR w.company_id=%I.smartlocker_company_id() OR
            EXISTS (SELECT 1 FROM %I.site_company_access a
                    WHERE a.site_code=w.code AND a.company_id=%I.smartlocker_company_id())
        ))', schema_name, schema_name, schema_name, schema_name, schema_name
    ) INTO permitted USING p_site;
    IF p_until <= p_from OR NOT permitted THEN
        RETURN 0;
    END IF;
    EXECUTE format(
        'SELECT count(*)::INTEGER FROM %I.slots s
         WHERE s.warehouse_code=$1 AND s.kind=''casillero'' AND s.enabled
           AND CASE s.size WHEN ''pequeno'' THEN 1 WHEN ''mediano'' THEN 2 ELSE 3 END
               >= CASE $2 WHEN ''pequeno'' THEN 1 WHEN ''mediano'' THEN 2 ELSE 3 END
           AND NOT EXISTS (
               SELECT 1 FROM %I.storage_assignments a
               WHERE a.slot_code=s.code AND a.released_at IS NULL
           )
           AND NOT EXISTS (
               SELECT 1 FROM %I.capacity_requests r
               WHERE r.slot_code=s.code AND r.status=''confirmada''
                 AND r.requested_from < $4 AND r.requested_until > $3
           )', schema_name, schema_name, schema_name
    ) INTO available USING p_site,p_size,p_from,p_until;
    RETURN available;
END;
$$;

CREATE FUNCTION smartlocker_slot_free(p_slot TEXT) RETURNS BOOLEAN
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE schema_name TEXT := current_schema();
DECLARE available BOOLEAN;
BEGIN
    EXECUTE format(
        'SELECT NOT EXISTS (
            SELECT 1 FROM %I.storage_assignments
            WHERE slot_code=$1 AND released_at IS NULL
        )', schema_name
    ) INTO available USING p_slot;
    RETURN available;
END;
$$;

CREATE TABLE pickup_completions (
    guide TEXT PRIMARY KEY REFERENCES parcels(guide),
    company_id TEXT NOT NULL REFERENCES companies(id),
    site_code TEXT NOT NULL REFERENCES warehouses(code),
    completed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    pickup_mode TEXT NOT NULL CHECK (pickup_mode IN ('autonomo','asistido'))
);

ALTER TABLE parcel_events ADD COLUMN actor_kind TEXT NOT NULL DEFAULT 'operador'
    CHECK (actor_kind IN ('operador','autoservicio','sistema'));

CREATE OR REPLACE FUNCTION smartlocker_company_id() RETURNS TEXT
LANGUAGE SQL STABLE AS $$
    SELECT NULLIF(current_setting('smartlocker.company_id', true), '')
$$;
CREATE OR REPLACE FUNCTION smartlocker_is_admin() RETURNS BOOLEAN
LANGUAGE SQL STABLE AS $$
    SELECT COALESCE(current_setting('smartlocker.global_admin', true) = 'on', false)
$$;
CREATE OR REPLACE FUNCTION smartlocker_public_access() RETURNS BOOLEAN
LANGUAGE SQL STABLE AS $$
    SELECT COALESCE(current_setting('smartlocker.public_access', true) = 'on', false)
$$;

ALTER TABLE warehouses ENABLE ROW LEVEL SECURITY;
CREATE POLICY warehouse_company_access ON warehouses USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR
    EXISTS (SELECT 1 FROM site_company_access a
            WHERE a.site_code=warehouses.code AND a.company_id=smartlocker_company_id())
);
ALTER TABLE racks ENABLE ROW LEVEL SECURITY;
CREATE POLICY rack_site_access ON racks USING (
    smartlocker_is_admin() OR EXISTS (
        SELECT 1 FROM warehouses w WHERE w.code=racks.warehouse_code
    )
);
ALTER TABLE slots ENABLE ROW LEVEL SECURITY;
CREATE POLICY slot_site_access ON slots USING (
    smartlocker_is_admin() OR EXISTS (
        SELECT 1 FROM warehouses w WHERE w.code=slots.warehouse_code
    ) OR (smartlocker_public_access() AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.slot_code=slots.code
    ))
) WITH CHECK (
    smartlocker_is_admin() OR EXISTS (
        SELECT 1 FROM warehouses w WHERE w.code=slots.warehouse_code
    ) OR (smartlocker_public_access() AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.slot_code=slots.code
    ))
);
ALTER TABLE locker_modules ENABLE ROW LEVEL SECURITY;
CREATE POLICY locker_module_site_access ON locker_modules USING (
    smartlocker_is_admin() OR EXISTS (
        SELECT 1 FROM warehouses w WHERE w.code=locker_modules.warehouse_code
    )
);
ALTER TABLE rack_levels ENABLE ROW LEVEL SECURITY;
CREATE POLICY rack_level_site_access ON rack_levels USING (
    smartlocker_is_admin() OR EXISTS (
        SELECT 1 FROM racks r WHERE r.code=rack_levels.rack_code
    )
);

ALTER TABLE people ENABLE ROW LEVEL SECURITY;
CREATE POLICY people_company_access ON people USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id()
);
ALTER TABLE parcels ENABLE ROW LEVEL SECURITY;
CREATE POLICY parcel_company_access ON parcels USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR smartlocker_public_access()
) WITH CHECK (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR smartlocker_public_access()
);
ALTER TABLE buses ENABLE ROW LEVEL SECURITY;
CREATE POLICY bus_company_access ON buses USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id()
) WITH CHECK (
    smartlocker_is_admin() OR company_id=smartlocker_company_id()
);
ALTER TABLE departures ENABLE ROW LEVEL SECURITY;
CREATE POLICY departure_company_access ON departures USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id()
) WITH CHECK (
    smartlocker_is_admin() OR company_id=smartlocker_company_id()
);
ALTER TABLE demo_tariffs ENABLE ROW LEVEL SECURITY;
CREATE POLICY tariff_company_access ON demo_tariffs USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id()
) WITH CHECK (
    smartlocker_is_admin() OR company_id=smartlocker_company_id()
);

ALTER TABLE payments ENABLE ROW LEVEL SECURITY;
CREATE POLICY payment_parcel_access ON payments USING (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=payments.guide)
) WITH CHECK (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=payments.guide)
);
ALTER TABLE payment_transactions ENABLE ROW LEVEL SECURITY;
CREATE POLICY payment_transaction_parcel_access ON payment_transactions USING (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=payment_transactions.guide)
) WITH CHECK (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=payment_transactions.guide)
);
ALTER TABLE parcel_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY parcel_event_parcel_access ON parcel_events USING (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=parcel_events.guide)
) WITH CHECK (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=parcel_events.guide)
);
ALTER TABLE storage_assignments ENABLE ROW LEVEL SECURITY;
CREATE POLICY assignment_parcel_access ON storage_assignments USING (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=storage_assignments.guide)
) WITH CHECK (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=storage_assignments.guide)
);
ALTER TABLE locker_state ENABLE ROW LEVEL SECURITY;
CREATE POLICY locker_state_site_access ON locker_state USING (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM slots s WHERE s.code=locker_state.slot_code)
    OR (smartlocker_public_access() AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.slot_code=locker_state.slot_code
    ))
) WITH CHECK (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM slots s WHERE s.code=locker_state.slot_code)
    OR (smartlocker_public_access() AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.slot_code=locker_state.slot_code
    ))
);
ALTER TABLE qr_tokens ENABLE ROW LEVEL SECURITY;
CREATE POLICY qr_token_parcel_access ON qr_tokens USING (
    smartlocker_is_admin() OR smartlocker_public_access() OR
    EXISTS (SELECT 1 FROM parcels p WHERE p.guide=qr_tokens.guide)
) WITH CHECK (
    smartlocker_is_admin() OR smartlocker_public_access() OR
    EXISTS (SELECT 1 FROM parcels p WHERE p.guide=qr_tokens.guide)
);
ALTER TABLE alerts ENABLE ROW LEVEL SECURITY;
CREATE POLICY alert_parcel_access ON alerts USING (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=alerts.guide)
) WITH CHECK (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=alerts.guide)
);
ALTER TABLE notifications ENABLE ROW LEVEL SECURITY;
CREATE POLICY notification_parcel_access ON notifications USING (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=notifications.guide)
) WITH CHECK (
    smartlocker_is_admin() OR EXISTS (SELECT 1 FROM parcels p WHERE p.guide=notifications.guide)
);
ALTER TABLE pickup_visits ENABLE ROW LEVEL SECURITY;
CREATE POLICY pickup_visit_parcel_access ON pickup_visits USING (
    smartlocker_is_admin() OR smartlocker_public_access() OR
    EXISTS (SELECT 1 FROM parcels p WHERE p.guide=pickup_visits.guide)
) WITH CHECK (
    smartlocker_is_admin() OR smartlocker_public_access() OR
    EXISTS (SELECT 1 FROM parcels p WHERE p.guide=pickup_visits.guide)
);
ALTER TABLE capacity_requests ENABLE ROW LEVEL SECURITY;
CREATE POLICY capacity_request_company_access ON capacity_requests USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR
    (smartlocker_public_access() AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.guide=capacity_requests.guide
          AND p.company_id=capacity_requests.company_id
    ))
) WITH CHECK (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR
    (smartlocker_public_access() AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.guide=capacity_requests.guide
          AND p.company_id=capacity_requests.company_id
    ))
);
ALTER TABLE pickup_completions ENABLE ROW LEVEL SECURITY;
CREATE POLICY pickup_completion_company_access ON pickup_completions USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR
    (smartlocker_public_access() AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.guide=pickup_completions.guide
          AND p.company_id=pickup_completions.company_id
    ))
) WITH CHECK (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR
    (smartlocker_public_access() AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.guide=pickup_completions.guide
          AND p.company_id=pickup_completions.company_id
    ))
);
ALTER TABLE simulation_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY simulation_event_company_access ON simulation_events USING (
    smartlocker_is_admin() OR (guide IS NOT NULL AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.guide=simulation_events.guide
    ))
) WITH CHECK (
    smartlocker_is_admin() OR (guide IS NOT NULL AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.guide=simulation_events.guide
    ))
);

ALTER TABLE commercial_contracts ENABLE ROW LEVEL SECURITY;
CREATE POLICY contract_company_access ON commercial_contracts USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id()
) WITH CHECK (
    smartlocker_is_admin() OR company_id=smartlocker_company_id()
);

DO $$
DECLARE schema_name TEXT := current_schema();
BEGIN
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO smartlocker_app', schema_name);
    EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA %I TO smartlocker_app',
                   schema_name);
    EXECUTE format('GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA %I TO smartlocker_app', schema_name);
    EXECUTE format('GRANT smartlocker_app TO %I', current_user);
END
$$;

ALTER TABLE warehouses FORCE ROW LEVEL SECURITY;
ALTER TABLE racks FORCE ROW LEVEL SECURITY;
ALTER TABLE slots FORCE ROW LEVEL SECURITY;
ALTER TABLE locker_modules FORCE ROW LEVEL SECURITY;
ALTER TABLE rack_levels FORCE ROW LEVEL SECURITY;
ALTER TABLE people FORCE ROW LEVEL SECURITY;
ALTER TABLE parcels FORCE ROW LEVEL SECURITY;
ALTER TABLE buses FORCE ROW LEVEL SECURITY;
ALTER TABLE departures FORCE ROW LEVEL SECURITY;
ALTER TABLE demo_tariffs FORCE ROW LEVEL SECURITY;
ALTER TABLE payments FORCE ROW LEVEL SECURITY;
ALTER TABLE payment_transactions FORCE ROW LEVEL SECURITY;
ALTER TABLE parcel_events FORCE ROW LEVEL SECURITY;
ALTER TABLE storage_assignments FORCE ROW LEVEL SECURITY;
ALTER TABLE locker_state FORCE ROW LEVEL SECURITY;
ALTER TABLE qr_tokens FORCE ROW LEVEL SECURITY;
ALTER TABLE alerts FORCE ROW LEVEL SECURITY;
ALTER TABLE notifications FORCE ROW LEVEL SECURITY;
ALTER TABLE pickup_visits FORCE ROW LEVEL SECURITY;
ALTER TABLE capacity_requests FORCE ROW LEVEL SECURITY;
ALTER TABLE pickup_completions FORCE ROW LEVEL SECURITY;
ALTER TABLE simulation_events FORCE ROW LEVEL SECURITY;
ALTER TABLE commercial_contracts FORCE ROW LEVEL SECURITY;
