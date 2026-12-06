import argparse
from getpass import getpass
import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

from app.application.storage import Storage
from app.domain.logistics import utcnow
from app.infrastructure.operations_store import OperationsStore
from app.infrastructure.postgres_warehouse import Database
from app.security import password_hasher


def seed(database, occupied=False):
    now = utcnow()
    password = os.getenv("SMARTLOCKER_DEMO_PASSWORD", "SmartLockerDemo!")
    with database.session(write=True) as repository:
        store = OperationsStore(repository.connection)
        users = [
            ("demo", "Ana Rojas (demo)", "admin"),
            ("envios", "Operador de envíos", "envios"),
            ("recepcion", "Operador de recepción", "recepcion"),
            ("ventanilla", "Operador de ventanilla", "ventanilla"),
        ]
        for username, name, role in users:
            if not store.one("SELECT id FROM operators WHERE username=%s", (username,)):
                store.insert("operators", {
                    "username": username, "name": name, "role": role, "password_hash": password_hasher.hash(password),
                })
        demo = store.one("SELECT id FROM operators WHERE username='demo'")["id"]
        ops = Storage(store, demo)
        routes = [("042", "SCZ", "LPZ"), ("037", "SCZ", "CBB"), ("055", "LPZ", "SCZ"),
                  ("061", "CBB", "SCZ"), ("073", "SCZ", "TJA"), ("088", "SCZ", "ORU")]
        bus_ids = {}
        for i, (code, origin, destination) in enumerate(routes):
            store.run("""
                INSERT INTO buses (code,plate,max_weight_kg,max_volume_cm3)
                VALUES (%s,%s,550,12000000) ON CONFLICT (code) DO NOTHING
            """, (code, "D-" + code))
            bus_id = store.one("SELECT id FROM buses WHERE code=%s", (code,))["id"]
            bus_ids[code] = bus_id
            if not store.one("""
                SELECT id FROM departures WHERE bus_id=%s AND origin=%s AND destination=%s
                AND scheduled_at>%s AND status IN ('programada','en_carga')
            """, (bus_id, origin, destination, now + timedelta(minutes=45))):
                scheduled = (now + timedelta(hours=2 + i)).replace(second=0, microsecond=0)
                store.run("""
                    INSERT INTO departures (bus_id,origin,destination,scheduled_at,estimated_arrival_at)
                    VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
                """, (bus_id, origin, destination, scheduled, scheduled + timedelta(hours=9)))
        marker = store.one("SELECT seeded_at FROM demo_runs WHERE name='occupied-v1'")
        if occupied and not marker:
            seed_occupied(ops, store, bus_ids, now)
            store.insert("demo_runs", {"name": "occupied-v1"}, "name")


def seed_occupied(ops, store, bus_ids, now):
    old = now - timedelta(days=5)
    trip = store.insert("departures", {
        "bus_id": bus_ids["055"], "origin": "LPZ", "destination": "SCZ",
        "scheduled_at": old + timedelta(hours=1), "estimated_arrival_at": old + timedelta(hours=10),
    })

    def package(index, **changes):
        return {
            "origin": "LPZ", "destination": "SCZ", "width_cm": 29, "height_cm": 22, "depth_cm": 18,
            "weight_kg": 2.4, "pieces": 1, "description": "Material de demostración",
            "fragile": False, "special_conditions": False, "authorized": True, "can_rotate": False,
            "mode": "prepago", "amount": Decimal("45.00"), "confirm_payment": True,
            "payment_method": "efectivo", "departure_id": trip,
            "sender": {"full_name": "Remitente Demo", "identity_number": "DEMO-S", "complement": "",
                       "phone": "00000000", "email": None},
            "recipient": {"full_name": f"Destinatario Demo {index}", "identity_number": f"DEMO-{index:03}",
                          "complement": "", "phone": "00000000", "email": None},
            **changes,
        }

    examples = [
        package(1), package(2, mode="por_pagar", confirm_payment=False, weight_kg=12, width_cm=55, height_cm=35),
        package(3, fragile=True), package(4, width_cm=180), package(5, authorized=False),
        package(6, special_conditions=True), package(7), package(8, width_cm=98, height_cm=44, weight_kg=28),
        package(9), package(10, authorized=False),
    ]
    guides = [ops.create(data, old)["guide"] for data in examples]
    ops.update_trip(trip, "depart", old + timedelta(hours=1))
    ops.update_trip(trip, "arrive", old + timedelta(hours=10))
    for index, guide in enumerate(guides, 1):
        parcel = ops.verify(ops.get(guide), {
            "requires_review": False, "damaged": False, "authorized": None, "observations": None,
        })
        if parcel["status"] == "revision":
            continue
        parcel = ops.reserve(parcel)
        if parcel["status"] == "pendiente_deposito" and index != 7:
            result = ops.deposit(parcel, True, True)
            if index <= 3:
                since = old + timedelta(hours=11 + index)
                store.update("parcels", "guide", guide, {"available_at": since, "stored_at": since})
            if index == 5:
                ops.assisted(result["shipment"], "DEMO-005", "", True)
    ops.create(package(11, origin="SCZ", destination="CIJ", departure_id=None), now)
    transit_trip = store.insert("departures", {
        "bus_id": bus_ids["061"], "origin": "CBB", "destination": "SCZ",
        "scheduled_at": now + timedelta(hours=1), "estimated_arrival_at": now + timedelta(hours=8),
    })
    ops.create(package(12, origin="CBB", departure_id=transit_trip), now)
    ops.update_trip(transit_trip, "depart", now)
    ops.notices.check()


def main():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    parser = argparse.ArgumentParser(description="Carga datos ficticios de SmartLocker.")
    parser.add_argument("--mode", choices=["empty", "occupied"], default="empty")
    parser.add_argument("--admin", help="Crea un administrador propio. Solicita la contraseña sin mostrarla.")
    args = parser.parse_args()
    database = Database(os.getenv("SMARTLOCKER_DATABASE_URL"))
    database.initialize()
    if args.admin:
        secret = getpass("Contraseña para el administrador: ")
        if len(secret) < 12 or secret != getpass("Repite la contraseña: "):
            parser.error("Usa doce caracteres como mínimo y confirma la misma contraseña.")
        with database.session(write=True) as repository:
            store = OperationsStore(repository.connection)
            username = args.admin.strip().lower()
            if not username or store.one("SELECT id FROM operators WHERE username=%s", (username,)):
                parser.error("El usuario está vacío o ya existe.")
            store.insert("operators", {
                "username": username, "name": username,
                "role": "admin", "password_hash": password_hasher.hash(secret),
            })
        print("Administrador creado.")
    else:
        seed(database, occupied=args.mode == "occupied")


if __name__ == "__main__":
    main()
