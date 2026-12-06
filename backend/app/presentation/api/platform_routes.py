from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from app.application.warehouse import OperationError
from app.presentation.api.b2b_routes import create_bank_doors, update_site
from app.presentation.api.dependencies import operation
from app.presentation.api.operations_schemas import BankExpansion, Contract, Form, OperatorCreate, SiteChange, SiteCreate
from app.security import password_hasher, platform_admin

router = APIRouter(prefix="/platform", tags=["Plataforma SmartLocker"], dependencies=[Depends(platform_admin)])


class Company(Form):
    id: str = Field(min_length=2, max_length=60, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: str = Field(min_length=2, max_length=120)
    active: bool = True
    logo_path: str | None = Field(default=None, pattern=r"^/brand/operators/[a-z0-9-]+\.(svg|png|webp|jpg)$")


class CompanyOperator(OperatorCreate):
    company_id: str
    role: Literal["admin", "envios", "recepcion", "ventanilla"]


class PlatformContract(Contract):
    supply_model: Literal["venta", "alquiler"]
    subscription_reference: str | None = Field(default=None, max_length=150)
    maintenance_reference: str | None = Field(default=None, max_length=150)


def audit(ops, company, action, entity):
    ops.store.insert("platform_events", {
        "operator_id": ops.actor, "company_id": company, "action": action, "entity": str(entity),
    })


@router.get("/catalog")
def catalog(request: Request):
    with operation(request, global_admin=True) as ops:
        return {
            "companies": ops.store.all("SELECT id,name,active,logo_path FROM companies ORDER BY name"),
            "sites": ops.store.all("""SELECT code,label,company_id,active,opening_time,closing_time,
                sunday_opening_time,sunday_closing_time,holiday_opening_time,holiday_closing_time
                FROM warehouses ORDER BY label"""),
            "operators": ops.store.all("""SELECT id,username,name,role,company_id,site_code,enabled
                FROM operators WHERE company_id IS NOT NULL ORDER BY name"""),
            "modules": ops.store.all("SELECT code,warehouse_code,label FROM locker_modules ORDER BY code"),
            "contracts": ops.store.all("SELECT * FROM commercial_contracts ORDER BY id DESC"),
            "history": ops.store.all("""SELECT e.*,o.username FROM platform_events e
                JOIN operators o ON o.id=e.operator_id ORDER BY e.id DESC LIMIT 100"""),
        }


@router.post("/companies")
def save_company(body: Company, request: Request):
    if body.logo_path and body.logo_path.rsplit('/', 1)[1].rsplit('.', 1)[0] != body.id:
        raise OperationError("Nombra el archivo del logo con el identificador de la empresa.", 422)
    with operation(request, write=True, global_admin=True) as ops:
        company = ops.store.one("""
            INSERT INTO companies (id,name,active,logo_path,transport_modes)
            VALUES (%(id)s,%(name)s,%(active)s,%(logo_path)s,ARRAY['terrestre'])
            ON CONFLICT (id) DO UPDATE SET name=excluded.name,active=excluded.active,logo_path=excluded.logo_path
            RETURNING id,name,active,logo_path
        """, body.model_dump())
        audit(ops, body.id, "empresa_guardada", body.id)
        return company


@router.post("/companies/{company_id}/sites", status_code=201)
def add_site(company_id: str, body: SiteCreate, request: Request):
    with operation(request, write=True, global_admin=True) as ops:
        key = ops.store.insert("warehouses", {**body.model_dump(), "company_id": company_id}, key="code")
        audit(ops, company_id, "sede_creada", key)
        return {"code": key}


@router.patch("/sites/{site_code}")
def configure_site(site_code: str, body: SiteChange, request: Request):
    with operation(request, write=True, global_admin=True) as ops:
        current = ops.store.one("SELECT * FROM warehouses WHERE code=%s", (site_code,))
        if not current:
            raise OperationError("No se encontró la sede.", 404)
        result = update_site(ops, current, body)
        audit(ops, current["company_id"], "sede_actualizada", site_code)
        return result


@router.post("/operators", status_code=201)
def add_operator(body: CompanyOperator, request: Request):
    with operation(request, write=True, global_admin=True) as ops:
        if not ops.store.one("""SELECT code FROM warehouses w WHERE w.code=%s AND w.active AND
            (w.company_id=%s OR EXISTS (SELECT 1 FROM site_company_access a WHERE a.site_code=w.code AND a.company_id=%s))
        """, (body.site_code, body.company_id, body.company_id)):
            raise OperationError("Selecciona una sede autorizada para la empresa.", 422)
        key = ops.store.insert("operators", body.model_dump(exclude={"password"}) | {
            "password_hash": password_hasher.hash(body.password),
        })
        audit(ops, body.company_id, "usuario_creado", body.username)
        return {"id": key}


@router.patch("/operators/{operator_id}")
def enable_operator(operator_id: int, enabled: bool, request: Request):
    with operation(request, write=True, global_admin=True) as ops:
        user = ops.store.one("""UPDATE operators SET enabled=%s WHERE id=%s AND company_id IS NOT NULL
            RETURNING username,company_id""", (enabled, operator_id))
        if not user:
            raise OperationError("No se encontró el usuario B2B.", 404)
        audit(ops, user["company_id"], "usuario_habilitado" if enabled else "usuario_deshabilitado", user["username"])
        return {"id": operator_id, "enabled": enabled}


@router.post("/sites/{site_code}/modules", status_code=201)
def add_module(site_code: str, body: BankExpansion, request: Request):
    with operation(request, write=True, global_admin=True) as ops:
        site = ops.store.one("SELECT company_id FROM warehouses WHERE code=%s", (site_code,))
        if not site:
            raise OperationError("No se encontró la sede.", 404)
        result = create_bank_doors(ops, site_code, body)
        audit(ops, site["company_id"], "modulo_ampliado", body.module_code)
        return result


@router.post("/contracts", status_code=201)
def add_contract(body: PlatformContract, request: Request):
    with operation(request, write=True, global_admin=True) as ops:
        site = ops.store.one("SELECT company_id FROM warehouses WHERE code=%s", (body.site_code,))
        if not site:
            raise OperationError("No se encontró la sede.", 404)
        if site["company_id"] != body.company_id and body.modality != "shared_monthly":
            raise OperationError("Una sede de otra empresa requiere un acuerdo compartido.", 422)
        contract = ops.store.one("""
            INSERT INTO commercial_contracts (company_id,site_code,modality,contracted_capacity,monthly_fee,
                setup_fee,pickup_fee,supply_model,subscription_reference,maintenance_reference)
            VALUES (%(company_id)s,%(site_code)s,%(modality)s,%(contracted_capacity)s,%(monthly_fee)s,
                %(setup_fee)s,%(pickup_fee)s,%(supply_model)s,%(subscription_reference)s,%(maintenance_reference)s)
            ON CONFLICT (company_id,site_code,active_from) DO UPDATE SET modality=excluded.modality,
                contracted_capacity=excluded.contracted_capacity,monthly_fee=excluded.monthly_fee,
                setup_fee=excluded.setup_fee,pickup_fee=excluded.pickup_fee,supply_model=excluded.supply_model,
                subscription_reference=excluded.subscription_reference,maintenance_reference=excluded.maintenance_reference
            RETURNING id
        """, body.model_dump())
        audit(ops, body.company_id, "contrato_guardado", contract["id"])
        return contract
