import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.domain.logistics import utcnow
from app.infrastructure.operations_store import OperationsStore
from app.main import create_app

BOLIVIA = ZoneInfo("America/La_Paz")


def next_business_time(hour=10):
    now = utcnow()
    local_today = now.astimezone(BOLIVIA).date()
    for offset in range(1, 8):
        day = local_today + timedelta(days=offset)
        if day.weekday() < 6:
            candidate = datetime.combine(day, time(hour), tzinfo=BOLIVIA)
            if candidate > now:
                return candidate
    raise AssertionError("No se encontró un horario laboral futuro.")


@pytest.fixture(scope="module")
def system():
    url = os.getenv("SMARTLOCKER_TEST_DATABASE_URL") or os.getenv("SMARTLOCKER_DATABASE_URL")
    if not url:
        pytest.skip("Configura SMARTLOCKER_TEST_DATABASE_URL o backend/.env para las pruebas PostgreSQL.")
    schema_name = "test_" + uuid4().hex
    schema = sql.Identifier(schema_name)
    with psycopg.connect(url, autocommit=True, connect_timeout=4) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            app = create_app(make_conninfo(url, options="-c search_path=" + schema_name), demo_inventory="empty")
            with TestClient(app) as client:
                token = client.post("/api/v1/auth/login", json={
                    "username":"demo", "password":os.getenv("SMARTLOCKER_DEMO_PASSWORD","SmartLockerDemo!"),
                }).json()["access_token"]
                yield client, {"Authorization": "Bearer " + token}, app.state.database
        finally:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


def call(system, method, route, body=None, status=200, public=False):
    client, headers, _ = system
    response = client.request(method, "/api/v1" + route, json=body, headers={} if public else headers)
    assert response.status_code == status, (route, response.status_code, response.text[:500])
    if response.headers["content-type"].startswith("application/json"):
        return response.json()
    return response.content


def call_as(system, headers, method, route, body=None, status=200):
    client = system[0]
    response = client.request(method, "/api/v1" + route, json=body, headers=headers)
    assert response.status_code == status, (route, response.status_code, response.text[:500])
    return response.json() if response.headers["content-type"].startswith("application/json") else response.content


def login(system, username, password=None):
    response = system[0].post("/api/v1/auth/login", json={
        "username": username,
        "password": password or os.getenv("SMARTLOCKER_DEMO_PASSWORD", "SmartLockerDemo!"),
    })
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def new_trip(system, capacity=40):
    departure = utcnow() + timedelta(hours=3)
    with system[2].session(write=True) as repo:
        store = OperationsStore(repo.connection)
        bus = store.one("SELECT id FROM buses WHERE code='055'")["id"]
        return store.insert("departures", {
            "bus_id":bus, "origin":"LPZ", "destination":"SCZ", "scheduled_at":departure,
            "estimated_arrival_at":departure+timedelta(hours=9), "parcel_limit":capacity,
            "source_kind":"demo", "source_updated_at":utcnow(),
        })


def payload(departure_id, **changes):
    tag = uuid4().hex[:10].upper()
    return {
        "origin": "LPZ", "destination": "SCZ", "width_cm": 30, "height_cm": 22, "depth_cm": 18,
        "weight_kg": 2.4, "pieces": 1, "description": "Material ficticio", "mode": "prepago",
        "amount": "45.00", "confirm_payment": True, "authorized": True,
        "departure_id": departure_id,
        "sender": {"full_name":"Remitente ficticio","identity_number":"S-"+tag,"phone":"00000000"},
        "recipient": {"full_name":"Destinatario ficticio","identity_number":"R-"+tag,"phone":"00000000"},
        **changes,
    }


def arrive(system, trip):
    call(system, "POST", f"/departures/{trip}/depart")
    call(system, "POST", f"/departures/{trip}/arrive")


def receive(system, guide):
    assert call(system, "POST", "/reception/scan", {"value":"SMARTLOCKER:GUIA:"+guide})["guide"] == guide
    assert call(system, "POST", "/reception/verify", {"guide":guide})["status"] == "recibida_destino"
    return call(system, "POST", "/reception/reserve", {"guide":guide})


def deposit(system, guide):
    return call(system, "POST", "/reception/confirm-storage", {"guide":guide,"present":True,"closed":True})


def test_layout_and_permissions(system):
    layout = call(system, "GET", "/warehouse/layout")
    assert len(layout["racks"]) == 4 and len(layout["lockers"]) == 24
    assert {
        size: sum(slot["size"] == size for slot in layout["lockers"])
        for size in ("pequeno", "mediano", "grande")
    } == {"pequeno": 12, "mediano": 8, "grande": 4}
    expected_specs = {
        "pequeno": ((50, 20, 60, 10), (48, 18, 58)),
        "mediano": ((50, 40, 60, 15), (48, 38, 58)),
        "grande": ((50, 60, 60, 25), (48, 58, 58)),
    }
    for size, (interior, opening) in expected_specs.items():
        slot = next(item for item in layout["lockers"] if item["size"] == size)
        assert (slot["width"], slot["height"], slot["depth"], slot["weight"]) == interior
        assert (slot["opening_width"], slot["opening_height"], slot["opening_depth"]) == opening
    for rack in layout["racks"]:
        assert [sum(slot["level"] == level for slot in rack["positions"]) for level in (3,2,1)] == [6,4,2]
    assert call(system,"GET","/warehouse/summary")["total"] == 72
    call(system, "GET", "/warehouse/layout", status=401, public=True)
    c = system[0]
    token = c.post("/api/v1/auth/login", json={"username":"envios",
        "password":os.getenv("SMARTLOCKER_DEMO_PASSWORD","SmartLockerDemo!")}).json()["access_token"]
    assert c.post("/api/v1/alerts/check", headers={"Authorization":"Bearer "+token}).status_code == 403
    assert {item["id"] for item in call(system, "GET", "/transport-operators?mode=terrestre")} == {
        "trans-copacabana", "el-dorado",
    }
    assert call(system, "GET", "/transport-operators?mode=aereo") == []
    departures = call(system, "GET", "/departures?mode=terrestre&carrier_company_id=el-dorado")
    assert departures
    assert all(
        datetime.fromisoformat(item["scheduled_at"]) >= utcnow() + timedelta(hours=2)
        for item in departures
    )
    site = next(item for item in call(system, "GET", "/sites") if item["code"] == "BIMODAL")
    assert site["label"].startswith("Bodega N. 19")
    assert (site["opening_time"], site["closing_time"]) == ("07:00:00", "20:00:00")
    assert (site["sunday_opening_time"], site["sunday_closing_time"]) == ("07:00:00", "16:00:00")
    contract = next(item for item in call(system, "GET", "/commercial/contracts")
                    if item["site_code"] == "BIMODAL")
    assert (float(contract["monthly_fee"]), float(contract["setup_fee"]),
            contract["contracted_capacity"]) == (850.0, 28500.0, 24)


