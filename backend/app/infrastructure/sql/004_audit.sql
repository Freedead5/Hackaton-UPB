CREATE FUNCTION prevent_event_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'La bitácora de movimientos solo admite nuevos eventos' USING ERRCODE = '23000';
END;
$$;
CREATE TRIGGER parcel_events_append_only
BEFORE UPDATE OR DELETE ON parcel_events
FOR EACH ROW EXECUTE FUNCTION prevent_event_mutation();
