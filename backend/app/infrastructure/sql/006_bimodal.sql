ALTER TABLE destinations ADD COLUMN province BOOLEAN NOT NULL DEFAULT FALSE;
UPDATE destinations SET name = 'Santa Cruz de la Sierra' WHERE code = 'SCZ';
INSERT INTO destinations (code, name, province) VALUES
    ('SCZ-ABI', 'Andrés Ibáñez', TRUE), ('SCZ-ASA', 'Ángel Sandoval', TRUE),
    ('SCZ-CHI', 'Chiquitos', TRUE), ('SCZ-COR', 'Cordillera', TRUE),
    ('SCZ-FLO', 'Florida', TRUE), ('SCZ-GBU', 'Germán Busch', TRUE),
    ('SCZ-GUA', 'Guarayos', TRUE), ('SCZ-ICH', 'Ichilo', TRUE),
    ('SCZ-JMV', 'José Miguel de Velasco', TRUE), ('SCZ-MMC', 'Manuel María Caballero', TRUE),
    ('SCZ-NCH', 'Ñuflo de Chávez', TRUE), ('SCZ-OSA', 'Obispo Santistevan', TRUE),
    ('SCZ-SAR', 'Sara', TRUE), ('SCZ-VAL', 'Vallegrande', TRUE), ('SCZ-WAR', 'Warnes', TRUE);

ALTER TABLE parcels ADD COLUMN transport_mode TEXT NOT NULL DEFAULT 'terrestre'
    CHECK (transport_mode IN ('terrestre', 'aereo')),
    ADD COLUMN transport_quote JSONB,
    ADD COLUMN cargo_released_at TIMESTAMPTZ;

ALTER TABLE buses ADD COLUMN transport_mode TEXT NOT NULL DEFAULT 'terrestre'
    CHECK (transport_mode IN ('terrestre', 'aereo'));

CREATE TABLE demo_tariffs (
    mode TEXT PRIMARY KEY CHECK (mode IN ('terrestre', 'aereo')),
    operator TEXT NOT NULL,
    base_amount NUMERIC(10,2) NOT NULL CHECK (base_amount >= 0),
    per_kg NUMERIC(10,2) NOT NULL CHECK (per_kg > 0),
    minimum NUMERIC(10,2) NOT NULL CHECK (minimum > 0),
    dimensional_divisor INTEGER CHECK (dimensional_divisor > 0),
    valid_from DATE NOT NULL DEFAULT ((CURRENT_TIMESTAMP AT TIME ZONE 'America/La_Paz')::date),
    valid_until DATE CHECK (valid_until >= valid_from)
);
INSERT INTO demo_tariffs (mode, operator, base_amount, per_kg, minimum, dimensional_divisor) VALUES
    ('terrestre', 'Referencia terrestre', 10, 4, 20, NULL),
    ('aereo', 'Referencia aérea', 25, 10, 45, 6000);