def test_guide_counter_and_concurrent_capacity(system):
    with system[2].session(write=True) as repo:
        store = OperationsStore(repo.connection)
        assert store.guide_number("SCZ", date(2031,1,1)) == 1
        assert store.guide_number("SCZ", date(2031,1,1)) == 2
        assert store.guide_number("LPZ", date(2031,1,1)) == 1
        assert store.guide_number("SCZ", date(2031,1,2)) == 1
    trip = new_trip(system, capacity=1)
    client, headers, _ = system
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: client.post("/api/v1/shipments", json=payload(trip), headers=headers), range(4)))
    assert sorted(result.status_code for result in results) == [201,409,409,409]
    trip = new_trip(system)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: call(system, "POST", "/shipments", payload(trip), 201), range(4)))
    assert len({result["guide"] for result in results}) == 4


def test_customer_lookup_disambiguates_shared_carrier_reference(system):
    trans_trip = new_trip(system)
    el_dorado_departure = call(
        system, "GET", "/departures?mode=terrestre&carrier_company_id=el-dorado",
    )[0]
    reference = "REF-COMPARTIDA-DEMO"
    call(system, "POST", "/shipments", payload(
        trans_trip, carrier_company_id="trans-copacabana", carrier_reference=reference,
    ), 201)
    call(system, "POST", "/shipments", payload(
        el_dorado_departure["id"], carrier_company_id="el-dorado", carrier_reference=reference,
    ), 201)
    matches = call(
        system, "GET", "/customer/shipments?guide=" + reference, public=True,
    )["results"]
    assert len(matches) == 2
    assert {item["carrier_company_id"] for item in matches} == {"trans-copacabana", "el-dorado"}
    assert all(item["company_id"] == "trans-copacabana" for item in matches)


def test_locker_flow_identification_expiry_single_use_and_audit(system):
    trip = new_trip(system)
    shipment = call(system,"POST","/shipments",payload(trip),201)
    guide = shipment["guide"]
    assert shipment["status"] == "asignada_bus"
    assert call(system,"GET",f"/shipments/{shipment['id']}/qr").startswith(b"\x89PNG")
    tracking = call(system,"GET",f"/tracking/{guide}", public=True)
    assert "recipient_name" not in tracking and "slot_code" not in tracking
    call(system,"POST","/reception/verify",{"guide":guide},409)
    arrive(system, trip)
    reserved = receive(system, guide)
    assert reserved["slot_kind"] == "casillero"
    assert call(system,"GET",f"/warehouse/positions/{reserved['slot_code']}")["position"]["state"] == "reservada"
    assert not any(row["kind"] == "disponible" for row in call(system,"GET",f"/notifications/history?guide={guide}"))
    first = deposit(system, guide)["credential"]
    assert first["image"].startswith("data:image/png;base64,")
    with system[2].session(write=True) as repo:
        repo.connection.execute("UPDATE qr_tokens SET expires_at=clock_timestamp()-interval '1 second' WHERE guide=%s", (guide,))
    call(system,"POST","/pickup/validate-qr",{"token":first["token"]},403,True)
    assert call(system, "GET", "/commercial/summary")["expired_reservations"] == 1
    call(system,"POST","/pickup/validate-qr",{"token":"SMARTLOCKER:GUIA:"+guide},403,True)
    token = call(system,"POST","/pickup/issue-qr",{"guide":guide})["credential"]["token"]
    assert call(system,"POST","/pickup/validate-qr",{"token":token},public=True)["slot_code"] == reserved["slot_code"]
    call(system,"POST","/pickup/confirm",{"token":token,"removed":True,"closed":True},409,True)
    assert call(system,"POST","/pickup/authorize-opening",{"token":token},public=True)["opened"]
    assert call(system,"GET",f"/lockers/{reserved['slot_code']}")["door_open"]
    call(system,"POST","/pickup/confirm",{"token":token,"removed":True,"closed":False},409,True)
    assert call(system,"POST","/pickup/confirm",{"token":token,"removed":True,"closed":True},public=True)["status"] == "entregada"
    call(system,"POST","/pickup/validate-qr",{"token":token},403,True)
    with system[2].session() as repo:
        assert repo.connection.execute(
            "SELECT count(*) AS count FROM pickup_completions WHERE guide=%s", (guide,)
        ).fetchone()["count"] == 1
        assert repo.connection.execute(
            "SELECT status FROM capacity_requests WHERE guide=%s ORDER BY id DESC LIMIT 1", (guide,)
        ).fetchone()["status"] == "retirada"
    assert call(system,"GET",f"/warehouse/positions/{reserved['slot_code']}")["position"]["state"] == "disponible"
    history = call(system,"GET",f"/shipments/{shipment['id']}/history")
    assert {"guia_generada","reserva","apertura","cierre","retiro_confirmado"}.issubset({row["kind"] for row in history})


