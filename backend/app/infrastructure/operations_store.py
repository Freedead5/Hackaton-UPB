from psycopg import sql

PARCEL = """
SELECT p.*, w.pickup_window_hours, cc.name AS carrier_name,
    COALESCE(ca.locker_eligible AND ca.active,false) AS corporate_account_eligible,
    COALESCE(ca.active,false) AS corporate_account_active,
    m.mode, COALESCE(m.total,0) AS total, COALESCE(m.paid,0) AS paid,
    COALESCE(m.total-m.paid,0) AS balance,
    CASE WHEN m.cancelled THEN 'anulado' WHEN m.paid=m.total THEN 'pagado'
         WHEN m.paid>0 THEN 'pagado_parcialmente' ELSE 'pendiente' END AS payment_status,
    snd.full_name AS sender_name, rcp.full_name AS recipient_name, s.kind AS slot_kind,
    b.code AS bus_code, b.plate, d.scheduled_at
FROM parcels p LEFT JOIN payments m USING (guide)
LEFT JOIN people snd ON snd.id=p.sender_id LEFT JOIN people rcp ON rcp.id=p.recipient_id
LEFT JOIN slots s ON s.code=p.slot_code
LEFT JOIN departures d ON d.id=p.departure_id LEFT JOIN buses b ON b.id=d.bus_id
LEFT JOIN warehouses w ON w.code=p.site_code
LEFT JOIN companies cc ON cc.id=p.carrier_company_id
LEFT JOIN corporate_accounts ca ON ca.company_id=p.company_id AND ca.code=p.corporate_account_code
"""

TRIP = """
SELECT d.*, b.transport_mode, b.code AS bus_code, b.plate, b.enabled, b.max_weight_kg, b.max_volume_cm3,
    b.website_url AS operator_website_url, b.capacity_confirmed, b.plate_confirmed,
    c.name AS carrier_name,c.logo_path AS carrier_logo_path,
    (d.source_kind NOT IN ('demo','registered') AND (d.source_updated_at IS NULL OR
        d.source_updated_at < clock_timestamp()-interval '24 hours')) AS source_stale,
    load.parcel_count, load.weight_used, load.volume_used, d.parcel_limit-load.parcel_count AS spaces
FROM departures d JOIN buses b ON b.id=d.bus_id
JOIN companies c ON c.id=d.company_id
CROSS JOIN LATERAL (
    SELECT * FROM smartlocker_trip_load(d.id)
) load
"""

POSITION = """
SELECT s.*, w.city, p.guide, p.available_at, p.stored_at, p.status AS parcel_status, m.mode,
    CASE WHEN NOT s.enabled THEN 'inhabilitada'
         WHEN p.guide IS NULL AND NOT smartlocker_slot_free(s.code) THEN 'ocupada'
         WHEN p.guide IS NULL THEN 'disponible'
         WHEN p.status='pendiente_deposito' THEN 'reservada'
         WHEN la.status='expired' OR (la.status='scheduled' AND la.expires_at<=clock_timestamp())
             THEN 'pendiente_liberacion'
         ELSE 'ocupada' END AS state
FROM slots s JOIN warehouses w ON w.code=s.warehouse_code
LEFT JOIN parcels p ON p.slot_code=s.code AND p.status NOT IN ('entregada','cancelada')
LEFT JOIN payments m ON m.guide=p.guide
LEFT JOIN locker_appointments la ON la.guide=p.guide AND la.slot_code=s.code
"""

ACTIVE_RACK_VISITS = """
FROM pickup_visits v JOIN parcels p USING (guide)
JOIN slots s ON p.slot_code=s.code
WHERE p.status='disponible' AND s.kind='rack'
  AND p.site_code=NULLIF(current_setting('smartlocker.site_code',true),'')
"""


