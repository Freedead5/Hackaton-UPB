ALTER TABLE companies
    ADD COLUMN transport_modes TEXT[] NOT NULL DEFAULT '{}',
    ADD COLUMN schedule_docs_url TEXT,
    ADD COLUMN schedule_access_status TEXT NOT NULL DEFAULT 'access_pending'
        CHECK (schedule_access_status IN ('access_pending','public_import','api_enabled'));

UPDATE companies SET transport_modes=ARRAY['terrestre'], schedule_docs_url=website_url
WHERE id IN ('trans-copacabana','el-dorado');
UPDATE companies SET website_url='https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda',
    schedule_docs_url='https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda'
WHERE id='trans-copacabana';
UPDATE companies SET transport_modes=ARRAY['aereo'], schedule_docs_url='https://www.gob.bo/tramites/transporte-de-carga-por-via-aerea'
WHERE id='boa-cargo';
UPDATE companies SET schedule_access_status='public_import'
WHERE id IN ('trans-copacabana','el-dorado');

INSERT INTO demo_tariffs
    (company_id,mode,operator,base_amount,per_kg,minimum,dimensional_divisor,valid_from,valid_until)
SELECT 'boa-cargo',mode,'BoA Cargo · referencia de demo',base_amount,per_kg,minimum,
       dimensional_divisor,valid_from,valid_until
FROM demo_tariffs WHERE company_id='trans-copacabana'
ON CONFLICT DO NOTHING;

ALTER TABLE buses
    ADD COLUMN source_kind TEXT NOT NULL DEFAULT 'legacy_unverified'
        CHECK (source_kind IN ('demo','operator_import','official_api','legacy_unverified')),
    ADD COLUMN capacity_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN plate_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN source_updated_at TIMESTAMPTZ,
    ADD COLUMN last_updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp();

ALTER TABLE departures
    ADD COLUMN source_kind TEXT NOT NULL DEFAULT 'legacy_unverified'
        CHECK (source_kind IN ('demo','operator_import','official_api','legacy_unverified')),
    ADD COLUMN source_updated_at TIMESTAMPTZ,
    ADD COLUMN last_updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    ADD COLUMN schedule_import_batch_id BIGINT;

ALTER TABLE parcels
    ADD COLUMN carrier_company_id TEXT REFERENCES companies,
    ADD COLUMN carrier_reference TEXT,
    ADD COLUMN service_type TEXT NOT NULL DEFAULT 'encomienda'
        CHECK (service_type IN ('encomienda','carga')),
    ADD COLUMN is_moving BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN corporate_account_code TEXT;

UPDATE parcels p SET carrier_company_id=d.company_id
FROM departures d WHERE p.departure_id=d.id AND p.carrier_company_id IS NULL;
UPDATE parcels SET carrier_company_id=company_id WHERE carrier_company_id IS NULL;
ALTER TABLE parcels ALTER COLUMN carrier_company_id SET NOT NULL;
CREATE INDEX parcels_carrier_company ON parcels(carrier_company_id,transport_mode);
CREATE UNIQUE INDEX parcels_carrier_reference_unique
    ON parcels(carrier_company_id,carrier_reference) WHERE carrier_reference IS NOT NULL;

ALTER TABLE payments DROP CONSTRAINT payments_mode_check;
ALTER TABLE payments ADD CONSTRAINT payments_mode_check
    CHECK (mode IN ('prepago','por_pagar','cuenta_corporativa'));

CREATE TABLE corporate_accounts (
    company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    name TEXT NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    locker_eligible BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (company_id,code)
);
ALTER TABLE parcels ADD CONSTRAINT parcel_corporate_account_fk
    FOREIGN KEY (company_id,corporate_account_code)
    REFERENCES corporate_accounts(company_id,code);

INSERT INTO corporate_accounts(company_id,code,name,active,locker_eligible) VALUES
    ('trans-copacabana','DEMO-CORP','Cuenta corporativa demo · Trans Copacabana',TRUE,TRUE),
    ('el-dorado','DEMO-CORP','Cuenta corporativa demo · El Dorado',TRUE,TRUE)
ON CONFLICT DO NOTHING;