def test_customer_guide_lookup_is_read_only_without_private_code(system):
    trip = new_trip(system)
    shipment = call(system, "POST", "/shipments", payload(trip), 201)
    arrive(system, trip)
    reserved = receive(system, shipment["guide"])
    deposited = deposit(system, shipment["guide"])
    assert reserved["slot_kind"] == "casillero" and deposited["credential"]

    with system[2].session() as repo:
        before = repo.connection.execute(
            "SELECT count(*) AS total FROM parcel_events WHERE guide=%s", (shipment["guide"],)
        ).fetchone()["total"]
        active_tokens = repo.connection.execute("""
            SELECT count(*) AS total FROM qr_tokens
            WHERE guide=%s AND used_at IS NULL AND revoked_at IS NULL
        """, (shipment["guide"],)).fetchone()["total"]
    lookup = call(
        system, "GET", "/customer/shipments?guide=" + shipment["guide"], public=True,
    )["results"]
    assert len(lookup) == 1
    result = lookup[0]
    assert result["company_name"] == "Trans Copacabana S.A."
    assert result["status"] == "disponible" and result["appointment_status"] == "scheduled"
    assert "slot_code" not in result and "recipient_name" not in result and "credential" not in result
    with system[2].session() as repo:
        after = repo.connection.execute(
            "SELECT count(*) AS total FROM parcel_events WHERE guide=%s", (shipment["guide"],)
        ).fetchone()["total"]
        tokens_after = repo.connection.execute("""
            SELECT count(*) AS total FROM qr_tokens
            WHERE guide=%s AND used_at IS NULL AND revoked_at IS NULL
        """, (shipment["guide"],)).fetchone()["total"]
    assert after == before and tokens_after == active_tokens == 1


def test_expiry_worker_revokes_credential_but_does_not_fake_physical_return(system):
    from app.application.storage import Storage

    trip = new_trip(system)
    shipment = call(system, "POST", "/shipments", payload(trip), 201)
    arrive(system, trip)
    reserved = receive(system, shipment["guide"])
    deposit(system, shipment["guide"])
    expired_at = utcnow() - timedelta(days=1)
    scheduled_at = expired_at - timedelta(hours=24)
    with system[2].session(write=True) as repo:
        repo.connection.execute("UPDATE parcels SET locker_pickup_at=%s WHERE guide=%s",
                                (scheduled_at, shipment["guide"]))
        repo.connection.execute("""
            UPDATE locker_appointments SET scheduled_at=%s,expires_at=%s WHERE guide=%s
        """, (scheduled_at, expired_at, shipment["guide"]))
        repo.connection.execute("UPDATE qr_tokens SET expires_at=%s WHERE guide=%s",
                                (expired_at, shipment["guide"]))
        assert Storage(OperationsStore(repo.connection)).expire_locker_reservations() == 1
        appointment = repo.connection.execute(
            "SELECT status FROM locker_appointments WHERE guide=%s", (shipment["guide"],)
        ).fetchone()["status"]
        revoked = repo.connection.execute(
            "SELECT revoked_at FROM qr_tokens WHERE guide=%s", (shipment["guide"],)
        ).fetchone()["revoked_at"]
        parcel = repo.connection.execute(
            "SELECT status,slot_code FROM parcels WHERE guide=%s", (shipment["guide"],)
        ).fetchone()
    assert appointment == "expired" and revoked is not None
    assert parcel["status"] == "disponible" and parcel["slot_code"] == reserved["slot_code"]


def test_payment_identity_and_fifo_on_release(system):
    trip = new_trip(system)
    values = {"width_cm":90,"height_cm":35,"depth_cm":51,"weight_kg":30,
              "mode":"por_pagar","confirm_payment":False}
    first, second = (payload(trip, **values), payload(trip, **values))
    parent = call(system,"POST","/shipments",first,201)
    waiting = call(system,"POST","/shipments",second,201)
    assert parent["service_type"] == waiting["service_type"] == "carga"
    arrive(system, trip)
    with system[2].session(write=True) as repo:
        repo.connection.execute("UPDATE slots SET enabled=(code='R1-N1-A') WHERE kind='rack' AND level=1")
    try:
        cargo_position = receive(system,parent["guide"])
        assert cargo_position["slot_code"] == "R1-N1-A" and cargo_position["slot_kind"] == "rack"
        assert receive(system,waiting["guide"])["status"] == "espera_espacio"
        assert deposit(system,parent["guide"])["credential"] is None
        identity = {"guide":parent["guide"],"identity_number":first["recipient"]["identity_number"],"confirmed":True}
        call(system,"POST","/pickup/assisted",identity | {"identity_number":"INCORRECTA"},403)
        call(system,"POST","/pickup/assisted",identity,409)
        key = str(uuid4())
        payment = {"guide":parent["guide"],"amount":"20.00","method":"efectivo","request_id":key}
        assert float(call(system,"POST","/pickup/register-payment",payment)["balance"]) == 25
        assert float(call(system,"POST","/pickup/register-payment",payment)["balance"]) == 25
        call(system,"POST","/pickup/register-payment",payment | {"amount":"25.00","request_id":str(uuid4())})
        result = call(system,"POST","/pickup/assisted",identity)
        assert result["shipment"]["status"] == "entregada"
        assert result["queue_reserved"] == [{"guide":waiting["guide"],"slot_code":"R1-N1-A"}]
    finally:
        with system[2].session(write=True) as repo:
            repo.connection.execute("UPDATE slots SET enabled=true WHERE kind='rack' AND level=1")


def test_double_reservation_is_impossible(system):
    trip = new_trip(system)
    first, second = [call(system,"POST","/shipments",payload(trip, authorized=False),201) for _ in range(2)]
    arrive(system, trip)
    for shipment in (first, second):
        call(system,"POST","/reception/verify",{"guide":shipment["guide"]})
    client, headers, _ = system
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda shipment: client.post(
            "/api/v1/reception/reserve", json={"guide":shipment["guide"],"code":"R2-N3-A"},headers=headers
        ), (first, second)))
    assert sorted(item.status_code for item in results) == [200,409]


