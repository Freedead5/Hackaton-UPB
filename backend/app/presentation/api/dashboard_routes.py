from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request

from app.application.warehouse import OperationError
from app.domain.logistics import BOLIVIA, utcnow
from app.presentation.api.dependencies import operation
from app.security import operator

router = APIRouter(tags=["Tableros"])

COHORT = """
WITH scope AS (
    SELECT p.guide,p.status,p.origin,p.destination,p.registered_at,p.arrived_at,p.received_at,p.available_at,p.picked_up_at,
        p.departure_id,p.pickup_mode,p.slot_code,p.site_code,p.size,COALESCE(m.total-m.paid,0) AS balance,
        d.arrived_at AS bus_arrived_at,b.code AS bus_code
    FROM parcels p LEFT JOIN departures d ON d.id=p.departure_id LEFT JOIN buses b ON b.id=d.bus_id
    LEFT JOIN payments m USING (guide)
    WHERE p.company_id=%(company)s AND p.transport_mode='terrestre'
      AND (%(site)s::text IS NULL OR p.site_code=%(site)s)
      AND (%(origin)s::text IS NULL OR p.origin=%(origin)s)
      AND (%(destination)s::text IS NULL OR p.destination=%(destination)s)
      AND (%(bus)s::text IS NULL OR b.code=%(bus)s)
), activity AS (
    SELECT p.*,e.* FROM scope p CROSS JOIN LATERAL (
        SELECT min(occurred_at) FILTER(WHERE kind IN ('llegada_destinatario','qr_validado')) AS visit_at,
            min(occurred_at) FILTER(WHERE kind='atencion_iniciada') AS attended_at,
            min(occurred_at) FILTER(WHERE kind='ubicacion_localizada') AS found_at,
            min(occurred_at) FILTER(WHERE kind='puerta_abierta') AS opened_at,
            min(occurred_at) FILTER(WHERE kind='visita_sin_retiro') AS failed_at,
            count(*) FILTER(WHERE kind='cita_casillero_vencida' AND occurred_at >= %(start)s AND occurred_at < %(end)s) AS expired,
            count(*) FILTER(WHERE (kind IN ('cita_casillero_vencida','fallo_apertura','puerta_abierta_prolongada',
                    'conteo_ubicacion_discrepante','visita_sin_retiro') OR kind LIKE 'incidencia_%%')
                    AND occurred_at >= %(start)s AND occurred_at < %(end)s) AS incidents
        FROM parcel_events WHERE guide=p.guide
    ) e
), period AS (
    SELECT a.*, p.anchor FROM activity a CROSS JOIN LATERAL (
        SELECT COALESCE(a.picked_up_at,a.visit_at,a.available_at,a.received_at,a.bus_arrived_at,a.registered_at) AS anchor
    ) p WHERE p.anchor >= %(start)s AND p.anchor < %(end)s AND (
        %(shift)s='todos' OR (%(shift)s='manana' AND (p.anchor AT TIME ZONE 'America/La_Paz')::time < '12:00')
                         OR (%(shift)s='tarde' AND (p.anchor AT TIME ZONE 'America/La_Paz')::time >= '12:00'))
)
"""