class OperationsStore:
    def __init__(self, connection):
        self.connection = connection

    def one(self, statement, params=()):
        return self.connection.execute(statement, params).fetchone()

    def all(self, statement, params=()):
        return self.connection.execute(statement, params).fetchall()

    def run(self, statement, params=()):
        self.connection.execute(statement, params)

    def tenant(self):
        return self.one("""
            SELECT COALESCE(NULLIF(current_setting('smartlocker.company_id', true),''),'trans-copacabana')
                AS company_id,
                COALESCE(NULLIF(current_setting('smartlocker.site_code', true),''),'BIMODAL')
                AS site_code
        """)

    def insert(self, table, values, key="id"):
        statement = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING {}").format(
            sql.Identifier(table), sql.SQL(",").join(map(sql.Identifier, values)),
            sql.SQL(",").join(sql.Placeholder() * len(values)), sql.Identifier(key),
        )
        return self.one(statement, tuple(values.values()))[key]

    def update(self, table, key, identity, values):
        if not values:
            return
        assignments = sql.SQL(",").join(
            sql.SQL("{}=%s").format(sql.Identifier(field)) for field in values
        )
        statement = sql.SQL("UPDATE {} SET {} WHERE {}=%s").format(
            sql.Identifier(table), assignments, sql.Identifier(key),
        )
        self.run(statement, (*values.values(), identity))

    def person(self, person_id):
        return self.one("SELECT * FROM people WHERE id=%s", (person_id,))

    def save_person(self, data):
        return self.one("""
            INSERT INTO people (full_name,identity_number,complement,phone,email,company_id)
            VALUES (%(full_name)s,%(identity_number)s,%(complement)s,%(phone)s,%(email)s,
                COALESCE(NULLIF(current_setting('smartlocker.company_id', true),''),'trans-copacabana'))
            ON CONFLICT (company_id,identity_number,complement) DO UPDATE SET
                full_name=excluded.full_name,phone=excluded.phone,email=COALESCE(excluded.email,people.email)
            RETURNING id
        """, data)["id"]

    def guide_number(self, destination, local_day):
        prefix = f"^{destination}-{local_day:%y%m%d}-[0-9]{{4}}$"
        return self.one("""
            INSERT INTO guide_counters
            SELECT %s,%s,1+COALESCE(MAX(right(guide,4)::int),0) FROM parcels WHERE guide ~ %s
            ON CONFLICT (destination,local_date) DO UPDATE SET
                last_number=GREATEST(guide_counters.last_number+1,excluded.last_number)
            RETURNING last_number
        """, (destination, local_day, prefix))["last_number"]

    def destinations(self):
        return self.all("SELECT * FROM destinations ORDER BY name")

    def parcel(self, key):
        if isinstance(key, int):
            return self.one(PARCEL + " WHERE p.id=%s", (key,))
        return self.one(PARCEL + """
            WHERE p.guide=%s OR
              (p.carrier_reference=%s AND p.company_id=smartlocker_company_id())
            ORDER BY CASE WHEN p.guide=%s THEN 0 ELSE 1 END LIMIT 1
        """, (key, key, key))

    def parcels(self, query="", status=None, limit=100, offset=0, stage=None):
        pattern = "%" + query + "%"
        return self.all(PARCEL + """
            WHERE (%s::text IS NULL OR p.status=%s)
            AND (p.guide ILIKE %s OR COALESCE(p.carrier_reference,'') ILIKE %s
                 OR COALESCE(rcp.full_name,'') ILIKE %s OR COALESCE(snd.full_name,'') ILIKE %s)
            AND CASE %s::text
                WHEN 'transport' THEN p.status IN ('pendiente_transporte','asignada_bus','en_carga','en_transito')
                WHEN 'reception' THEN p.status IN ('pendiente_transporte','asignada_bus','en_carga','en_transito',
                    'recibida_destino','revision','espera_espacio','pendiente_deposito')
                WHEN 'warehouse' THEN p.status IN ('espera_espacio','pendiente_deposito','disponible','retiro_en_proceso')
                WHEN 'pickup' THEN p.status IN ('disponible','retiro_en_proceso','entregada')
                ELSE TRUE END
            ORDER BY p.registered_at DESC, p.id DESC LIMIT %s OFFSET %s
        """, (status, status, pattern, pattern, pattern, pattern, stage, limit, offset))

    def pickup_visit(self, guide):
        return self.one("SELECT * FROM pickup_visits WHERE guide=%s", (guide,))

    def pickup_visits(self):
        return self.all("""
            SELECT v.*,p.slot_code,
                EXISTS (SELECT 1 FROM parcel_events e WHERE e.guide=v.guide AND e.kind='ubicacion_localizada') AS located
        """ + ACTIVE_RACK_VISITS + """
            ORDER BY CASE WHEN v.arrived_at IS NOT NULL AND v.acknowledged_at IS NULL THEN 0
                          WHEN v.arrived_at IS NOT NULL THEN 1 ELSE 2 END,
                COALESCE(v.arrived_at,v.scheduled_at),v.id
        """)

    def inbox_counts(self):
        alerts = self.one("""
            SELECT count(*) AS total FROM alerts a WHERE a.resolved_at IS NULL
            AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.alert_id=a.id AND n.sent_at IS NOT NULL)
        """)["total"]
        arrivals = self.one("SELECT count(*) AS total " + ACTIVE_RACK_VISITS
                           + " AND v.arrived_at IS NOT NULL AND v.acknowledged_at IS NULL")["total"]
        return {"alerts": alerts, "arrivals": arrivals}

    def trip(self, key):
        return self.one(TRIP + " WHERE d.id=%s", (key,))

    def trips(self, origin=None, destination=None, status=None, limit=100, offset=0,
              company_id=None, transport_mode=None, available_after=None, available_only=False, has_capacity=False):
        return self.all(TRIP + """
            WHERE (%s::text IS NULL OR d.origin=%s) AND (%s::text IS NULL OR d.destination=%s)
            AND (%s::text IS NULL OR d.status=%s)
            AND (%s::text IS NULL OR d.company_id=%s)
            AND (%s::text IS NULL OR b.transport_mode=%s)
            AND (%s::timestamptz IS NULL OR d.scheduled_at >= %s)
            AND (NOT %s OR (
                b.enabled AND b.capacity_confirmed AND d.status IN ('programada','en_carga')
                AND d.source_kind IN ('demo','registered','operator_import','official_api')
                AND (d.source_kind IN ('demo','registered') OR d.source_updated_at >= clock_timestamp()-interval '24 hours')
            ))
            AND (NOT %s OR (load.parcel_count<d.parcel_limit AND load.weight_used<b.max_weight_kg
                AND load.volume_used<b.max_volume_cm3))
            ORDER BY d.scheduled_at,d.id LIMIT %s OFFSET %s
        """, (origin, origin, destination, destination, status, status,
              company_id, company_id, transport_mode, transport_mode,
              available_after, available_after, available_only, has_capacity, limit, offset))

    def trip_parcels(self, key):
        return self.all(PARCEL + " WHERE p.departure_id=%s ORDER BY p.guide", (key,))

    def positions(self, code=None, site_code=None):
        site_code = site_code or self.tenant()["site_code"]
        return self.all(POSITION + """
            WHERE (%s::text IS NULL OR s.code=%s) AND s.warehouse_code=%s ORDER BY s.code
        """, (code, code, site_code))

    def layout(self, site_code=None):
        site_code = site_code or self.tenant()["site_code"]
        racks = self.all("SELECT * FROM racks WHERE warehouse_code=%s ORDER BY code", (site_code,))
        positions = self.positions(site_code=site_code)
        for rack in racks:
            rack["positions"] = [p for p in positions if p["rack_code"] == rack["code"]]
        return {"racks": racks, "lockers": [p for p in positions if p["kind"] == "casillero"]}

    def queue(self):
        return self.all(PARCEL + """
            WHERE p.status='espera_espacio'
              AND p.site_code=NULLIF(current_setting('smartlocker.site_code',true),'')
            ORDER BY p.received_at,p.id
        """)

    def history(self, guide):
        return self.all("""
            SELECT e.*, o.name AS operator FROM parcel_events e
            LEFT JOIN operators o ON o.id=e.operator_id WHERE guide=%s ORDER BY e.id
        """, (guide,))

    def event(self, guide, kind, actor=None, before=None, after=None, old_slot=None, slot=None, notes=None,
              actor_kind="operador"):
        self.insert("parcel_events", {
            "guide": guide, "kind": kind, "operator_id": actor, "previous_state": before,
            "next_state": after, "previous_slot": old_slot, "slot_code": slot, "notes": notes,
            "actor_kind": actor_kind,
        })

    def alert_list(self, pending=False, limit=100, offset=0):
        return self.all("""
            SELECT a.*, p.slot_code,p.status,p.available_at,pc.full_name AS recipient,
                CASE WHEN pc.phone IS NOT NULL THEN '…'||right(pc.phone,4) END AS phone,
                m.mode,m.total,n.sent_at AS last_notification,
                EXTRACT(EPOCH FROM (clock_timestamp()-p.available_at))/3600 AS age_hours
            FROM alerts a JOIN parcels p USING (guide)
            LEFT JOIN people pc ON pc.id=p.recipient_id LEFT JOIN payments m USING (guide)
            LEFT JOIN LATERAL (
                SELECT max(sent_at) AS sent_at FROM notifications WHERE alert_id=a.id
            ) n ON true WHERE (NOT %s OR (a.resolved_at IS NULL AND n.sent_at IS NULL))
            ORDER BY a.resolved_at NULLS FIRST, a.created_at DESC LIMIT %s OFFSET %s
        """, (pending, limit, offset))

    def check_alerts(self):
        return self.all("""
            INSERT INTO alerts (guide,kind)
            SELECT guide,'retiro_72h' FROM parcels
            WHERE status='disponible' AND available_at < clock_timestamp()-interval '72 hours'
            ON CONFLICT (guide,kind) DO NOTHING RETURNING id,guide
        """)

    def open_alert(self, guide, kind):
        self.run("""INSERT INTO alerts (guide,kind) VALUES (%s,%s)
            ON CONFLICT (guide,kind) DO UPDATE SET resolved_at=NULL,created_at=clock_timestamp()
            WHERE alerts.resolved_at IS NOT NULL""", (guide, kind))

    def notification(self, guide, kind, channel, recipient, message, alert_id):
        return self.one("""
            INSERT INTO notifications (guide,kind,channel,recipient_id,message,alert_id)
            VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (guide,channel,kind) DO UPDATE SET guide=excluded.guide RETURNING *
        """, (guide, kind, channel, recipient, message, alert_id))

    def metrics(self):
        clean = "WHERE p.status NOT IN ('cancelada','entregada')"
        flow = self.one("""
            SELECT count(*) FILTER (WHERE (registered_at AT TIME ZONE 'America/La_Paz')::date =
                (clock_timestamp() AT TIME ZONE 'America/La_Paz')::date) AS registered_today,
                count(*) FILTER (WHERE (received_at AT TIME ZONE 'America/La_Paz')::date =
                (clock_timestamp() AT TIME ZONE 'America/La_Paz')::date AND arrived_at IS NOT NULL) AS received_today,
                count(*) FILTER (WHERE (picked_up_at AT TIME ZONE 'America/La_Paz')::date =
                (clock_timestamp() AT TIME ZONE 'America/La_Paz')::date) AS picked_up_today,
                count(*) FILTER (WHERE status IN ('pendiente_transporte','espera_espacio')) AS pending,
                count(*) FILTER (WHERE status='en_transito') AS in_transit,
                avg(EXTRACT(EPOCH FROM (picked_up_at-available_at))/60) AS mean_storage_minutes,
                avg(EXTRACT(EPOCH FROM (available_at-arrived_at))/60) AS mean_arrival_to_available_minutes,
                avg(EXTRACT(EPOCH FROM (picked_up_at-visit.service_started))/60) AS mean_pickup_minutes,
                avg(EXTRACT(EPOCH FROM (visit.located-visit.service_started))/60) AS mean_search_minutes,
                avg(EXTRACT(EPOCH FROM (visit.service_started-visit.arrived))/60) AS mean_wait_minutes,
                count(*) FILTER (WHERE status='disponible' AND available_at <
                    clock_timestamp()-interval '72 hours') AS overdue,
                count(*) FILTER (WHERE pickup_mode='autonomo') AS autonomous,
                count(*) FILTER (WHERE pickup_mode='asistido') AS assisted
            FROM parcels p LEFT JOIN LATERAL (
                SELECT min(occurred_at) FILTER (WHERE kind='llegada_destinatario') AS arrived,
                    min(occurred_at) FILTER (WHERE kind IN ('apertura','atencion_iniciada')) AS service_started,
                    min(occurred_at) FILTER (WHERE kind='ubicacion_localizada') AS located
                FROM parcel_events WHERE guide=p.guide
            ) visit ON true
        """)
        flow["movements"] = self.one("SELECT count(*) AS count FROM parcel_events WHERE kind='reubicacion'")["count"]
        assignments = self.one("""
            SELECT count(*) FILTER (WHERE kind='bus_automatico') AS automatic,
                   count(*) FILTER (WHERE kind IN ('bus_automatico','bus_manual')) AS assigned
            FROM parcel_events
        """)
        pickup_total = flow["autonomous"] + flow["assisted"]
        flow["autonomous_rate"] = flow["autonomous"] / pickup_total if pickup_total else None
        flow["assisted_rate"] = flow["assisted"] / pickup_total if pickup_total else None
        flow["auto_bus_rate"] = assignments["automatic"] / assignments["assigned"] if assignments["assigned"] else None
        flow["occupied_volume_ratio"] = self.one("""
            SELECT SUM(p.volume_cm3)/NULLIF(SUM(s.width*s.height*s.depth),0) AS ratio
            FROM parcels p JOIN slots s ON s.code=p.slot_code
        """ + clean + " AND p.status<>'pendiente_deposito'")["ratio"]
        flow["by_transport_mode"] = self.all("""
            SELECT transport_mode, count(*) AS shipments,
                count(*) FILTER (WHERE pickup_mode='autonomo') AS autonomous,
                count(*) FILTER (WHERE pickup_mode='asistido') AS assisted,
                avg(EXTRACT(EPOCH FROM (cargo_released_at-arrived_at))/60) AS mean_release_minutes,
                avg(EXTRACT(EPOCH FROM (available_at-arrived_at))/60) AS mean_arrival_to_available_minutes
            FROM parcels
            WHERE status <> 'cancelada'
            GROUP BY transport_mode
            ORDER BY transport_mode
        """)
        return flow