def test_occupied_demo_seed_preloads_operational_stages():
    url = os.getenv("SMARTLOCKER_TEST_DATABASE_URL") or os.getenv("SMARTLOCKER_DATABASE_URL")
    if not url:
        pytest.skip("Configura una base PostgreSQL exclusiva para las pruebas.")
    schema_name = "test_demo_" + uuid4().hex
    with psycopg.connect(url, autocommit=True, connect_timeout=4) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name)))
        try:
            app = create_app(make_conninfo(url, options="-c search_path=" + schema_name),
                             demo_inventory="occupied")
            with TestClient(app) as client:
                token = client.post("/api/v1/auth/login", json={
                    "username": "demo",
                    "password": os.getenv("SMARTLOCKER_DEMO_PASSWORD", "SmartLockerDemo!"),
                }).json()["access_token"]
                headers = {"Authorization": "Bearer " + token}
                shipments = client.get("/api/v1/shipments", headers=headers).json()
                statuses = {shipment["status"] for shipment in shipments}
                assert {"asignada_bus", "en_carga", "en_transito", "pendiente_deposito", "disponible"} <= statuses
                assert any(
                    shipment["service_type"] == "carga" and shipment["weight"] >= 30
                    and shipment["slot_kind"] == "rack" for shipment in shipments
                )
                assert client.get("/api/v1/warehouse/summary", headers=headers).json()["reservada"] > 0
                with app.state.database.session() as repository:
                    repository.connection.execute("SELECT set_config('smartlocker.global_admin','on',true)")
                    assert repository.connection.execute("""
                        SELECT count(*) AS total FROM locker_appointments
                        WHERE status='returned_to_rack'
                    """).fetchone()["total"] >= 1
                    assert repository.connection.execute("""
                        SELECT count(*) AS total FROM parcels
                        WHERE company_id='boa-cargo' AND transport_mode='aereo'
                          AND cargo_released_at IS NULL
                    """).fetchone()["total"] == 0
        finally:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema_name)))


def test_alert_clock_idempotence_and_simulation_exports(system):
    trip = new_trip(system)
    shipment = call(system,"POST","/shipments",payload(trip, authorized=False),201)
    guide = shipment["guide"]
    arrive(system, trip)
    receive(system, guide)
    deposit(system, guide)
    with system[2].session(write=True) as repo:
        repo.connection.execute("UPDATE parcels SET registered_at=clock_timestamp()-interval '90 hours' WHERE guide=%s", (guide,))
    assert not any(row["guide"] == guide for row in call(system,"POST","/alerts/check")["created"])
    with system[2].session(write=True) as repo:
        repo.connection.execute("UPDATE parcels SET available_at=clock_timestamp()-interval '73 hours' WHERE guide=%s", (guide,))
    call(system,"POST","/alerts/check")
    assert not any(row["guide"] == guide for row in call(system,"POST","/alerts/check")["created"])
    alert, = [item for item in call(system,"GET","/alerts/pending") if item["guide"] == guide]
    one = call(system,"POST",f"/alerts/{alert['id']}/notify",{"channel":"sms"})
    two = call(system,"POST",f"/alerts/{alert['id']}/notify",{"channel":"sms"})
    assert one["status"] == "simulada" and one["id"] == two["id"] and two["attempts"] == 1
    batch = {"events":[{"id":str(uuid4()),"scenario":"E2","kind":"recepcion",
        "occurred_at":utcnow().isoformat(),"guide":guide,"slot_code":"R1-N2-A","data":{"seconds":12}}]}
    assert call(system,"POST","/simulation/import-events",batch)["imported"] == 1
    assert call(system,"POST","/simulation/import-events",batch)["duplicates"] == 1
    content = call(system,"GET","/simulation/export/json")
    assert content["events"][0]["scenario"] == "E2"
    assert all("recipient_name" not in item for item in content["inventory"])
    assert call(system,"GET","/simulation/export/csv").startswith(b"guide,")
    assert call(system,"GET",f"/shipments/guide/{guide}")["status"] == "disponible"


def test_new_shipment_remains_discoverable_as_it_moves_between_panels(system):
    trip = new_trip(system)
    item = call(system, "POST", "/shipments", payload(trip, authorized=False), 201)
    guide, shipment_id = item["guide"], item["id"]
    assert call(system, "GET", f"/shipments?q={guide}&stage=transport")[0]["guide"] == guide
    assert call(system, "GET", f"/shipments?q={guide}&stage=reception")[0]["guide"] == guide
    assert call(system, "GET", f"/departures/{trip}/shipments")[0]["guide"] == guide
    edited = call(system, "PATCH", f"/shipments/{shipment_id}", {"description": "Encomienda revisada", "weight": 3})
    assert edited["description"] == "Encomienda revisada" and edited["weight"] == 3
    arrive(system, trip)
    call(system, "PATCH", f"/shipments/{shipment_id}", {"weight": 4}, 409)
    call(system, "POST", "/reception/verify", {"guide": guide})
    endpoint = f"/reception/recommend-position/{guide}"
    choice = call(system, "GET", endpoint)["recommended"]
    assert choice and choice["kind"] == "rack"
    assert call(system, "GET", endpoint)["recommended"]["code"] == choice["code"]
    reserve = call(system, "POST", "/reception/reserve", {"guide": guide})
    assert reserve["slot_code"] == choice["code"]
    assert not call(system, "GET", f"/shipments?q={guide}&stage=pickup")
    deposit(system, guide)
    assert call(system, "GET", f"/shipments?q={guide}&stage=warehouse")[0]["status"] == "disponible"
    assert call(system, "GET", f"/shipments?q={guide}&stage=pickup")[0]["status"] == "disponible"


