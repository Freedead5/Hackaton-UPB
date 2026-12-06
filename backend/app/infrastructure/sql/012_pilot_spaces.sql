ALTER TABLE companies ADD COLUMN logo_path TEXT
    CHECK (logo_path ~ '^/brand/operators/[a-z0-9-]+\.(svg|png|webp|jpg)$');

ALTER TABLE buses DROP CONSTRAINT buses_source_kind_check,
    ADD CONSTRAINT buses_source_kind_check CHECK (
        source_kind IN ('demo','operator_import','official_api','legacy_unverified','registered'));
ALTER TABLE departures DROP CONSTRAINT departures_source_kind_check,
    ADD CONSTRAINT departures_source_kind_check CHECK (
        source_kind IN ('demo','operator_import','official_api','legacy_unverified','registered'));

ALTER TABLE commercial_contracts ADD COLUMN supply_model TEXT
    CHECK (supply_model IN ('venta','alquiler')),
    ADD COLUMN subscription_reference TEXT,
    ADD COLUMN maintenance_reference TEXT;

CREATE TABLE platform_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    operator_id BIGINT NOT NULL REFERENCES operators,
    company_id TEXT NOT NULL REFERENCES companies,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE trip_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    departure_id BIGINT NOT NULL REFERENCES departures,
    operator_id BIGINT NOT NULL REFERENCES operators,
    action TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}',
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE customer_accounts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT true
);
CREATE TABLE customer_shipments (
    account_id BIGINT NOT NULL REFERENCES customer_accounts,
    guide TEXT NOT NULL REFERENCES parcels(guide),
    verified_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (account_id,guide),
    UNIQUE (guide)
);

ALTER TABLE platform_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY platform_event_access ON platform_events USING (smartlocker_is_admin());
ALTER TABLE platform_events FORCE ROW LEVEL SECURITY;
ALTER TABLE trip_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY trip_event_access ON trip_events USING (
    smartlocker_is_admin() OR EXISTS (
        SELECT 1 FROM departures d WHERE d.id=trip_events.departure_id AND d.company_id=smartlocker_company_id()
    )
);
ALTER TABLE trip_events FORCE ROW LEVEL SECURITY;

CREATE TRIGGER platform_events_append_only
BEFORE UPDATE OR DELETE ON platform_events FOR EACH ROW EXECUTE FUNCTION prevent_event_mutation();
CREATE TRIGGER trip_events_append_only
BEFORE UPDATE OR DELETE ON trip_events FOR EACH ROW EXECUTE FUNCTION prevent_event_mutation();

CREATE FUNCTION smartlocker_at_operator_site(p_site TEXT) RETURNS BOOLEAN LANGUAGE SQL STABLE AS $$
    SELECT NULLIF(current_setting('smartlocker.fixed_site', true),'') IS NULL
        OR p_site = NULLIF(current_setting('smartlocker.fixed_site', true),'');
$$;
DROP POLICY parcel_company_access ON parcels;
CREATE POLICY parcel_company_access ON parcels USING (
    smartlocker_is_admin() OR smartlocker_public_access()
    OR (company_id=smartlocker_company_id() AND smartlocker_at_operator_site(site_code))
) WITH CHECK (
    smartlocker_is_admin() OR smartlocker_public_access()
    OR (company_id=smartlocker_company_id() AND smartlocker_at_operator_site(site_code))
);
CREATE POLICY operator_site_scope ON warehouses AS RESTRICTIVE USING (
    smartlocker_is_admin() OR smartlocker_at_operator_site(code)
);
CREATE POLICY warehouse_public_hours ON warehouses FOR SELECT USING (smartlocker_public_access());

GRANT SELECT,INSERT ON platform_events,trip_events,customer_shipments TO smartlocker_app;
GRANT SELECT,INSERT ON customer_accounts TO smartlocker_app;
GRANT USAGE,SELECT ON SEQUENCE platform_events_id_seq,trip_events_id_seq,customer_accounts_id_seq TO smartlocker_app;