@router.get("/dashboard")
def dashboard(request: Request, start: date | None = None, end: date | None = None, site: str | None = None,
              origin: str | None = None, destination: str | None = None, bus: str | None = None,
              shift: Literal["todos", "manana", "tarde"] = "todos",
              target_minutes: int = Query(60, ge=1, le=1440), user=Depends(operator)):
    if end is None:
        end = utcnow().astimezone(BOLIVIA).date()
    start = start or end - timedelta(days=29)
    if end < start or (end - start).days > 365:
        raise OperationError("Selecciona un período válido de hasta 366 días.", 422)
    with operation(request) as ops:
        if site and not ops.store.one("SELECT code FROM warehouses WHERE code=%s", (site,)):
            raise OperationError("No tienes acceso a esa sede.", 404)
        params = {"company": user["company_id"], "site": site, "origin": origin, "destination": destination,
                  "bus": bus, "shift": shift, "target": target_minutes,
                  "start": start.isoformat() + "T00:00:00-04:00", "end": (end + timedelta(days=1)).isoformat() + "T00:00:00-04:00"}
        overview = ops.store.one(COHORT + """
            SELECT count(*) AS sample, count(*) FILTER (WHERE status='espera_espacio') AS queue,
                count(*) FILTER (WHERE balance>0 AND status NOT IN ('entregada','cancelada')) AS pending_payments,
                count(*) FILTER (WHERE visit_at IS NOT NULL AND (failed_at IS NOT NULL OR picked_up_at IS NOT NULL)) AS visits_observed,
                count(*) FILTER (WHERE visit_at IS NOT NULL AND picked_up_at>=visit_at AND
                    (failed_at IS NULL OR picked_up_at<failed_at)) AS first_success,
                count(*) FILTER (WHERE bus_arrived_at IS NOT NULL AND (
                    available_at>=bus_arrived_at OR (available_at IS NULL AND status<>'cancelada'
                    AND bus_arrived_at+make_interval(mins=>%(target)s)<=clock_timestamp()))) AS availability_observed,
                count(*) FILTER (WHERE available_at>=bus_arrived_at AND available_at<=bus_arrived_at+make_interval(mins=>%(target)s)) AS availability_on_target,
                count(*) FILTER (WHERE received_at IS NOT NULL AND available_at>=received_at) AS unload_sample,
                avg(EXTRACT(EPOCH FROM available_at-received_at)/60) FILTER (WHERE available_at>=received_at) AS unload_minutes,
                count(*) FILTER (WHERE found_at>=attended_at) AS search_sample,
                avg(EXTRACT(EPOCH FROM found_at-attended_at)/60) FILTER (WHERE found_at>=attended_at) AS search_minutes,
                count(*) FILTER (WHERE picked_up_at>=attended_at) AS cycle_sample,
                avg(EXTRACT(EPOCH FROM picked_up_at-attended_at)/60) FILTER (WHERE picked_up_at>=attended_at) AS cycle_minutes,
                COALESCE(sum(expired),0) AS expired, COALESCE(sum(incidents),0) AS incidents
            FROM period
        """, params)
        timings = ops.store.all(COHORT + """
            , durations AS (
                SELECT pickup_mode,CASE WHEN pickup_mode='autonomo' THEN opened_at ELSE attended_at END AS service_at,
                    visit_at,picked_up_at FROM period WHERE pickup_mode IS NOT NULL AND picked_up_at IS NOT NULL
            ), samples AS (
                SELECT pickup_mode, EXTRACT(EPOCH FROM service_at-visit_at)/60 AS wait,
                    EXTRACT(EPOCH FROM picked_up_at-service_at)/60 AS delivery FROM durations
            ) SELECT pickup_mode, count(*) AS delivered,
                count(*) FILTER(WHERE wait>=0) AS wait_sample,count(*) FILTER(WHERE delivery>=0) AS delivery_sample,
                percentile_cont(0.5) WITHIN GROUP(ORDER BY wait) FILTER(WHERE wait>=0) AS wait_p50,
                percentile_cont(0.9) WITHIN GROUP(ORDER BY wait) FILTER(WHERE wait>=0) AS wait_p90,
                percentile_cont(0.5) WITHIN GROUP(ORDER BY delivery) FILTER(WHERE delivery>=0) AS delivery_p50,
                percentile_cont(0.9) WITHIN GROUP(ORDER BY delivery) FILTER(WHERE delivery>=0) AS delivery_p90,
                avg(delivery) FILTER(WHERE delivery>=0) AS delivery_mean FROM samples GROUP BY pickup_mode
        """, params)
        evidence = ops.store.one(COHORT + """
            SELECT count(*) FILTER (WHERE e.kind='conteo_ubicacion_correcta') AS location_matches,
                count(*) FILTER (WHERE e.kind IN ('conteo_ubicacion_correcta','conteo_ubicacion_discrepante')) AS location_counts,
                count(*) FILTER (WHERE e.kind='cola_espacio') AS no_space_events
            FROM scope p JOIN parcel_events e USING (guide) WHERE e.occurred_at >= %(start)s AND e.occurred_at < %(end)s
                AND (%(shift)s='todos' OR (%(shift)s='manana') = ((e.occurred_at AT TIME ZONE 'America/La_Paz')::time < '12:00'))
        """, params)
        appointments = ops.store.one(COHORT + """
            SELECT count(*) AS sample, count(*) FILTER(WHERE l.status='completed') AS fulfilled,
                count(*) FILTER(WHERE l.status='expired' OR (l.status='scheduled' AND l.expires_at<=clock_timestamp())) AS expired,
                COALESCE(sum(EXTRACT(EPOCH FROM (LEAST(COALESCE(m.released_at,clock_timestamp()),%(end)s::timestamptz)
                    -GREATEST(l.expires_at,%(start)s::timestamptz)))/3600) FILTER (
                        WHERE l.status IN ('expired','returned_to_rack') AND m.stored_at IS NOT NULL
                        AND LEAST(COALESCE(m.released_at,clock_timestamp()),%(end)s::timestamptz)>GREATEST(l.expires_at,%(start)s::timestamptz)),0) AS blocked_hours
            FROM scope p JOIN locker_appointments l USING (guide) LEFT JOIN LATERAL (
                SELECT stored_at,released_at FROM storage_assignments a WHERE a.guide=l.guide AND a.slot_code=l.slot_code
                    AND a.stored_at<=l.expires_at ORDER BY a.id DESC LIMIT 1
            ) m ON true WHERE l.scheduled_at >= %(start)s AND l.scheduled_at < %(end)s
                AND (%(shift)s='todos' OR (%(shift)s='manana') = ((l.scheduled_at AT TIME ZONE 'America/La_Paz')::time < '12:00'))
        """, params)
        hourly = ops.store.all(COHORT + """
            , hours AS (
                SELECT EXTRACT(hour FROM v.instant AT TIME ZONE 'America/La_Paz')::integer AS hour,v.kind,p.departure_id
                FROM activity p CROSS JOIN LATERAL (VALUES (p.bus_arrived_at,'bus'),(p.received_at,'parcel'),
                  (CASE WHEN p.attended_at IS NULL AND p.failed_at IS NULL AND p.picked_up_at IS NULL THEN p.visit_at END,'waiting')) v(instant,kind)
                WHERE v.instant >= %(start)s AND v.instant < %(end)s
            ) SELECT h.hour,count(DISTINCT r.departure_id) FILTER (WHERE r.kind='bus') AS buses,
                count(*) FILTER(WHERE r.kind='parcel') AS parcels,count(*) FILTER(WHERE r.kind='waiting') AS waiting
            FROM generate_series(0,23) h(hour) LEFT JOIN hours r USING (hour)
            WHERE %(shift)s='todos' OR (%(shift)s='manana')=(h.hour<12) GROUP BY h.hour ORDER BY h.hour
        """, params)
        shipments = ops.store.all(COHORT + """
            SELECT guide,status,origin,destination,site_code,bus_code,slot_code,balance,anchor
            FROM period ORDER BY anchor DESC,guide LIMIT 50
        """, params)
        stock = {}
        sizes = ("pequeno", "mediano", "grande")
        for size in sizes:
            stock[size] = {"available": 0, "total": 0, "occupied": 0, "pending_release": 0}
        rejections = ops.store.all(COHORT + """
            SELECT p.size,count(*) AS attempts FROM scope p JOIN parcel_events e USING (guide)
            WHERE e.kind='cola_espacio' AND e.occurred_at >= %(start)s AND e.occurred_at < %(end)s
               AND (%(shift)s='todos' OR (%(shift)s='manana') = ((e.occurred_at AT TIME ZONE 'America/La_Paz')::time < '12:00'))
            GROUP BY p.size
        """, params)
        site_codes = [site] if site else [row["code"] for row in ops.store.all("SELECT code FROM warehouses WHERE active")]
        inventory = [position for code in site_codes for position in ops.store.positions(site_code=code)]
        for position in inventory:
            size = position["size"]
            if position["kind"] != "casillero" or size not in stock or position["state"] == "inhabilitada":
                continue
            counts = stock[size]
            counts["total"] += 1
            counts["available"] += position["state"] == "disponible"
            counts["occupied"] += position["state"] in {"ocupada", "reservada", "pendiente_liberacion"}
            counts["pending_release"] += position["state"] == "pendiente_liberacion"
        result = {"company": user["company_id"], "start": start, "end": end, "site": site, "target_minutes": target_minutes,
                  "overview": overview, "timings": timings, "stock": stock, "hourly": hourly, "shipments": shipments}
        if user["role"] == "admin":
            result.update(evidence=evidence, appointments=appointments, rejections=rejections)
        return result