def test_notifying_removes_badge_without_resolving_uncollected_shipment(system):
    trip = new_trip(system)
    guide = call(system, "POST", "/shipments", payload(trip, authorized=False), 201)["guide"]
    arrive(system, trip)
    receive(system, guide)
    deposit(system, guide)
    with system[2].session(write=True) as repo:
        repo.connection.execute("UPDATE parcels SET available_at=clock_timestamp()-interval '74 hours' WHERE guide=%s", (guide,))
    call(system, "POST", "/alerts/check")
    alert = next(item for item in call(system, "GET", "/alerts/pending") if item["guide"] == guide)
    before = call(system, "GET", "/inbox/counts")["alerts"]
    call(system, "POST", f"/alerts/{alert['id']}/notify", {"channel": "sms"})
    assert call(system, "GET", "/inbox/counts")["alerts"] == before - 1
    assert not any(item["guide"] == guide for item in call(system, "GET", "/alerts/pending"))
    listed = next(item for item in call(system, "GET", "/alerts") if item["guide"] == guide)
    assert listed["last_notification"] and listed["resolved_at"] is None
    assert call(system, "GET", f"/shipments/guide/{guide}")["status"] == "disponible"


def test_rack_client_schedules_arrives_and_staff_acknowledges(system):
    trip = new_trip(system)
    rack_body = payload(trip, authorized=False)
    guide = call(system, "POST", "/shipments", rack_body, 201)["guide"]
    locker = call(system, "POST", "/shipments", payload(trip), 201)["guide"]
    call(system, "POST", "/pickup/visits/access-code", {"guide": guide}, 409)
    arrive(system, trip)
    for item in (guide, locker):
        receive(system, item)
        deposit(system, item)
    call(system, "POST", "/pickup/visits/access-code", {"guide": locker}, 409)
    call(system, "POST", "/pickup/visits/access-code", {"guide": guide}, 401, public=True)
    credentials = call(system, "POST", "/pickup/visits/access-code", {"guide": guide})
    call(system, "POST", "/customer/pickup/access", {**credentials, "guide": locker}, 403, public=True)
    first = call(system, "POST", "/customer/pickup/access", credentials, public=True)
    assert not first["reference"] and "slot_code" not in first
    call(system, "POST", "/customer/pickup/schedule",
         {**credentials, "scheduled_at": (utcnow() - timedelta(hours=1)).isoformat()}, 422, public=True)
    scheduled = call(system, "POST", "/customer/pickup/schedule",
                     {**credentials, "scheduled_at": next_business_time().isoformat()}, public=True)
    assert scheduled["reference"] and not scheduled["arrived_at"]
    before = call(system, "GET", "/inbox/counts")["arrivals"]
    checked_in = call(system, "POST", "/customer/pickup/arrive", credentials, public=True)
    assert scheduled["reference"] == checked_in["reference"] and checked_in["arrived_at"]
    assert call(system, "POST", "/customer/pickup/arrive", credentials, public=True) == checked_in
    assert call(system, "GET", "/inbox/counts")["arrivals"] == before + 1
    inbox = next(item for item in call(system, "GET", "/pickup/visits") if item["guide"] == guide)
    assert inbox["slot_code"].startswith("R") and inbox["acknowledged_at"] is None
    call(system, "POST", "/pickup/visits/acknowledge", {"guide": guide})
    assert call(system, "GET", "/inbox/counts")["arrivals"] == before
    assert call(system, "GET", f"/shipments/guide/{guide}")["status"] == "disponible"
    call(system, "POST", "/pickup/assisted", {
        "guide": guide, "identity_number": rack_body["recipient"]["identity_number"], "confirmed": True,
    })
    assert not any(item["guide"] == guide for item in call(system, "GET", "/pickup/visits"))
    call(system, "POST", "/customer/pickup/arrive", credentials, 403, public=True)


def test_locker_appointment_queries_do_not_consume_and_expiry_returns_to_rack(system):
    expired_before = call(system, "GET", "/commercial/summary")["expired_reservations"]
    trip = new_trip(system)
    shipment = call(system, "POST", "/shipments", payload(trip), 201)
    guide = shipment["guide"]
    arrive(system, trip)
    reserved = receive(system, guide)
    assert reserved["slot_kind"] == "casillero"
    credential = deposit(system, guide)["credential"]
    access = call(system, "POST", "/pickup/locker/access-code", {"guide": guide})
    scheduled_at = next_business_time()
    scheduled = call(system, "POST", "/customer/locker/schedule", {
        **access, "scheduled_at": scheduled_at.isoformat(),
    }, public=True)
    assert scheduled["status"] == "scheduled"
    assert datetime.fromisoformat(scheduled["expires_at"]) == scheduled_at + timedelta(hours=24)
    current_token = scheduled["credential"]["token"]
    appointment = call(system, "POST", "/customer/locker/appointment", access, public=True)
    assert appointment["status"] == "scheduled"
    assert datetime.fromisoformat(appointment["scheduled_at"]) == scheduled_at

    with system[2].session() as repo:
        before = repo.connection.execute("""
            SELECT used_at,revoked_at FROM qr_tokens WHERE guide=%s AND digest=encode(sha256(%s::bytea),'hex')
        """, (guide, current_token.encode())).fetchone()
        assert before == {"used_at": None, "revoked_at": None}
        assert repo.connection.execute(
            "SELECT count(*) AS count FROM pickup_completions WHERE guide=%s", (guide,)
        ).fetchone()["count"] == 0
        assert repo.connection.execute("SELECT status FROM parcels WHERE guide=%s", (guide,)).fetchone()["status"] == "disponible"

    expired_at = utcnow() - timedelta(minutes=1)
    expired_schedule = expired_at - timedelta(hours=24)
    with system[2].session(write=True) as repo:
        repo.connection.execute("""
            UPDATE locker_appointments SET scheduled_at=%s,expires_at=%s WHERE guide=%s
        """, (expired_schedule, expired_at, guide))
        repo.connection.execute("UPDATE parcels SET locker_pickup_at=%s WHERE guide=%s", (expired_schedule, guide))
        repo.connection.execute("""
            UPDATE qr_tokens SET expires_at=%s WHERE guide=%s AND used_at IS NULL AND revoked_at IS NULL
        """, (expired_at, guide))
    assert call(system, "POST", "/customer/locker/appointment", access, public=True)["status"] == "expired"
    call(system, "POST", "/pickup/validate-qr", {"token": current_token}, 403, public=True)
    call(system, "POST", "/customer/locker/schedule", {
        **access, "scheduled_at": next_business_time(11).isoformat(),
    }, 409, public=True)

    layout = call(system, "GET", "/warehouse/layout")
    rack = next(position for row in layout["racks"] for position in row["positions"]
                if position["state"] == "disponible")
    moved = call(system, "POST", "/warehouse/reassign", {
        "guide": guide, "code": rack["code"], "confirmed": True,
    })
    assert moved["shipment"]["slot_kind"] == "rack"
    assert call(system, "POST", "/customer/locker/appointment", access, 403, public=True)["detail"]
    assert call(system, "GET", "/commercial/summary")["expired_reservations"] == expired_before + 1


