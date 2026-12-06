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
        repository.connection.execute("SELECT set_config('smartlocker.global_admin','on',true)")
        repository.connection.execute("SELECT set_config('smartlocker.company_id','trans-copacabana',true)")
        repository.connection.execute("SELECT set_config('smartlocker.site_code','BIMODAL',true)")
        store = OperationsStore(repository.connection)
        users = [
            ("plataforma.demo", "Administración SmartLocker (demo)", "admin", None, None),
            ("demo", "Ana Rojas (demo)", "admin", "trans-copacabana", "BIMODAL"),
            ("envios", "Operador de envíos", "envios", "trans-copacabana", "BIMODAL"),
            ("recepcion", "Operador de recepción", "recepcion", "trans-copacabana", "BIMODAL"),
            ("ventanilla", "Operador de ventanilla", "ventanilla", "trans-copacabana", "BIMODAL"),
            ("eldorado_envios", "Operador El Dorado", "envios", "el-dorado", "ELDORADO-BIMODAL"),
            ("eldorado_recepcion", "Recepción El Dorado", "recepcion", "el-dorado", "ELDORADO-BIMODAL"),
            ("eldorado_ventanilla", "Ventanilla El Dorado", "ventanilla", "el-dorado", "ELDORADO-BIMODAL"),
        ]
        configure_demo_sites(store)
        store.run("""
            UPDATE companies SET website_url=CASE id
                WHEN 'trans-copacabana' THEN 'https://transcopacabanasa.com.bo/'
                WHEN 'el-dorado' THEN 'https://www.flotaeldorado.com/'
                ELSE website_url END
            WHERE id IN ('trans-copacabana','el-dorado') AND website_url IS NULL
        """)
        for username, name, role, company_id, site_code in users:
            if not store.one("SELECT id FROM operators WHERE username=%s", (username,)):
                store.insert("operators", {
                    "username": username, "name": name, "role": role,
                    "company_id": company_id, "site_code": site_code,
                    "password_hash": password_hasher.hash(password),
                })
        demo = store.one("SELECT id FROM operators WHERE username='demo'")["id"]
        ops = Storage(store, demo)
        routes = [
            ("042", "SCZ", "LPZ", "trans-copacabana", "terrestre"),
            ("037", "SCZ", "CBB", "trans-copacabana", "terrestre"),
            ("055", "LPZ", "SCZ", "trans-copacabana", "terrestre"),
            ("061", "CBB", "SCZ", "trans-copacabana", "terrestre"),
            ("073", "SCZ", "TJA", "trans-copacabana", "terrestre"),
            ("088", "SCZ", "ORU", "trans-copacabana", "terrestre"),
            ("ED-101", "LPZ", "SCZ", "el-dorado", "terrestre"),
        ]
        bus_ids = {}
        for i, (code, origin, destination, company_id, mode) in enumerate(routes):
            store.run("""
                INSERT INTO buses
                    (company_id,code,plate,max_weight_kg,max_volume_cm3,transport_mode,website_url,
                     source_kind,capacity_confirmed,plate_confirmed,enabled)
                VALUES (%s,%s,%s,550,12000000,%s,%s,'demo',true,true,true)
                ON CONFLICT (company_id,code) DO NOTHING
            """, (company_id, code, "D-" + code, mode,
                  "https://www.flotaeldorado.com/" if company_id == "el-dorado" else
                  "https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda"))
            vehicle = store.one("SELECT id,source_kind,enabled FROM buses WHERE company_id=%s AND code=%s",
                                (company_id, code))
            if vehicle["source_kind"] != "demo" or not vehicle["enabled"]:
                continue
            bus_id = vehicle["id"]
            bus_ids[code] = bus_id
            if not store.one("""
                SELECT id FROM departures WHERE bus_id=%s AND origin=%s AND destination=%s
                AND scheduled_at>%s AND status IN ('programada','en_carga')
            """, (bus_id, origin, destination, now + timedelta(minutes=45))):
                scheduled = (now + timedelta(hours=2 + i, minutes=15)).replace(second=0, microsecond=0)
                store.run("""
                    INSERT INTO departures
                        (bus_id,company_id,origin,destination,scheduled_at,estimated_arrival_at,
                         source_url,external_reference,source_kind,source_updated_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'demo',clock_timestamp())
                    ON CONFLICT (bus_id,scheduled_at) DO NOTHING
                """, (bus_id, company_id, origin, destination, scheduled,
                      scheduled + timedelta(hours=9),
                      "https://www.flotaeldorado.com/" if company_id == "el-dorado" else
                      "https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda", code))
        marker = store.one("SELECT seeded_at FROM demo_runs WHERE name='occupied-v1'")
        safe_demo_inventory = occupied and len(bus_ids) == len(routes)
        if safe_demo_inventory and not marker:
            seed_occupied(ops, store, bus_ids, now)
            store.insert("demo_runs", {"name": "occupied-v1"}, "name")
        additional_marker = store.one("SELECT seeded_at FROM demo_runs WHERE name='occupied-v2'")
        if safe_demo_inventory and not additional_marker:
            seed_occupied_additions(ops, store, bus_ids, now)
            store.insert("demo_runs", {"name": "occupied-v2"}, "name")