CREATE TABLE locker_appointments (
    guide TEXT PRIMARY KEY REFERENCES parcels(guide),
    company_id TEXT NOT NULL REFERENCES companies(id),
    site_code TEXT NOT NULL REFERENCES warehouses(code),
    slot_code TEXT NOT NULL REFERENCES slots(code),
    scheduled_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'scheduled'
        CHECK (status IN ('scheduled','expired','returned_to_rack','completed','cancelled')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (expires_at = scheduled_at + INTERVAL '24 hours')
);
CREATE INDEX locker_appointments_site_time ON locker_appointments(site_code,scheduled_at,status);
INSERT INTO locker_appointments
    (guide,company_id,site_code,slot_code,scheduled_at,expires_at,status)
SELECT p.guide,p.company_id,p.site_code,p.slot_code,
       COALESCE(p.locker_pickup_at,p.available_at,p.stored_at,statement_timestamp()),
       COALESCE(p.locker_pickup_at,p.available_at,p.stored_at,statement_timestamp())+INTERVAL '24 hours',
       CASE WHEN COALESCE(p.locker_pickup_at,p.available_at,p.stored_at,statement_timestamp())
                     +INTERVAL '24 hours' <= clock_timestamp()
            THEN 'expired' ELSE 'scheduled' END
FROM parcels p JOIN slots s ON s.code=p.slot_code
WHERE p.status IN ('disponible','retiro_en_proceso') AND s.kind='casillero'
ON CONFLICT (guide) DO NOTHING;

CREATE TABLE schedule_import_batches (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_company_id TEXT NOT NULL REFERENCES companies(id),
    carrier_company_id TEXT NOT NULL REFERENCES companies(id),
    source_url TEXT NOT NULL,
    source_updated_at TIMESTAMPTZ NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    imported_by BIGINT NOT NULL REFERENCES operators(id),
    authorization_reference TEXT NOT NULL,
    entries_received INTEGER NOT NULL CHECK (entries_received > 0),
    entries_available INTEGER NOT NULL DEFAULT 0 CHECK (entries_available >= 0)
);
ALTER TABLE departures ADD CONSTRAINT departures_schedule_import_batch_fk
    FOREIGN KEY (schedule_import_batch_id) REFERENCES schedule_import_batches(id);
CREATE UNIQUE INDEX departures_import_identity
    ON departures(company_id,external_reference,scheduled_at) WHERE external_reference IS NOT NULL;

ALTER TABLE pickup_completions ADD COLUMN pickup_fee NUMERIC(12,2) NOT NULL DEFAULT 0
    CHECK (pickup_fee >= 0);

UPDATE warehouses SET pickup_window_hours=24 WHERE pickup_window_hours<>24;
ALTER TABLE warehouses DROP CONSTRAINT warehouses_pickup_window_hours_check;
ALTER TABLE warehouses ADD CONSTRAINT warehouses_pickup_window_24h CHECK (pickup_window_hours=24);
ALTER TABLE capacity_requests ADD COLUMN expired_at TIMESTAMPTZ;
UPDATE capacity_requests SET expired_at=created_at WHERE status='vencida';

CREATE OR REPLACE FUNCTION smartlocker_schedule_access() RETURNS BOOLEAN
LANGUAGE SQL STABLE AS $$
    SELECT COALESCE(current_setting('smartlocker.schedule_access', true) = 'on', false)
$$;
CREATE OR REPLACE FUNCTION smartlocker_schedule_import() RETURNS BOOLEAN
LANGUAGE SQL STABLE AS $$
    SELECT COALESCE(current_setting('smartlocker.schedule_import', true) = 'on', false)
$$;
CREATE OR REPLACE FUNCTION smartlocker_trip_load(p_departure_id BIGINT)
RETURNS TABLE(parcel_count BIGINT,weight_used DOUBLE PRECISION,volume_used DOUBLE PRECISION)
LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE schema_name TEXT := current_schema();
BEGIN
    RETURN QUERY EXECUTE format(
        'SELECT count(*)::BIGINT,COALESCE(sum(p.weight),0)::DOUBLE PRECISION,
                COALESCE(sum(p.volume_cm3),0)::DOUBLE PRECISION
         FROM %I.parcels p
         WHERE p.departure_id=$1 AND p.status<>''cancelada''',
        schema_name
    ) USING p_departure_id;
END
$$;

DROP POLICY bus_company_access ON buses;
CREATE POLICY bus_company_access ON buses USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR smartlocker_schedule_access()
) WITH CHECK (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR smartlocker_schedule_import()
);
DROP POLICY departure_company_access ON departures;
CREATE POLICY departure_company_access ON departures USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR smartlocker_schedule_access()
) WITH CHECK (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR smartlocker_schedule_import()
);

ALTER TABLE corporate_accounts ENABLE ROW LEVEL SECURITY;
CREATE POLICY corporate_account_company_access ON corporate_accounts USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id()
) WITH CHECK (
    smartlocker_is_admin() OR company_id=smartlocker_company_id()
);
ALTER TABLE locker_appointments ENABLE ROW LEVEL SECURITY;
CREATE POLICY locker_appointment_parcel_access ON locker_appointments USING (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR
    (smartlocker_public_access() AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.guide=locker_appointments.guide
          AND p.company_id=locker_appointments.company_id
    ))
) WITH CHECK (
    smartlocker_is_admin() OR company_id=smartlocker_company_id() OR
    (smartlocker_public_access() AND EXISTS (
        SELECT 1 FROM parcels p WHERE p.guide=locker_appointments.guide
          AND p.company_id=locker_appointments.company_id
    ))
);
ALTER TABLE schedule_import_batches ENABLE ROW LEVEL SECURITY;
CREATE POLICY schedule_import_owner_access ON schedule_import_batches USING (
    smartlocker_is_admin() OR owner_company_id=smartlocker_company_id()
) WITH CHECK (
    smartlocker_is_admin() OR owner_company_id=smartlocker_company_id()
);

DO $$
DECLARE schema_name TEXT := current_schema();
BEGIN
    EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA %I TO smartlocker_app', schema_name);
    EXECUTE format('GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA %I TO smartlocker_app', schema_name);
    EXECUTE format('GRANT EXECUTE ON FUNCTION %I.smartlocker_trip_load(BIGINT) TO smartlocker_app', schema_name);
END
$$;

ALTER TABLE corporate_accounts FORCE ROW LEVEL SECURITY;
ALTER TABLE locker_appointments FORCE ROW LEVEL SECURITY;
ALTER TABLE schedule_import_batches FORCE ROW LEVEL SECURITY;