def test_moving_package_is_cargo_and_requires_assisted_rack_pickup(system):
    trip = new_trip(system)
    shipment = call(system, "POST", "/shipments", payload(trip, is_moving=True), 201)
    assert shipment["service_type"] == "carga"
    arrive(system, trip)
    reserved = receive(system, shipment["guide"])
    assert reserved["slot_kind"] == "rack"
    assert deposit(system, shipment["guide"])["credential"] is None


def test_terrestrial_quote_and_air_scope_closed(system):
    cities = call(system, "GET", "/destinations")
    assert len([city for city in cities if city["province"]]) == 15
    route = {
        "origin": "LPZ", "destination": "SCZ", "width_cm": 60, "height_cm": 40,
        "depth_cm": 40, "weight_kg": 2, "transport_mode": "terrestre",
        "carrier_company_id": "trans-copacabana",
    }
    quote = call(system, "POST", "/quotes", route)
    assert quote["transport_mode"] == "terrestre"
    assert quote["source"] == "Tarifa de demo" and float(quote["total"]) > 0
    cargo_quote = call(system, "POST", "/quotes", route | {"service_type": "carga"})
    assert cargo_quote["service_type"] == "carga" and cargo_quote["total"] == quote["total"]
    call(system, "POST", "/quotes", route | {"transport_mode": "aereo"}, status=422)
    call(system, "POST", "/departures/recommend", route | {"transport_mode": "aereo"}, status=422)
    call(system, "POST", "/shipments", payload(None, transport_mode="aereo"), status=422)
    call(system, "POST", "/transport-schedules/import", {
        "carrier_company_id": "trans-copacabana",
        "source_url": "https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda",
        "source_updated_at": utcnow().isoformat(),
        "authorization_reference": "TEST-ACCESS",
        "departures": [{
            "transport_mode": "aereo", "vehicle_code": "TEST-FLIGHT",
            "external_reference": "TEST-FLIGHT-01", "origin": "LPZ", "destination": "SCZ",
            "scheduled_at": (utcnow() + timedelta(hours=4)).isoformat(),
            "estimated_arrival_at": (utcnow() + timedelta(hours=5)).isoformat(),
            "max_weight_kg": 100, "max_volume_cm3": 2_000_000,
        }],
    }, status=422)

    outside = call(system, "POST", "/shipments", payload(
        None, destination="SCZ-WAR", amount=None,
    ), status=201)
    assert outside["destination"] == "SCZ-WAR"
    assert outside["status"] == "pendiente_transporte"


def test_company_isolation_and_branch_specific_capacity(system):
    primary_trip = new_trip(system)
    primary = call(system, "POST", "/shipments", payload(primary_trip), 201)
    trans_reference = call(system, "POST", "/shipments",
                            payload(primary_trip, carrier_reference="SHARED-REF-01"), 201)
    with system[2].session(write=True) as repo:
        repo.connection.execute("UPDATE operators SET role='admin' WHERE username='eldorado_envios'")
    ed_headers = login(system, "eldorado_envios")
    assert call_as(system, ed_headers, "GET", "/company/current")["id"] == "el-dorado"
    assert [site["code"] for site in call_as(system, ed_headers, "GET", "/sites")] == ["ELDORADO-BIMODAL"]
    assert call_as(system, ed_headers, "GET", f"/shipments/guide/{primary['guide']}", status=404)["detail"]
    assert not any(item["guide"] == primary["guide"] for item in
                   call_as(system, ed_headers, "GET", "/shipments"))
    el_dorado_layout = call_as(system, ed_headers, "GET", "/warehouse/layout")
    assert len(el_dorado_layout["lockers"]) == 24
    assert len(el_dorado_layout["racks"]) == 4
    assert sum(len(rack["positions"]) for rack in el_dorado_layout["racks"]) == 48

    scheduled = utcnow() + timedelta(hours=3)
    imported = call_as(system, ed_headers, "POST", "/transport-schedules/import", {
        "carrier_company_id": "el-dorado",
        "source_url": "https://www.flotaeldorado.com/pasajes-de-bus",
        "source_updated_at": utcnow().isoformat(),
        "authorization_reference": "DEMO-AUTH-TEST",
        "departures": [{
            "transport_mode": "terrestre", "vehicle_code": "ED-TEST-1",
            "external_reference": "DEMO", "origin": "LPZ", "destination": "SCZ",
            "scheduled_at": scheduled.isoformat(),
            "estimated_arrival_at": (scheduled + timedelta(hours=9)).isoformat(),
            "plate": "ED-TEST-1", "max_weight_kg": 100, "max_volume_cm3": 2_000_000,
        }],
    }, 200)
    assert imported["entries_available"] == 1
    departure = call_as(system, ed_headers, "GET", "/departures?carrier_company_id=el-dorado")[0]
    assert departure["company_id"] == "el-dorado"
    second = call_as(system, ed_headers, "POST", "/shipments",
                     payload(departure["id"], carrier_company_id="el-dorado",
                             carrier_reference="SHARED-REF-01"), 201)
    assert second["guide"] != primary["guide"]
    assert call(system, "GET", f"/shipments/guide/{second['guide']}", status=404)["detail"]
    assert call(system, "GET", "/shipments/guide/SHARED-REF-01")["guide"] == trans_reference["guide"]
    assert call_as(system, ed_headers, "GET", "/shipments/guide/SHARED-REF-01")["guide"] == second["guide"]


