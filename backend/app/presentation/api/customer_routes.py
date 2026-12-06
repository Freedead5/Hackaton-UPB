import hmac

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import Field

from app.application.pickup_visits import PickupVisits
from app.application.warehouse import OperationError
from app.presentation.api.dependencies import operation
from app.presentation.api.operations_schemas import Login
from app.presentation.api.pickup_visit_routes import ClientAccess
from app.security import bearer, operator, password_hasher, token_for, token_subject, valid_password

router = APIRouter(tags=["Portal de clientes"])
ISSUER = "smartlocker-customer"


class Register(ClientAccess):
    username: str = Field(min_length=3, max_length=60, pattern=r"^[a-z0-9._-]+$")
    password: str = Field(min_length=12, max_length=256)


def customer(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    account = token_subject(request, credentials, ISSUER)
    with operation(request) as ops:
        if not ops.store.one("SELECT id FROM customer_accounts WHERE id=%s AND enabled", (account,)):
            raise OperationError("La cuenta no está habilitada.", 401)
    return account


def limit(ops, request):
    address = request.client.host if request.client else "local"
    return ops.meter("customer-account:" + address)


def verify_ownership(ops, request, body):
    guide = body.guide.upper()
    visits = PickupVisits(ops.store, request.app.state.secret)
    if (hmac.compare_digest(visits.ownership_code(guide), body.code.upper())
            and ops.store.one("SELECT guide FROM parcels WHERE guide=%s", (guide,))):
        return guide
    if visits.authorize(guide, body.code) or visits.authorize_locker(guide, body.code):
        return guide
    return None


def proof_error():
    return JSONResponse({"detail": "Verifica la guía y el código privado entregado por la empresa."}, status_code=403)


def credentials(account, request, response):
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": token_for({"id": account}, request.app.state.secret, ISSUER)}


@router.post("/shipments/{guide}/customer-proof")
def issue_proof(guide: str, request: Request, response: Response, _=Depends(operator)):
    with operation(request, write=True) as ops:
        parcel = ops.get(guide.upper())
        ops.store.event(parcel["guide"], "codigo_titularidad_consultado", ops.actor)
        response.headers["Cache-Control"] = "no-store"
        return {"guide": parcel["guide"], "code": PickupVisits(ops.store, request.app.state.secret).ownership_code(parcel["guide"])}


@router.post("/customer/account/register", status_code=201)
def register(body: Register, request: Request, response: Response):
    with operation(request, write=True, public_access=True) as ops:
        if not limit(ops, request):
            return JSONResponse({"detail": "Intenta de nuevo en un minuto."}, status_code=429)
        guide = verify_ownership(ops, request, body)
        if not guide:
            return proof_error()
        account = ops.store.insert("customer_accounts", {"username": body.username, "password_hash": password_hasher.hash(body.password)})
        ops.store.run("INSERT INTO customer_shipments (account_id,guide) VALUES (%s,%s)", (account, guide))
        return credentials(account, request, response)


@router.post("/customer/account/login")
def login(body: Login, request: Request, response: Response):
    with operation(request, write=True) as ops:
        if not limit(ops, request):
            return JSONResponse({"detail": "Intenta de nuevo en un minuto."}, status_code=429)
        user = ops.store.one("SELECT id,password_hash FROM customer_accounts WHERE username=%s AND enabled", (body.username.lower(),))
        if not user or not valid_password(user["password_hash"], body.password):
            return JSONResponse({"detail": "Usuario o contraseña incorrectos."}, status_code=401)
        return credentials(user["id"], request, response)


@router.post("/customer/account/shipments", status_code=201)
def link_shipment(body: ClientAccess, request: Request, account=Depends(customer)):
    with operation(request, write=True, public_access=True) as ops:
        if not limit(ops, request):
            return JSONResponse({"detail": "Intenta de nuevo en un minuto."}, status_code=429)
        guide = verify_ownership(ops, request, body)
        if not guide:
            return proof_error()
        ops.store.run("""INSERT INTO customer_shipments (account_id,guide) VALUES (%s,%s)
            ON CONFLICT (account_id,guide) DO NOTHING""", (account, guide))
        return {"guide": guide}


@router.get("/customer/account/shipments")
def shipments(request: Request, response: Response, account=Depends(customer)):
    response.headers["Cache-Control"] = "no-store"
    with operation(request, public_access=True) as ops:
        return ops.store.all("""SELECT p.guide,p.status,p.origin,p.destination,p.site_code,w.label AS site_name,
            c.name AS company_name,s.kind AS slot_kind,COALESCE(l.scheduled_at,v.scheduled_at) AS scheduled_at,
            l.expires_at,v.arrived_at,l.status AS appointment_status
            FROM customer_shipments own JOIN parcels p USING (guide) JOIN companies c ON c.id=p.company_id
            LEFT JOIN warehouses w ON w.code=p.site_code LEFT JOIN slots s ON s.code=p.slot_code
            LEFT JOIN locker_appointments l ON l.guide=p.guide LEFT JOIN pickup_visits v ON v.guide=p.guide
            WHERE own.account_id=%s ORDER BY p.registered_at DESC""", (account,))


def owned_guide(ops, account, guide):
    if not ops.store.one("SELECT 1 FROM customer_shipments WHERE account_id=%s AND guide=%s", (account, guide)):
        raise OperationError("No se encontró esta encomienda en tu cuenta.", 404)


@router.get("/customer/account/shipments/{guide}/history")
def history(guide: str, request: Request, response: Response, account=Depends(customer)):
    response.headers["Cache-Control"] = "no-store"
    with operation(request, public_access=True) as ops:
        owned_guide(ops, account, guide)
        return ops.store.all("""SELECT id,kind,next_state,occurred_at FROM parcel_events WHERE guide=%s
            AND (next_state IS NOT NULL OR kind IN ('cita_casillero_programada','cita_casillero_vencida',
                'cita_retiro_programada','llegada_destinatario','retiro_confirmado')) ORDER BY id DESC""", (guide,))


@router.post("/customer/account/shipments/{guide}/pickup-access")
def pickup_access(guide: str, request: Request, response: Response, account=Depends(customer)):
    response.headers["Cache-Control"] = "no-store"
    with operation(request, public_access=True) as ops:
        owned_guide(ops, account, guide)
        visits = PickupVisits(ops.store, request.app.state.secret)
        if visits.active_locker_parcel(guide):
            return {"guide": guide, "code": visits.locker_access_code(guide), "kind": "casillero"}
        if visits.active_parcel(guide):
            return {"guide": guide, "code": visits.access_code(guide), "kind": "rack"}
        raise OperationError("La encomienda todavía no está disponible para programar el retiro.", 409)
