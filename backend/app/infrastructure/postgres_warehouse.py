from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

SQL_DIRECTORY = Path(__file__).with_name("sql")
WAREHOUSE_LOCK = 537_201_001
MIGRATIONS = ("schema.sql", "002_operations.sql", "003_layout.sql", "004_audit.sql", "005_pickup_visits.sql", "006_bimodal.sql", "007_locker_window.sql", "008_tariff_local_date.sql", "009_b2b_tenants.sql", "010_transport_cargo_appointments.sql", "011_terrestrial_locker_scope.sql", "012_pilot_spaces.sql")


@dataclass(frozen=True)
class Session:
    connection: psycopg.Connection


class Database:
    def __init__(self, database_url: str | None):
        self.database_url = database_url

    def initialize(self) -> None:
        with self.session(write=True, application_role=False) as repository:
            db = repository.connection
            db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
            applied = {row["name"] for row in db.execute("SELECT name FROM schema_migrations")}
            for filename in MIGRATIONS:
                if filename not in applied:
                    db.execute((SQL_DIRECTORY / filename).read_text(encoding="utf-8"), prepare=False)
                    db.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (filename,))

    def ping(self) -> None:
        with self.session() as repository:
            repository.connection.execute("SELECT 1").fetchone()

    @contextmanager
    def session(self, write: bool = False, application_role: bool = True) -> Iterator[Session]:
        if not self.database_url:
            raise RuntimeError("Configura SMARTLOCKER_DATABASE_URL en el entorno o en backend/.env.")
        with psycopg.connect(self.database_url, row_factory=dict_row, connect_timeout=5) as connection:
            connection.execute("SET LOCAL TIME ZONE 'UTC'")
            if application_role and connection.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='smartlocker_app') AS present"
            ).fetchone()["present"]:
                connection.execute("SET LOCAL ROLE smartlocker_app")
                connection.execute("""
                    SELECT set_config('smartlocker.company_id','trans-copacabana',true),
                           set_config('smartlocker.site_code','BIMODAL',true),
                           set_config('smartlocker.global_admin','off',true),
                           set_config('smartlocker.public_access','off',true)
                """)
            if write:
                connection.execute("SELECT pg_advisory_xact_lock(%s)", (WAREHOUSE_LOCK,))
            else:
                connection.execute("SET TRANSACTION READ ONLY")
            yield Session(connection)
