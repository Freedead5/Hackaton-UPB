SELECT set_config('smartlocker.global_admin','on',true);

ALTER TABLE warehouses
    ADD COLUMN sunday_opening_time TIME NOT NULL DEFAULT '07:00',
    ADD COLUMN sunday_closing_time TIME NOT NULL DEFAULT '16:00',
    ADD COLUMN holiday_opening_time TIME NOT NULL DEFAULT '07:00',
    ADD COLUMN holiday_closing_time TIME NOT NULL DEFAULT '16:00';

ALTER TABLE slots ADD COLUMN opening_depth NUMERIC(8,2);
UPDATE slots SET opening_depth=depth WHERE opening_depth IS NULL;
ALTER TABLE slots ALTER COLUMN opening_depth SET NOT NULL;

CREATE TABLE warehouse_holidays (
    site_code TEXT NOT NULL REFERENCES warehouses(code) ON DELETE CASCADE,
    holiday DATE NOT NULL,
    label TEXT NOT NULL CHECK (length(label) BETWEEN 2 AND 120),
    PRIMARY KEY (site_code,holiday)
);
ALTER TABLE warehouse_holidays ENABLE ROW LEVEL SECURITY;
CREATE POLICY warehouse_holiday_site_access ON warehouse_holidays USING (
    smartlocker_is_admin() OR EXISTS (
        SELECT 1 FROM warehouses w WHERE w.code=warehouse_holidays.site_code AND (
            w.company_id=smartlocker_company_id() OR EXISTS (
                SELECT 1 FROM site_company_access a
                WHERE a.site_code=w.code AND a.company_id=smartlocker_company_id()
            )
        )
    )
) WITH CHECK (
    smartlocker_is_admin() OR EXISTS (
        SELECT 1 FROM warehouses w WHERE w.code=warehouse_holidays.site_code
          AND w.company_id=smartlocker_company_id()
    )
);
ALTER TABLE warehouse_holidays FORCE ROW LEVEL SECURITY;

GRANT SELECT,INSERT,UPDATE,DELETE ON warehouse_holidays TO smartlocker_app;

UPDATE warehouses
SET label='Bodega N. 19 · Terminal Bimodal · Trans Copacabana S.A.',
    opening_time='07:00',closing_time='20:00',
    sunday_opening_time='07:00',sunday_closing_time='16:00',
    holiday_opening_time='07:00',holiday_closing_time='16:00'
WHERE code='BIMODAL';

UPDATE companies SET active=FALSE WHERE id='boa-cargo';
UPDATE warehouses SET active=FALSE WHERE company_id='boa-cargo';
UPDATE buses SET enabled=FALSE WHERE transport_mode='aereo';

UPDATE slots s
SET width=50,height=CASE s.size
        WHEN 'pequeno' THEN 20 WHEN 'mediano' THEN 40 ELSE 60 END,
    depth=60,weight=CASE s.size
        WHEN 'pequeno' THEN 10 WHEN 'mediano' THEN 15 ELSE 25 END,
    nominal_width=50,nominal_height=CASE s.size
        WHEN 'pequeno' THEN 20 WHEN 'mediano' THEN 40 ELSE 60 END,
    nominal_depth=60,opening_width=48,opening_height=CASE s.size
        WHEN 'pequeno' THEN 18 WHEN 'mediano' THEN 38 ELSE 58 END,
    opening_depth=58,relative_width=1.25,relative_height=CASE s.size
        WHEN 'pequeno' THEN 1 WHEN 'mediano' THEN 2 ELSE 3 END
WHERE s.kind='casillero'
  AND NOT EXISTS (
      SELECT 1 FROM storage_assignments a
      WHERE a.slot_code=s.code AND a.released_at IS NULL
  )
  AND NOT EXISTS (
      SELECT 1 FROM capacity_requests r
      WHERE r.slot_code=s.code AND r.status='confirmada'
  )
  AND NOT EXISTS (
      SELECT 1 FROM locker_state l
      WHERE l.slot_code=s.code AND l.parcel_present
  );

SELECT set_config('smartlocker.global_admin','off',true);