def configure_demo_sites(store):
    sites = [
        ("ELDORADO-BIMODAL", "SCZ", "Terminal Bimodal · El Dorado", "el-dorado", "terminal",
         "07:00", "20:00", "https://www.flotaeldorado.com/"),
    ]
    for code, city, label, company, kind, opens, closes, website in sites:
        store.run("""
            INSERT INTO warehouses (code,city,label,company_id,site_type,opening_time,closing_time,
                sunday_opening_time,sunday_closing_time,holiday_opening_time,holiday_closing_time,
                website_url,active)
            VALUES (%s,%s,%s,%s,%s,%s,%s,'07:00','16:00','07:00','16:00',%s,true)
            ON CONFLICT (code) DO NOTHING
        """, (code, city, label, company, kind, opens, closes, website))
    store.run("""
        INSERT INTO locker_modules (code,warehouse_code,label)
        VALUES ('ED-QR-BIMODAL','ELDORADO-BIMODAL','Casilleros El Dorado')
        ON CONFLICT (code) DO NOTHING
    """)
    for index in range(1, 25):
        size = "pequeno" if index <= 12 else "mediano" if index <= 20 else "grande"
        width, height, depth, weight = (
            (50, 20, 60, 10) if size == "pequeno" else
            (50, 40, 60, 15) if size == "mediano" else (50, 60, 60, 25)
        )
        code = f"ED-C-{index:02d}"
        store.run("""
            INSERT INTO slots (code,kind,warehouse_code,module_code,width,height,depth,weight,accepts_fragile,
                size,nominal_width,nominal_height,nominal_depth,opening_width,opening_height,opening_depth,
                layout_row,layout_column,relative_width,relative_height,x,y)
            VALUES (%s,'casillero','ELDORADO-BIMODAL','ED-QR-BIMODAL',%s,%s,%s,%s,false,%s,
                %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (code) DO NOTHING
        """, (code, width, height, depth, weight, size, width, height, depth, width - 2, height - 2,
              depth - 2, 1 if index <= 12 else 2, (index - 1) % 12 + 1, width / 40,
              height / 20,
              ((index - 1) % 12) * width, ((index - 1) // 12) * 60))
    store.run("""
        INSERT INTO locker_state (slot_code)
        SELECT code FROM slots WHERE warehouse_code='ELDORADO-BIMODAL' AND kind='casillero'
        ON CONFLICT (slot_code) DO NOTHING
    """)
    shelves = (
        (3, 6, "pequeno", 40, 40, 60, 10, 2),
        (2, 4, "mediano", 60, 45, 60, 20, 2),
        (1, 2, "grande", 120, 50, 60, 45, 2),
    )
    for rack_number in range(1, 5):
        rack_code = f"ED-R{rack_number}"
        store.run("""
            INSERT INTO racks (code,label,warehouse_code)
            VALUES (%s,%s,'ELDORADO-BIMODAL')
            ON CONFLICT (code) DO NOTHING
        """, (rack_code, f"Rack {rack_number} · El Dorado"))
        for level, quantity, size, width, height, depth, weight, clearance in shelves:
            store.run("""
                INSERT INTO rack_levels (rack_code,level) VALUES (%s,%s)
                ON CONFLICT DO NOTHING
            """, (rack_code, level))
            for column in range(1, quantity + 1):
                slot_code = f"{rack_code}-N{level}-{chr(64 + column)}"
                store.run("""
                    INSERT INTO slots (
                        code,kind,rack_code,level,warehouse_code,width,height,depth,weight,
                        accepts_fragile,size,nominal_width,nominal_height,nominal_depth,
                        opening_width,opening_height,opening_depth,layout_row,layout_column,
                        relative_width,x,y
                    ) VALUES (%s,'rack',%s,%s,'ELDORADO-BIMODAL',%s,%s,%s,%s,%s,%s,
                        %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (code) DO NOTHING
                """, (slot_code, rack_code, level, width - clearance, height - clearance,
                      depth - clearance, weight, level == 2, size, width, height, depth,
                      width - clearance, height - clearance, depth - clearance, 4 - level, column,
                      width / 40, (column - 1) * width,
                      0 if level == 3 else 40 if level == 2 else 85))
    for company, site, amount in (
        ("trans-copacabana", "BIMODAL", Decimal("850.00")),
        ("el-dorado", "ELDORADO-BIMODAL", Decimal("850.00")),
    ):
        store.run("""
            INSERT INTO commercial_contracts
                (company_id,site_code,modality,contracted_capacity,monthly_fee,setup_fee)
            SELECT %s,%s,'dedicated_monthly',24,%s,%s
            WHERE NOT EXISTS (SELECT 1 FROM commercial_contracts WHERE company_id=%s AND site_code=%s)
        """, (company, site, amount, Decimal("28500.00") if company == "trans-copacabana"
              else Decimal("0.00"), company, site))


def seed_occupied(ops, store, bus_ids, now):
    old = now - timedelta(days=5)
    trip = store.insert("departures", {
        "bus_id": bus_ids["055"], "company_id": "trans-copacabana",
        "origin": "LPZ", "destination": "SCZ", "source_kind": "demo",
        "source_url": "https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda",
        "source_updated_at": now,
        "scheduled_at": old + timedelta(hours=4), "estimated_arrival_at": old + timedelta(hours=10),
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
    ops.update_trip(trip, "depart", old + timedelta(hours=4))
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
        "bus_id": bus_ids["061"], "company_id": "trans-copacabana",
        "origin": "CBB", "destination": "SCZ", "source_kind": "demo",
        "source_url": "https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda",
        "source_updated_at": now,
        "scheduled_at": now + timedelta(hours=3), "estimated_arrival_at": now + timedelta(hours=8),
    })
    ops.create(package(12, origin="CBB", departure_id=transit_trip), now)
    ops.update_trip(transit_trip, "depart", now)
    ops.notices.check()


def seed_occupied_additions(ops, store, bus_ids, now):
    old = now - timedelta(days=5)
    history_trip = store.insert("departures", {
        "bus_id": bus_ids["055"], "company_id": "trans-copacabana",
        "origin": "LPZ", "destination": "SCZ", "source_kind": "demo",
        "source_url": "https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda",
        "source_updated_at": now, "scheduled_at": old + timedelta(hours=5),
        "estimated_arrival_at": old + timedelta(hours=11),
    })
    cargo = ops.create(demo_package(13, history_trip, weight_kg=35, service_type="carga"), old)
    expired = ops.create(demo_package(14, history_trip), old)
    ops.update_trip(history_trip, "depart", old + timedelta(hours=5))
    ops.update_trip(history_trip, "arrive", old + timedelta(hours=11))

    for shipment in (cargo, expired):
        parcel = ops.verify(ops.get(shipment["guide"]), {
            "requires_review": False, "damaged": False, "authorized": None, "observations": None,
        })
        parcel = ops.reserve(parcel)
        ops.deposit(parcel, True, True)
        if shipment is expired and parcel["slot_kind"] == "casillero":
            expired_at = old + timedelta(hours=12)
            guide = shipment["guide"]
            store.update("parcels", "guide", guide, {"locker_pickup_at": expired_at})
            store.run("""
                UPDATE locker_appointments SET scheduled_at=%s,expires_at=%s,status='scheduled'
                WHERE guide=%s
            """, (expired_at, expired_at + timedelta(hours=24), guide))
            store.run("""
                UPDATE qr_tokens SET expires_at=%s
                WHERE guide=%s AND used_at IS NULL AND revoked_at IS NULL
            """, (expired_at + timedelta(hours=24), guide))
            ops.expire_locker_reservations()
            parcel = ops.get(guide)
            proposal = ops.recommend_storage(parcel)
            rack = next((choice for choice in [proposal["recommended"], *proposal["alternatives"]]
                         if choice and choice["kind"] == "rack"), None)
            if rack:
                ops.reassign(parcel, rack["code"], True)

    scheduled_trip = store.insert("departures", {
        "bus_id": bus_ids["055"], "company_id": "trans-copacabana",
        "origin": "LPZ", "destination": "SCZ", "source_kind": "demo",
        "source_url": "https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda",
        "source_updated_at": now, "scheduled_at": now + timedelta(hours=4),
        "estimated_arrival_at": now + timedelta(hours=13),
    })
    ops.create(demo_package(15, scheduled_trip), now)

    loading_trip = store.insert("departures", {
        "bus_id": bus_ids["042"], "company_id": "trans-copacabana",
        "origin": "SCZ", "destination": "LPZ", "source_kind": "demo",
        "source_url": "https://transcopacabanasa.com.bo/index.php/destinos/carga-encomienda",
        "source_updated_at": now, "scheduled_at": now + timedelta(hours=6),
        "estimated_arrival_at": now + timedelta(hours=15),
    })
    ops.create(demo_package(16, loading_trip, origin="SCZ", destination="LPZ"), now)
    ops.update_trip(loading_trip, "load")

    store.run("SELECT set_config('smartlocker.company_id','trans-copacabana',true)")
    store.run("SELECT set_config('smartlocker.site_code','BIMODAL',true)")


def demo_package(index, departure_id, **changes):
    return {
        "origin": "LPZ", "destination": "SCZ", "width_cm": 29, "height_cm": 22, "depth_cm": 18,
        "weight_kg": 2.4, "pieces": 1, "description": "Material de demostración",
        "fragile": False, "special_conditions": False, "authorized": True, "can_rotate": False,
        "service_type": "encomienda", "is_moving": False,
        "mode": "prepago", "amount": Decimal("45.00"), "confirm_payment": True,
        "payment_method": "efectivo", "departure_id": departure_id,
        "transport_mode": "terrestre", "carrier_company_id": "trans-copacabana",
        "sender": {"full_name": "Remitente Demo", "identity_number": "DEMO-S", "complement": "",
                   "phone": "00000000", "email": None},
        "recipient": {"full_name": f"Destinatario Demo {index}", "identity_number": f"DEMO-{index:03}",
                      "complement": "", "phone": "00000000", "email": None},
        **changes,
    }


def main():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    parser = argparse.ArgumentParser(description="Carga datos ficticios de SmartLocker.")
    parser.add_argument("--mode", choices=["empty", "occupied"], default="empty")
    parser.add_argument("--admin", help="Crea un administrador de plataforma y solicita su contraseña de forma privada.")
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
                "role": "admin", "company_id": None, "site_code": None,
                "password_hash": password_hasher.hash(secret),
            })
        print("Administrador creado.")
    else:
        seed(database, occupied=args.mode == "occupied")


if __name__ == "__main__":
    main()