def test_expanding_bank_preserves_existing_reservation_and_reports_capacity(system):
    trip = new_trip(system)
    shipment = call(system, "POST", "/shipments", payload(trip), 201)
    arrive(system, trip)
    reserved = receive(system, shipment["guide"])
    original_slot = reserved["slot_code"]
    start = utcnow()
    before = call(system, "GET",
                  f"/sites/BIMODAL/availability?start_at={start.isoformat().replace('+00:00','Z')}&end_at="
                  f"{(start + timedelta(hours=24)).isoformat().replace('+00:00','Z')}")
    before_summary = call(system, "GET", "/commercial/summary")
    assert before["opening_time"] == "07:00:00"
    expanded = call(system, "POST", "/sites/BIMODAL/banks/expand", {
        "module_code": "TC-BANK-02", "label": "Ampliación de demo",
        "small_doors": 2, "medium_doors": 0, "large_doors": 0,
    }, 201)
    assert len(expanded["created"]) == 2
    after_layout = call(system, "GET", "/warehouse/layout")
    assert len(after_layout["lockers"]) == 26
    original = next(item for item in after_layout["lockers"] if item["code"] == original_slot)
    assert original["guide"] == shipment["guide"] and original["state"] == "reservada"
    after = call(system, "GET",
                 f"/sites/BIMODAL/availability?start_at={start.isoformat().replace('+00:00','Z')}&end_at="
                 f"{(start + timedelta(hours=24)).isoformat().replace('+00:00','Z')}")
    assert after["available_by_size"]["pequeno"] == before["available_by_size"]["pequeno"] + 2
    summary = call(system, "GET", "/commercial/summary")
    assert summary["locker_capacity"] == before_summary["locker_capacity"] + 2
    assert summary["confirmed_reservations"] == before_summary["confirmed_reservations"]
    added_small = next(item for item in after_layout["lockers"] if item["code"] in expanded["created"])
    assert (added_small["width"], added_small["height"], added_small["depth"], added_small["weight"]) == (
        50, 20, 60, 10,
    )


def test_holiday_hours_are_enforced_for_locker_appointments(system):
    day = next_business_time().date()
    holiday = call(system, "POST", "/sites/BIMODAL/holidays", {
        "holiday": day.isoformat(), "label": "Feriado de prueba",
    }, 201)
    assert holiday["label"] == "Feriado de prueba"
    try:
        trip = new_trip(system)
        shipment = call(system, "POST", "/shipments", payload(trip), 201)
        arrive(system, trip)
        receive(system, shipment["guide"])
        deposit(system, shipment["guide"])
        access = call(system, "POST", "/pickup/locker/access-code", {"guide": shipment["guide"]})
        outside = datetime.combine(day, time(18), tzinfo=BOLIVIA)
        call(system, "POST", "/customer/locker/schedule", {
            **access, "scheduled_at": outside.isoformat(),
        }, 422, public=True)
        inside = datetime.combine(day, time(10), tzinfo=BOLIVIA)
        scheduled = call(system, "POST", "/customer/locker/schedule", {
            **access, "scheduled_at": inside.isoformat(),
        }, 200, public=True)
        assert datetime.fromisoformat(scheduled["scheduled_at"]) == inside
    finally:
        call(system, "DELETE", f"/sites/BIMODAL/holidays/{day.isoformat()}")


def test_shared_bank_shows_occupancy_without_exposing_other_company_data(system):
    trip = new_trip(system)
    shipment = call(system, "POST", "/shipments", payload(trip), 201)
    arrive(system, trip)
    reserved = receive(system, shipment["guide"])
    shared_slot = reserved["slot_code"]

    call(system, "POST", "/sites/BIMODAL/access", {"company_id": "el-dorado"}, 201)
    with system[2].session(write=True) as repo:
        repo.connection.execute("UPDATE operators SET role='admin' WHERE username='eldorado_envios'")
    ed_headers = login(system, "eldorado_envios")
    call_as(system, ed_headers, "POST", "/operators", {
        "username": "ed_shared_staff", "name": "Operador de sede compartida",
        "password": "TestPassword123!", "role": "recepcion", "site_code": "BIMODAL",
    }, 201)
    shared_headers = login(system, "ed_shared_staff", "TestPassword123!")
    assert {site["code"] for site in call_as(system, shared_headers, "GET", "/sites")} == {
        "ELDORADO-BIMODAL", "BIMODAL",
    }
    position = call_as(system, shared_headers, "GET", f"/warehouse/positions/{shared_slot}")
    assert position["position"]["state"] == "ocupada"
    assert position["position"]["guide"] is None and position["shipment"] is None
    assert call_as(system, shared_headers, "GET", f"/shipments/guide/{shipment['guide']}",
                   status=404)["detail"]


