import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.domain.logistics import utcnow
from app.infrastructure.operations_store import OperationsStore
from app.main import create_app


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


def new_trip(system, capacity=40):
    departure = utcnow() + timedelta(hours=3)
    with system[2].session(write=True) as repo:
        store = OperationsStore(repo.connection)
        bus = store.one("SELECT id FROM buses WHERE code='055'")["id"]
        return store.insert("departures", {
            "bus_id":bus, "origin":"LPZ", "destination":"SCZ", "scheduled_at":departure,
            "estimated_arrival_at":departure+timedelta(hours=9), "parcel_limit":capacity,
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
    for rack in layout["racks"]:
        assert [sum(slot["level"] == level for slot in rack["positions"]) for level in (3,2,1)] == [6,4,2]
    assert call(system,"GET","/warehouse/summary")["total"] == 72
    call(system, "GET", "/warehouse/layout", status=401, public=True)
    c = system[0]
    token = c.post("/api/v1/auth/login", json={"username":"envios",
        "password":os.getenv("SMARTLOCKER_DEMO_PASSWORD","SmartLockerDemo!")}).json()["access_token"]
    assert c.post("/api/v1/alerts/check", headers={"Authorization":"Bearer "+token}).status_code == 403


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
    call(system,"POST","/pickup/validate-qr",{"token":"SMARTLOCKER:GUIA:"+guide},403,True)
    token = call(system,"POST","/pickup/issue-qr",{"guide":guide})["credential"]["token"]
    assert call(system,"POST","/pickup/validate-qr",{"token":token},public=True)["slot_code"] == reserved["slot_code"]
    call(system,"POST","/pickup/confirm",{"token":token,"removed":True,"closed":True},409,True)
    assert call(system,"POST","/pickup/authorize-opening",{"token":token},public=True)["opened"]
    assert call(system,"GET",f"/lockers/{reserved['slot_code']}")["door_open"]
    call(system,"POST","/pickup/confirm",{"token":token,"removed":True,"closed":False},409,True)
    assert call(system,"POST","/pickup/confirm",{"token":token,"removed":True,"closed":True},public=True)["status"] == "entregada"
    call(system,"POST","/pickup/validate-qr",{"token":token},403,True)
    assert call(system,"GET",f"/warehouse/positions/{reserved['slot_code']}")["position"]["state"] == "disponible"
    history = call(system,"GET",f"/shipments/{shipment['id']}/history")
    assert {"guia_generada","reserva","apertura","cierre","retiro_confirmado"}.issubset({row["kind"] for row in history})


def test_payment_identity_and_fifo_on_release(system):
    trip = new_trip(system)
    values = {"width_cm":90,"height_cm":35,"depth_cm":51,"weight_kg":30,
              "mode":"por_pagar","confirm_payment":False}
    first, second = (payload(trip, **values), payload(trip, **values))
    parent = call(system,"POST","/shipments",first,201)
    waiting = call(system,"POST","/shipments",second,201)
    arrive(system, trip)
    with system[2].session(write=True) as repo:
        repo.connection.execute("UPDATE slots SET enabled=(code='R1-N1-A') WHERE kind='rack' AND level=1")
    try:
        assert receive(system,parent["guide"])["slot_code"] == "R1-N1-A"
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
                     {**credentials, "scheduled_at": (utcnow() + timedelta(hours=2)).isoformat()}, public=True)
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
