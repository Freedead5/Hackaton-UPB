import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import IntegrityError, OperationalError

from app.application.warehouse import OperationError
from app.application.notifications import Notifications
from app.application.storage import Storage
from app.infrastructure.operations_store import OperationsStore
from app.infrastructure.postgres_warehouse import Database
from app.presentation.api import b2b_routes, customer_routes, dashboard_routes, pickup_visit_routes, platform_routes, simulation_routes, storage_routes, transport_routes
from app.seed import seed

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
logger = logging.getLogger(__name__)


def create_app(database_url: str | None = None, demo_inventory: str | None = None) -> FastAPI:
    database = Database(database_url or os.getenv("SMARTLOCKER_DATABASE_URL"))
    simulated = os.getenv("SMARTLOCKER_SIMULATED", "true").lower() == "true"
    demo = os.getenv("SMARTLOCKER_DEMO", "true").lower() == "true"
    inventory = demo_inventory or os.getenv("SMARTLOCKER_DEMO_INVENTORY", "occupied")

    def check():
        with database.session(write=True) as repository:
            repository.connection.execute("SELECT set_config('smartlocker.global_admin','on',true)")
            store = OperationsStore(repository.connection)
            Storage(store, simulated=simulated).expire_locker_reservations()
            Notifications(store).check()
            for door in store.all("""
                SELECT l.slot_code,p.guide FROM locker_state l JOIN parcels p ON p.slot_code=l.slot_code
                WHERE l.door_open AND p.status='retiro_en_proceso'
                  AND l.opened_at<clock_timestamp()-interval '2 minutes'
                  AND NOT EXISTS (
                    SELECT 1 FROM parcel_events e WHERE e.guide=p.guide
                    AND e.kind='puerta_abierta_prolongada' AND e.occurred_at>=l.opened_at)
            """):
                store.event(door["guide"], "puerta_abierta_prolongada", slot=door["slot_code"])
                store.open_alert(door["guide"], "incidencia_falla_puerta")

    async def alert_worker():
        while True:
            try:
                await asyncio.to_thread(check)
            except Exception:
                logger.exception("No se pudo revisar la antigüedad de las encomiendas.")
            await asyncio.sleep(60)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await asyncio.to_thread(database.initialize)
        if demo:
            await asyncio.to_thread(seed, database, demo and simulated and inventory == "occupied")
        task = asyncio.create_task(alert_worker())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    application = FastAPI(title="SmartLocker Bimodal", version="0.3.0", lifespan=lifespan)
    application.state.database = database
    application.state.secret = os.getenv("SMARTLOCKER_SECRET") or os.getenv("SMARTLOCKER_PIN_SECRET") or secrets.token_urlsafe(48)
    application.state.load_minutes = max(120, int(os.getenv("SMARTLOCKER_LOADING_MINUTES", "120")))
    application.state.qr_minutes = max(1, int(os.getenv("SMARTLOCKER_QR_MINUTES", "10")))
    application.state.simulated = simulated
    application.add_middleware(
        CORSMiddleware,
        allow_origins=os.getenv(
            "SMARTLOCKER_CORS", "http://localhost:5173,http://127.0.0.1:5173",
        ).split(","),
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization"],
    )

    @application.exception_handler(OperationError)
    async def handle_operation_error(_: Request, error: OperationError):
        return JSONResponse({"detail": str(error)}, status_code=error.status_code)

    @application.exception_handler(OperationalError)
    async def handle_database_error(_: Request, __: OperationalError):
        logger.warning("Falló una conexión a PostgreSQL.")
        return JSONResponse({"detail": "PostgreSQL no está disponible."}, status_code=503)

    @application.exception_handler(IntegrityError)
    async def handle_constraint(_: Request, __: IntegrityError):
        return JSONResponse({"detail": "El registro está duplicado o hace referencia a datos inexistentes."},
                            status_code=409)

    @application.get("/health", tags=["Diagnóstico"])
    @application.get("/api/v1/health", tags=["Diagnóstico"])
    def health():
        database.ping()
        return {"status": "ok", "database": "postgresql", "version": application.version,
                "mode": "simulation" if simulated else "operational"}

    for router in (
        transport_routes.router, storage_routes.router, pickup_visit_routes.router,
        simulation_routes.router, b2b_routes.router, platform_routes.router, customer_routes.router, dashboard_routes.router,
    ):
        application.include_router(router, prefix="/api/v1")
    return application


app = create_app()