def test_departure_is_not_schedulable_inside_two_hour_notice_window(system):
    soon = utcnow() + timedelta(minutes=90)
    bus = call(system, "POST", "/buses", {
        "transport_mode": "terrestre", "code": "NOTICE-MANUAL", "plate": "NOTICE-MANUAL",
        "max_weight_kg": 100, "max_volume_cm3": 2_000_000,
    }, 201)
    manual = call(system, "POST", "/departures", {
        "bus_id": bus["id"], "origin": "LPZ", "destination": "SCZ",
        "scheduled_at": soon.isoformat(),
        "estimated_arrival_at": (soon + timedelta(hours=8)).isoformat(),
    }, 201)
    assert manual["source_kind"] == "registered"
    assert call(system,"GET",f"/departures/{manual['id']}/history")[0]["action"] == "viaje_registrado"
    assert manual["id"] not in {trip["id"] for trip in call(system,"GET","/departures?carrier_company_id=trans-copacabana")}
    batch = call(system, "POST", "/transport-schedules/import", {
        "carrier_company_id": "trans-copacabana",
        "source_url": "https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda",
        "source_updated_at": utcnow().isoformat(),
        "authorization_reference": "DEMO-AUTH-TEST",
        "departures": [{
            "transport_mode": "terrestre", "vehicle_code": "NOTICE-1",
            "external_reference": "NOTICE-90M", "origin": "LPZ", "destination": "SCZ",
            "scheduled_at": soon.isoformat(),
            "estimated_arrival_at": (soon + timedelta(hours=8)).isoformat(),
            "plate": None, "max_weight_kg": 100, "max_volume_cm3": 2_000_000,
        }],
    })
    assert batch["entries_received"] == 1 and batch["entries_available"] == 0
    stale = utcnow() + timedelta(hours=4)
    stale_batch = call(system, "POST", "/transport-schedules/import", {
        "carrier_company_id": "trans-copacabana",
        "source_url": "https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda",
        "source_updated_at": (utcnow() - timedelta(hours=25)).isoformat(),
        "authorization_reference": "DEMO-AUTH-TEST",
        "departures": [{
            "transport_mode": "terrestre", "vehicle_code": "NOTICE-1",
            "external_reference": "STALE-SOURCE", "origin": "LPZ", "destination": "SCZ",
            "scheduled_at": stale.isoformat(),
            "estimated_arrival_at": (stale + timedelta(hours=8)).isoformat(),
            "max_weight_kg": 100, "max_volume_cm3": 2_000_000,
        }],
    })
    assert stale_batch["entries_received"] == 1 and stale_batch["entries_available"] == 0
    assert not any(item["external_reference"] == "NOTICE-90M" for item in
                   call(system, "GET", "/departures?carrier_company_id=trans-copacabana"))
    assert not any(item["external_reference"] == "STALE-SOURCE" for item in
                   call(system, "GET", "/departures?carrier_company_id=trans-copacabana"))


def test_pilot_spaces_verify_customer_ownership_and_dashboard_scope(system):
    admin = login(system, "plataforma.demo")
    call_as(system, admin, "GET", "/platform/catalog")
    call_as(system, admin, "GET", "/shipments", status=403)
    call(system, "GET", "/platform/catalog", status=403)
    saved = call_as(system, admin, "POST", "/platform/companies", {"id": "empresa-prueba", "name": "Empresa de prueba"})
    assert saved["id"] == "empresa-prueba"
    assert any(row["action"] == "empresa_guardada" for row in call_as(system, admin, "GET", "/platform/catalog")["history"])
    rack = call(system, "POST", "/racks", {"code": "R-PILOTO", "site_code": "BIMODAL", "label": "Rack de prueba",
        "levels": 4, "positions_per_level": 2, "width": 50, "height": 50, "depth": 60, "weight": 25}, 201)
    assert rack["positions"] == 8
    assert len(call(system, "GET", "/racks/R-PILOTO")["positions"]) == 8

    trip = new_trip(system)
    item = call(system, "POST", "/shipments", payload(trip), 201)
    guide = item["guide"]
    proof = call(system, "POST", f"/shipments/{guide}/customer-proof")
    data = {"username": "cliente.prueba", "password": "ClaveCliente456!", "guide": guide, "code": proof["code"]}
    call(system, "POST", "/customer/account/register", data | {"code": "0" * 32}, 403, public=True)
    customer_token = call(system, "POST", "/customer/account/register", data, 201, public=True)["access_token"]
    customer_headers = {"Authorization": "Bearer " + customer_token}
    assert {it["guide"] for it in call_as(system, customer_headers, "GET", "/customer/account/shipments")} == {guide}
    call_as(system, customer_headers, "GET", f"/customer/account/shipments/{guide}/history")
    call_as(system, customer_headers, "GET", "/customer/account/shipments/private/history", status=404)
    call_as(system, customer_headers, "GET", "/dashboard", status=401)
    board = call(system, "GET", "/dashboard?site=BIMODAL")
    assert board["overview"]["sample"] > 0 and len(board["hourly"]) == 24
    assert any(row["guide"] == guide and row["site_code"] == "BIMODAL" for row in board["shipments"])
    el_dorado = login(system, "eldorado_recepcion")
    assert call_as(system, el_dorado, "GET", "/dashboard")["company"] == "el-dorado"
    call_as(system, el_dorado, "GET", "/dashboard?site=BIMODAL", status=404)
    arrive(system, trip)
    received = call(system, "POST", "/reception/receive-piece", {"guide": guide})
    assert received["received_at"] and received["status"] == "en_transito"
    receive(system, guide)
    deposit(system, guide)
    call(system, "POST", "/warehouse/incidents", {"guide": guide, "reason": "otro", "notes": "Incidencia de prueba"}, 201)
    pending = call(system, "GET", "/alerts/pending")
    incident = next(row for row in pending if row["guide"] == guide and row["kind"] == "incidencia_otro")
    call(system, "POST", f"/alerts/{incident['id']}/resolve-incident")
    assert not any(row["id"] == incident["id"] for row in call(system, "GET", "/alerts/pending"))
