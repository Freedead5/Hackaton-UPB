import csv
import io

from fastapi import APIRouter, Depends, Query, Request, Response
from psycopg.types.json import Jsonb

from app.presentation.api.dependencies import operation
from app.presentation.api.operations_schemas import SimulationBatch
from app.security import require

router = APIRouter(prefix="/simulation", tags=["FlexSim"], dependencies=[Depends(require())])

SCENARIOS = {
    "E0": {"strategy": "convencional", "racks": False, "lockers": False},
    "E1": {"strategy": "best_fit", "racks": True, "lockers": False, "capacity": 48},
    "E2": {"strategy": "best_fit", "racks": True, "lockers": True, "capacity": 72},
}


@router.get("/parameters")
def parameters(request: Request, equivalent_capacity: int | None = Query(None, ge=1)):
    return {
        "timezone": "America/La_Paz", "loading_margin_min": request.app.state.load_minutes,
        "alert_hours": 72, "scenarios": SCENARIOS, "equivalent_capacity": equivalent_capacity,
    }


@router.get("/warehouse-layout")
def simulation_layout(request: Request, scenario: str = Query("E2", pattern="^E[012]$")):
    with operation(request) as ops:
        layout = ops.store.layout()
    return {
        "racks": layout["racks"] if SCENARIOS[scenario]["racks"] else [],
        "lockers": layout["lockers"] if SCENARIOS[scenario]["lockers"] else [],
    }


def safe_inventory(ops):
    keys = (
        "guide", "departure_id", "width", "height", "depth", "weight", "volume_cm3", "pieces",
        "size", "mode", "paid", "balance", "fragile", "authorized", "special_conditions",
        "slot_code", "status", "origin", "destination", "registered_at", "arrived_at",
        "received_at", "stored_at", "available_at", "picked_up_at", "pickup_mode",
        "transport_mode", "cargo_released_at", "locker_pickup_at",
    )
    rows = ops.store.all("SELECT id FROM parcels ORDER BY id")
    return [{key: parcel[key] for key in keys} for parcel in (ops.get(row["id"]) for row in rows)]


@router.get("/initial-inventory")
def initial_inventory(request: Request):
    with operation(request) as ops:
        return safe_inventory(ops)


@router.get("/events")
def events(request: Request, scenario: str | None = Query(None, pattern="^E[012]$")):
    with operation(request) as ops:
        return ops.store.all("""
            SELECT * FROM simulation_events WHERE (%s::text IS NULL OR scenario=%s)
            ORDER BY occurred_at,id
        """, (scenario, scenario))


@router.post("/import-events")
def import_events(body: SimulationBatch, request: Request):
    with operation(request, write=True) as ops:
        ops.require_simulation()
        imported = 0
        for item in body.events:
            result = ops.store.one("""
                INSERT INTO simulation_events (id,scenario,kind,occurred_at,guide,slot_code,data)
                VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING RETURNING id
            """, (item.id, item.scenario, item.kind, item.occurred_at, item.guide, item.slot_code, Jsonb(item.data)))
            imported += bool(result)
        return {"imported": imported, "duplicates": len(body.events) - imported}


@router.get("/export/json")
def export_json(request: Request):
    with operation(request) as ops:
        return {
            "parameters": parameters(request, None), "layout": ops.store.layout(),
            "inventory": safe_inventory(ops), "departures": ops.store.trips(limit=1000, company_id=ops.store.tenant()["company_id"]),
            "events": ops.store.all("SELECT * FROM simulation_events ORDER BY occurred_at"),
            "operational_events": operational_events(ops),
            "operational_metrics": ops.store.metrics(),
        }


def operational_events(ops):
    return ops.store.all("""
        SELECT id,guide,kind,occurred_at,previous_state,next_state,previous_slot,slot_code
        FROM parcel_events ORDER BY occurred_at,id
    """)


@router.get("/export/csv")
def export_csv(request: Request, dataset: str = Query("inventory", pattern="^(inventory|events|positions|departures|movements)$")):
    with operation(request) as ops:
        if dataset == "inventory":
            rows = safe_inventory(ops)
        elif dataset == "events":
            rows = ops.store.all("SELECT * FROM simulation_events ORDER BY occurred_at")
        elif dataset == "positions":
            rows = ops.store.positions()
        elif dataset == "movements":
            rows = operational_events(ops)
        else:
            rows = ops.store.trips(limit=1000, company_id=ops.store.tenant()["company_id"])
        buffer = io.StringIO(newline="")
        if rows:
            csv_rows = csv.DictWriter(buffer, fieldnames=list(rows[0]))
            csv_rows.writeheader()
            for row in rows:
                csv_rows.writerow({
                    key: "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r"))
                    else value for key, value in row.items()
                })
        return Response(buffer.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{dataset}.csv"'})


@router.post("/reset-demo")
def reset_imports(request: Request, scenario: str = Query(pattern="^E[012]$")):
    with operation(request, write=True) as ops:
        ops.require_simulation()
        result = ops.store.one("""
            WITH removed AS (DELETE FROM simulation_events WHERE scenario=%s RETURNING id)
            SELECT count(*) AS deleted FROM removed
        """, (scenario,))
        return {"scope": "flexsim_imports", **result}
