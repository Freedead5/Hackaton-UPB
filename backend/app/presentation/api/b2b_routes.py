from datetime import date, timedelta
from hashlib import sha256

from fastapi import APIRouter, Depends, Request
from pydantic import AwareDatetime

from app.application.warehouse import OperationError
from app.domain.logistics import utcnow
from app.presentation.api.dependencies import operation
from app.presentation.api.operations_schemas import (
    BankExpansion, Contract, CorporateAccountCreate, HolidayCreate, OperatorCreate, SiteChange,
    SiteCompanyAccess, SiteCreate,
)
from app.security import operator, password_hasher, require

router = APIRouter(tags=["Empresas y sedes"])


@router.get("/corporate-accounts")
def corporate_accounts(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        company_id = ops.store.tenant()["company_id"]
        return ops.store.all("""
            SELECT code,name,active,locker_eligible FROM corporate_accounts
            WHERE company_id=%s ORDER BY name
        """, (company_id,))


@router.post("/corporate-accounts", status_code=201)
def add_corporate_account(body: CorporateAccountCreate, request: Request,
                          user=Depends(require())):
    with operation(request, user, write=True) as ops:
        company_id = ops.store.tenant()["company_id"]
        ops.store.insert("corporate_accounts", {
            "company_id": company_id, **body.model_dump(),
        }, key="code")
        return ops.store.one("""
            SELECT code,name,active,locker_eligible FROM corporate_accounts
            WHERE company_id=%s AND code=%s
        """, (company_id, body.code))


@router.get("/company/current")
def current_company(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        company_id = ops.store.tenant()["company_id"]
        return ops.store.one("SELECT * FROM companies WHERE id=%s", (company_id,))


@router.get("/sites")
def sites(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        ops.store.run("SELECT set_config('smartlocker.fixed_site','',true)")
        return ops.store.all("""
            SELECT w.*,c.name AS company_name
            FROM warehouses w JOIN companies c ON c.id=w.company_id
            ORDER BY w.label
        """)


@router.post("/sites", status_code=201)
def add_site(body: SiteCreate, request: Request, user=Depends(require())):
    with operation(request, user, write=True) as ops:
        tenant = ops.store.tenant()
        if not ops.store.one("SELECT id FROM companies WHERE id=%s AND active", (tenant["company_id"],)):
            raise OperationError("La empresa no está habilitada para crear nuevas sedes.", 403)
        if not ops.store.one("SELECT code FROM destinations WHERE code=%s", (body.city,)):
            raise OperationError("La ciudad no existe en el catálogo.", 422)
        key = ops.store.insert("warehouses", {**body.model_dump(), "company_id": tenant["company_id"]},
                               key="code")
        return ops.store.one("SELECT * FROM warehouses WHERE code=%s", (key,))


@router.get("/sites/{site_code}/availability")
def site_availability(
    site_code: str,
    request: Request,
    start_at: AwareDatetime | None = None,
    end_at: AwareDatetime | None = None,
    _=Depends(operator),
):
    now = utcnow()
    start = start_at or now
    end = end_at or start + timedelta(hours=24)
    if start < now - timedelta(seconds=5) or end <= start:
        raise OperationError("La franja debe ser futura y terminar después del inicio.", 422)
    with operation(request) as ops:
        site = ops.store.one("SELECT * FROM warehouses WHERE code=%s AND active", (site_code,))
        if not site:
            raise OperationError("La sede no existe, está inactiva o no pertenece a tu empresa.", 404)
        capacity = {
            size: ops.store.one(
                "SELECT smartlocker_site_capacity(%s,%s,%s,%s) AS available",
                (site_code, size, start, end),
            )["available"]
            for size in ("pequeno", "mediano", "grande")
        }
        return {
            "site_code": site_code, "site": site["label"], "site_type": site["site_type"],
            "timezone": site["timezone"], "opening_time": site["opening_time"],
            "closing_time": site["closing_time"],
            "sunday_opening_time": site["sunday_opening_time"],
            "sunday_closing_time": site["sunday_closing_time"],
            "holiday_opening_time": site["holiday_opening_time"],
            "holiday_closing_time": site["holiday_closing_time"],
            "pickup_window_hours": site["pickup_window_hours"],
            "start_at": start, "end_at": end, "available_by_size": capacity,
            "assisted_pickup_available": True,
            "no_capacity_reason": None if any(capacity.values()) else "sin_cupo_compatible_en_esa_franja",
        }


@router.patch("/sites/{site_code}")
def configure_site(site_code: str, body: SiteChange, request: Request, user=Depends(require())):
    with operation(request, user, write=True) as ops:
        tenant = ops.store.tenant()
        current = ops.store.one("SELECT * FROM warehouses WHERE code=%s", (site_code,))
        if not current:
            raise OperationError("No se encontró la sede.", 404)
        if current["company_id"] != tenant["company_id"] or user["role"] != "admin":
            raise OperationError("Solo el administrador de la empresa propietaria puede configurar la sede.", 403)
        return update_site(ops, current, body)


def update_site(ops, current, body):
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise OperationError("Indica al menos una configuración para actualizar.", 422)
    for prefix in ("", "sunday_", "holiday_"):
        opening = prefix + "opening_time"
        closing = prefix + "closing_time"
        if changes.get(opening, current[opening]) >= changes.get(closing, current[closing]):
            raise OperationError("La hora de cierre debe ser posterior a la apertura.", 422)
    if current["code"] == "BIMODAL" and changes.get("pickup_window_hours", 24) != 24:
        raise OperationError("La ventana de retiro del piloto es de 24 horas.", 422)
    ops.store.update("warehouses", "code", current["code"], changes)
    return ops.store.one("SELECT * FROM warehouses WHERE code=%s", (current["code"],))


@router.get("/sites/{site_code}/holidays")
def site_holidays(site_code: str, request: Request, _=Depends(operator)):
    with operation(request) as ops:
        if not ops.store.one("SELECT code FROM warehouses WHERE code=%s", (site_code,)):
            raise OperationError("No se encontró la sede.", 404)
        return ops.store.all(
            "SELECT site_code,holiday,label FROM warehouse_holidays WHERE site_code=%s ORDER BY holiday",
            (site_code,),
        )


@router.post("/sites/{site_code}/holidays", status_code=201)
def add_site_holiday(site_code: str, body: HolidayCreate, request: Request, user=Depends(require())):
    with operation(request, user, write=True) as ops:
        company_id = ops.store.tenant()["company_id"]
        site = ops.store.one("SELECT code,company_id FROM warehouses WHERE code=%s", (site_code,))
        if not site:
            raise OperationError("No se encontró la sede.", 404)
        if site["company_id"] != company_id or user["role"] != "admin":
            raise OperationError("Solo el administrador de la empresa propietaria puede configurar festivos.", 403)
        return ops.store.one("""
            INSERT INTO warehouse_holidays (site_code,holiday,label) VALUES (%s,%s,%s)
            ON CONFLICT (site_code,holiday) DO UPDATE SET label=excluded.label
            RETURNING site_code,holiday,label
        """, (site_code, body.holiday, body.label))


@router.delete("/sites/{site_code}/holidays/{holiday}")
def remove_site_holiday(site_code: str, holiday: date, request: Request, user=Depends(require())):
    with operation(request, user, write=True) as ops:
        company_id = ops.store.tenant()["company_id"]
        site = ops.store.one("SELECT code,company_id FROM warehouses WHERE code=%s", (site_code,))
        if not site:
            raise OperationError("No se encontró la sede.", 404)
        if site["company_id"] != company_id or user["role"] != "admin":
            raise OperationError("Solo el administrador de la empresa propietaria puede configurar festivos.", 403)
        ops.store.run(
            "DELETE FROM warehouse_holidays WHERE site_code=%s AND holiday=%s",
            (site_code, holiday),
        )
        return {"site_code": site_code, "holiday": holiday, "removed": True}


@router.get("/sites/{site_code}/access")
def site_access(site_code: str, request: Request, user=Depends(require())):
    with operation(request, user) as ops:
        company_id = ops.store.tenant()["company_id"]
        if not ops.store.one(
            "SELECT code FROM warehouses WHERE code=%s AND company_id=%s", (site_code, company_id)
        ):
            raise OperationError("Solo la empresa propietaria puede consultar los accesos.", 403)
        return ops.store.all("""
            SELECT c.id,c.name,a.site_code FROM site_company_access a
            JOIN companies c ON c.id=a.company_id WHERE a.site_code=%s ORDER BY c.name
        """, (site_code,))


@router.post("/sites/{site_code}/access", status_code=201)
def share_site(site_code: str, body: SiteCompanyAccess, request: Request, user=Depends(require())):
    with operation(request, user, write=True) as ops:
        company_id = ops.store.tenant()["company_id"]
        if not ops.store.one(
            "SELECT code FROM warehouses WHERE code=%s AND company_id=%s", (site_code, company_id)
        ):
            raise OperationError("Solo la empresa propietaria puede autorizar acceso a la sede.", 403)
        if not ops.store.one("SELECT id FROM companies WHERE id=%s AND active", (body.company_id,)):
            raise OperationError("No se encontró la empresa autorizada.", 404)
        ops.store.run("""
            INSERT INTO site_company_access (site_code,company_id) VALUES (%s,%s)
            ON CONFLICT DO NOTHING
        """, (site_code, body.company_id))
        return {"site_code": site_code, "company_id": body.company_id, "access": "shared"}


@router.post("/sites/{site_code}/banks/expand", status_code=201)
def expand_bank(site_code: str, body: BankExpansion, request: Request, user=Depends(require())):
    with operation(request, user, write=True) as ops:
        return create_bank_doors(ops, site_code, body)


def create_bank_doors(ops, site_code, body):
    site = ops.store.one("SELECT code FROM warehouses WHERE code=%s FOR UPDATE", (site_code,))
    if not site:
        raise OperationError("No se encontró la sede.", 404)
    existing = ops.store.one("SELECT warehouse_code FROM locker_modules WHERE code=%s", (body.module_code,))
    if existing and existing["warehouse_code"] != site_code:
        raise OperationError("El código del módulo ya pertenece a otra sede.", 409)
    ops.store.run("""
        INSERT INTO locker_modules (code,warehouse_code,label) VALUES (%s,%s,%s)
        ON CONFLICT (code) DO UPDATE SET label=excluded.label
    """, (body.module_code, site_code, body.label))
    prefix = site_code[:4].upper() + "-" + sha256(site_code.encode()).hexdigest()[:4].upper()
    row = ops.store.one("""
        SELECT COALESCE(max((regexp_match(code,'([0-9]+)$'))[1]::INTEGER),0) AS last
        FROM slots WHERE code LIKE %s
    """, (prefix + "-%",))
    next_number = row["last"] + 1
    created = []
    door_groups = (
        ("pequeno", body.small_doors, 50, 20, 60, 10),
        ("mediano", body.medium_doors, 50, 40, 60, 15),
        ("grande", body.large_doors, 50, 60, 60, 25),
    )
    for size, quantity, width, height, depth, weight in door_groups:
        for _ in range(quantity):
            code = f"{prefix}-{next_number:04d}"
            row_number = (next_number - 1) // 12 + 1
            column = (next_number - 1) % 12 + 1
            ops.store.insert("slots", {
                "code": code, "kind": "casillero", "warehouse_code": site_code,
                "module_code": body.module_code, "width": width, "height": height,
                "depth": depth, "weight": weight, "accepts_fragile": False,
                "size": size, "nominal_width": width, "nominal_height": height,
                "nominal_depth": depth, "opening_width": width - 2,
                "opening_height": height - 2, "opening_depth": depth - 2,
                "layout_row": row_number, "layout_column": column,
                "relative_width": width / 40, "relative_height": height / 20,
                "x": (column - 1) * width, "y": (row_number - 1) * 20,
            }, key="code")
            ops.store.insert("locker_state", {"slot_code": code}, key="slot_code")
            created.append(code)
            next_number += 1
    return {"site_code": site_code, "module_code": body.module_code, "created": created}


@router.get("/commercial/contracts")
def contracts(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        return ops.store.all("""
            SELECT c.*,w.label AS site_name FROM commercial_contracts c
            JOIN warehouses w ON w.code=c.site_code
            ORDER BY c.active_from DESC,c.id DESC
        """)


@router.post("/commercial/contracts", status_code=201)
def add_contract(body: Contract, request: Request, user=Depends(require())):
    with operation(request, user, write=True) as ops:
        tenant = ops.store.tenant()
        if body.company_id != tenant["company_id"]:
            raise OperationError("Solo puedes configurar el acuerdo de tu empresa.", 403)
        if not ops.store.one("SELECT id FROM companies WHERE id=%s AND active", (body.company_id,)):
            raise OperationError("No se encontró la empresa.", 404)
        site = ops.store.one("SELECT company_id FROM warehouses WHERE code=%s", (body.site_code,))
        if not site:
            raise OperationError("No se encontró la sede.", 404)
        if site["company_id"] != body.company_id and body.modality != "shared_monthly":
            raise OperationError("Una sede de otra empresa requiere un acuerdo compartido.", 422)
        values = body.model_dump()
        return ops.store.one("""
            INSERT INTO commercial_contracts
                (company_id,site_code,modality,contracted_capacity,monthly_fee,setup_fee,pickup_fee)
            VALUES (%(company_id)s,%(site_code)s,%(modality)s,%(contracted_capacity)s,
                %(monthly_fee)s,%(setup_fee)s,%(pickup_fee)s)
            ON CONFLICT (company_id,site_code,active_from) DO UPDATE SET
                modality=excluded.modality,contracted_capacity=excluded.contracted_capacity,
                monthly_fee=excluded.monthly_fee,setup_fee=excluded.setup_fee,pickup_fee=excluded.pickup_fee
            RETURNING *
        """, values)


@router.get("/operators")
def operators(request: Request, user=Depends(require())):
    with operation(request, user) as ops:
        company_id = ops.store.tenant()["company_id"]
        return ops.store.all("""
            SELECT id,username,name,role,company_id,site_code,enabled
            FROM operators WHERE company_id=%s ORDER BY name
        """, (company_id,))


@router.post("/operators", status_code=201)
def add_operator(body: OperatorCreate, request: Request, user=Depends(require())):
    with operation(request, user, write=True) as ops:
        tenant = ops.store.tenant()
        if not ops.store.one("""
            SELECT code FROM warehouses WHERE code=%s AND
              (company_id=%s OR EXISTS (
                  SELECT 1 FROM site_company_access a
                  WHERE a.site_code=warehouses.code AND a.company_id=%s
              ))
        """, (body.site_code, tenant["company_id"], tenant["company_id"])):
            raise OperationError("La sede indicada no pertenece a tu empresa.", 422)
        key = ops.store.insert("operators", {
            "username": body.username, "name": body.name, "role": body.role,
            "password_hash": password_hasher.hash(body.password),
            "company_id": tenant["company_id"], "site_code": body.site_code,
        })
        return ops.store.one("""
            SELECT id,username,name,role,company_id,site_code,enabled
            FROM operators WHERE id=%s
        """, (key,))


@router.get("/commercial/summary")
def commercial_summary(request: Request, _=Depends(operator)):
    with operation(request) as ops:
        tenant = ops.store.tenant()
        site_code = tenant["site_code"]
        stats = ops.store.one("""
            SELECT
                (SELECT count(*) FROM capacity_requests WHERE site_code=%s AND status <> 'cancelada') AS eligible_requests,
                (SELECT count(*) FROM capacity_requests WHERE site_code=%s AND confirmed_at IS NOT NULL) AS confirmed_reservations,
                (SELECT count(*) FROM capacity_requests WHERE site_code=%s AND status='sin_cupo') AS no_capacity_requests,
                (SELECT count(*) FROM capacity_requests WHERE site_code=%s AND expired_at IS NOT NULL) AS expired_reservations,
                (SELECT count(*) FROM pickup_completions WHERE site_code=%s) AS completed_pickups,
                (SELECT COALESCE(avg(EXTRACT(EPOCH FROM (p.picked_up_at-p.stored_at))/3600),0)
                   FROM parcels p WHERE p.site_code=%s AND p.picked_up_at IS NOT NULL) AS mean_stay_hours,
                (SELECT COALESCE(sum(monthly_fee),0) FROM commercial_contracts
                   WHERE site_code=%s AND
                     (active_until IS NULL OR active_until >= CURRENT_DATE)) AS monthly_fee,
                (SELECT COALESCE(sum(contracted_capacity),0) FROM commercial_contracts
                   WHERE site_code=%s AND
                     (active_until IS NULL OR active_until >= CURRENT_DATE)) AS contracted_capacity,
                (SELECT COALESCE(sum(pickup_fee),0) FROM pickup_completions
                   WHERE site_code=%s) AS pickup_fees_recorded
        """, (site_code,) * 9)
        total = ops.store.one("""
            SELECT count(*) AS total FROM slots
            WHERE warehouse_code=%s AND kind='casillero' AND enabled
        """, (site_code,))["total"]
        available = ops.store.one("""
            SELECT smartlocker_site_capacity(%s,'pequeno',%s,%s) AS available
        """, (site_code, utcnow(), utcnow() + timedelta(hours=24)))["available"]
        completed_today = ops.store.one("""
            SELECT count(*) AS count FROM pickup_completions
            WHERE site_code=%s AND (completed_at AT TIME ZONE 'America/La_Paz')::date=
                  (clock_timestamp() AT TIME ZONE 'America/La_Paz')::date
        """, (site_code,))["count"]
        return {
            "company_id": tenant["company_id"], **stats,
            "completed_pickups_today": completed_today,
            "locker_capacity": total, "occupied_lockers": total - available,
            "occupancy_rate": ((total - available) / total if total else 0),
            "door_control": "simulado" if request.app.state.simulated else "operacional",
        }
