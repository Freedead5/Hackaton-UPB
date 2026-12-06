ALTER TABLE demo_tariffs ALTER COLUMN valid_from
    SET DEFAULT ((CURRENT_TIMESTAMP AT TIME ZONE 'America/La_Paz')::date);
UPDATE demo_tariffs
SET valid_from = (CURRENT_TIMESTAMP AT TIME ZONE 'America/La_Paz')::date
WHERE valid_from = CURRENT_DATE
  AND valid_from > (CURRENT_TIMESTAMP AT TIME ZONE 'America/La_Paz')::date
  AND valid_until IS NULL
  AND operator IN ('Referencia terrestre', 'Referencia aérea');
