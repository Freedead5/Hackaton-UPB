from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

Money = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
Dimension = Annotated[float, Field(gt=0, le=5000)]
Weight = Annotated[float, Field(gt=0)]
Code = Annotated[str, Field(pattern=r"^[A-Z0-9-]{1,20}$")]
Guide = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")]
Method = Literal["efectivo", "transferencia", "tarjeta_simulada"]
Channel = Literal["sms", "whatsapp", "email"]


class Form(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid", allow_inf_nan=False)


class Login(Form):
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=256)


class Person(Form):
    full_name: str = Field(min_length=2, max_length=120)
    identity_number: str = Field(pattern=r"^[\w -]{2,32}$")
    complement: str = Field(default="", max_length=12)
    phone: str = Field(pattern=r"^\+?[0-9 ()-]{7,20}$")
    email: str | None = Field(default=None, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=120)

    @field_validator("identity_number", "complement")
    @classmethod
    def normalize(cls, value):
        return value.upper()


TransportMode = Literal["terrestre", "aereo"]


class TransportRequest(Form):
    transport_mode: TransportMode = "terrestre"
    carrier_company_id: str | None = Field(default=None, min_length=2, max_length=60)
    origin: Code
    destination: Code
    width_cm: Dimension
    height_cm: Dimension
    depth_cm: Dimension
    weight_kg: Weight
    service_type: Literal["encomienda", "carga"] = "encomienda"
    is_moving: bool = False
    can_rotate: bool = False


class Shipment(TransportRequest):
    sender: Person
    recipient: Person
    pieces: int = Field(default=1, ge=1, le=100)
    service_type: Literal["encomienda", "carga"] = "encomienda"
    is_moving: bool = False
    carrier_reference: str | None = Field(default=None, max_length=100)
    corporate_account_code: str | None = Field(default=None, min_length=2, max_length=40)
    description: str = Field(min_length=1, max_length=500)
    fragile: bool = False
    special_conditions: bool = False
    authorized: bool = False
    can_rotate: bool = False
    mode: Literal["prepago", "por_pagar", "cuenta_corporativa"]
    amount: Money | None = None
    expected_quote: Money | None = None
    confirm_payment: bool = False
    payment_method: Method = "efectivo"
    departure_id: int | None = Field(default=None, gt=0)
    observations: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_payment(self):
        if self.amount is not None and self.expected_quote is not None:
            raise ValueError("Elige cotización automática o importe manual.")
        if self.mode == "por_pagar" and self.confirm_payment:
            raise ValueError("La modalidad por pagar se cobra al retirar.")
        if self.mode == "cuenta_corporativa" and not self.corporate_account_code:
            raise ValueError("Selecciona una cuenta corporativa activa.")
        if self.mode != "cuenta_corporativa" and self.corporate_account_code:
            raise ValueError("La cuenta corporativa solo aplica a esa modalidad de pago.")
        return self


class ShipmentChange(Form):
    departure_id: int | None = Field(default=None, gt=0)
    recipient_id: int | None = Field(default=None, gt=0)
    reassign_bus: bool = False
    cancel: bool = False
    observations: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, min_length=1, max_length=500)
    width: Dimension | None = None
    height: Dimension | None = None
    depth: Dimension | None = None
    weight: Weight | None = None
    service_type: Literal["encomienda", "carga"] | None = None
    is_moving: bool | None = None
    pieces: int | None = Field(default=None, ge=1, le=100)
    fragile: bool | None = None
    special_conditions: bool | None = None
    authorized: bool | None = None
    can_rotate: bool | None = None


class Bus(Form):
    transport_mode: TransportMode = "terrestre"
    code: Code
    plate: Code
    max_weight_kg: Weight
    max_volume_cm3: float = Field(gt=0, le=1_000_000_000)
    enabled: bool = True
    notes: str | None = Field(default=None, max_length=300)
    website_url: str | None = Field(default=None, pattern=r"^https://[^\s]+$", max_length=300)


class BusChange(Form):
    enabled: bool | None = None
    max_weight_kg: Weight | None = None
    plate: Code | None = None
    max_volume_cm3: float | None = Field(default=None, gt=0, le=1_000_000_000)
    notes: str | None = Field(default=None, max_length=300)


class Departure(Form):
    bus_id: int = Field(gt=0)
    origin: Code
    destination: Code
    scheduled_at: AwareDatetime
    estimated_arrival_at: AwareDatetime
    parcel_limit: int = Field(default=40, gt=0, le=1000)
    source_url: str | None = Field(default=None, pattern=r"^https://[^\s]+$", max_length=300)
    external_reference: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def validate_route(self):
        if self.origin == self.destination or self.estimated_arrival_at <= self.scheduled_at:
            raise ValueError("La ruta debe conectar dos ciudades y llegar después de la salida.")
        return self


class DepartureChange(Form):
    scheduled_at: AwareDatetime
    estimated_arrival_at: AwareDatetime
    parcel_limit: int = Field(gt=0, le=1000)

    @model_validator(mode="after")
    def validate_times(self):
        if self.estimated_arrival_at <= self.scheduled_at:
            raise ValueError("La llegada debe ser posterior a la salida.")
        return self


class ImportedDeparture(Form):
    transport_mode: TransportMode
    vehicle_code: Code
    external_reference: str = Field(min_length=1, max_length=100)
    origin: Code
    destination: Code
    scheduled_at: AwareDatetime
    estimated_arrival_at: AwareDatetime
    plate: Code | None = None
    max_weight_kg: Weight | None = None
    max_volume_cm3: float | None = Field(default=None, gt=0, le=1_000_000_000)
    parcel_limit: int | None = Field(default=None, gt=0, le=1000)

    @model_validator(mode="after")
    def valid_schedule(self):
        if self.origin == self.destination or self.estimated_arrival_at <= self.scheduled_at:
            raise ValueError("La ruta debe conectar dos ciudades y llegar después de la salida.")
        if (self.max_weight_kg is None) != (self.max_volume_cm3 is None):
            raise ValueError("Confirma el peso y volumen máximo juntos o déjalos pendientes.")
        return self


class ScheduleImport(Form):
    carrier_company_id: str = Field(min_length=2, max_length=60)
    source_url: str = Field(pattern=r"^https://[^\s]+$", max_length=300)
    source_updated_at: AwareDatetime
    authorization_reference: str = Field(min_length=3, max_length=120)
    departures: list[ImportedDeparture] = Field(min_length=1, max_length=1000)


class CorporateAccountCreate(Form):
    code: str = Field(pattern=r"^[A-Z0-9-]{2,40}$")
    name: str = Field(min_length=2, max_length=120)
    locker_eligible: bool = False


class ParcelRef(Form):
    guide: Guide


class LockerAppointmentAccess(ParcelRef):
    code: str = Field(pattern=r"^[A-Fa-f0-9]{32}$")


class LockerAppointmentRequest(LockerAppointmentAccess):
    scheduled_at: AwareDatetime


class Scan(Form):
    value: str = Field(min_length=1, max_length=100)


class Verification(ParcelRef):
    width: Dimension | None = None
    height: Dimension | None = None
    depth: Dimension | None = None
    weight: Dimension | None = None
    fragile: bool | None = None
    special_conditions: bool | None = None
    can_rotate: bool | None = None
    authorized: bool | None = None
    requires_review: bool = False
    damaged: bool = False
    observations: str | None = Field(default=None, max_length=500)


class Reservation(ParcelRef):
    code: Code | None = None


class Deposit(ParcelRef):
    reason: str | None = Field(default=None, max_length=300)
    locker_pickup_at: AwareDatetime | None = None
    present: bool
    closed: bool


class Reassign(ParcelRef):
    reason: str | None = Field(default=None, max_length=300)
    code: Code
    confirmed: bool = False


class VisitFailure(ParcelRef):
    reason: Literal["pieza_no_disponible", "sin_localizar", "pago_pendiente", "falla_puerta", "otro"]
    notes: str | None = Field(default=None, max_length=300)


class WarehouseIncident(ParcelRef):
    reason: Literal["falla_puerta", "discrepancia_ubicacion", "otro"]
    notes: str = Field(min_length=3, max_length=300)


class LocationCount(Form):
    code: Code
    observed_guide: Code | None = None


class ExistingRack(Form):
    code: Annotated[str, Field(pattern=r"^[A-Z0-9-]{1,12}$")]
    site_code: Code
    label: str = Field(min_length=2, max_length=120)
    levels: int = Field(ge=1, le=9)
    positions_per_level: int = Field(ge=1, le=20)
    width: int = Field(gt=0, le=300)
    height: int = Field(gt=0, le=300)
    depth: int = Field(gt=0, le=300)
    weight: Weight
    accepts_fragile: bool = False


class Release(ParcelRef):
    empty: bool


class SlotChange(Form):
    enabled: bool | None = None
    width: Dimension | None = None
    height: Dimension | None = None
    depth: Dimension | None = None
    weight: Dimension | None = None
    opening_width: Dimension | None = None
    opening_height: Dimension | None = None
    accepts_fragile: bool | None = None


class LockerEvent(Form):
    event: Literal["fallo_siguiente", "retirar_paquete", "cerrar"]


class QRCredential(Form):
    token: str = Field(min_length=1, max_length=120)


class PickupConfirmation(QRCredential):
    removed: bool
    closed: bool


class Assisted(ParcelRef):
    identity_number: str = Field(min_length=2, max_length=32)
    complement: str = Field(default="", max_length=12)
    confirmed: bool


class Payment(ParcelRef):
    amount: Money
    method: Method
    request_id: UUID


class Notice(Form):
    channel: Channel = "sms"


class ParcelNotice(Notice, ParcelRef):
    pass


class SimulationEvent(Form):
    id: UUID
    scenario: Literal["E0", "E1", "E2"]
    kind: Literal["llegada_bus","descarga","recepcion","clasificacion","almacenamiento",
                  "llegada_destinatario","inicio_atencion","fin_atencion","retiro","liberacion"]
    occurred_at: AwareDatetime
    guide: Guide | None = None
    slot_code: Code | None = None
    data: dict = Field(default_factory=dict)


class SimulationBatch(Form):
    events: list[SimulationEvent] = Field(min_length=1, max_length=1000)


class Trace(Form):
    guide: str
    status: str
    origin: str | None
    destination: str | None
    registered_at: datetime
    departed_at: datetime | None
    arrived_at: datetime | None
    available_at: datetime | None
    picked_up_at: datetime | None


class SiteChange(Form):
    label: str | None = Field(default=None, min_length=2, max_length=120)
    opening_time: time | None = None
    closing_time: time | None = None
    sunday_opening_time: time | None = None
    sunday_closing_time: time | None = None
    holiday_opening_time: time | None = None
    holiday_closing_time: time | None = None
    pickup_window_hours: int | None = Field(default=None, ge=1, le=168)
    website_url: str | None = Field(default=None, pattern=r"^https://[^\s]+$", max_length=300)
    active: bool | None = None


class HolidayCreate(Form):
    holiday: date
    label: str = Field(min_length=2, max_length=120)


class SiteCreate(Form):
    code: Code
    label: str = Field(min_length=2, max_length=120)
    city: Code
    site_type: Literal["terminal", "airport", "other"] = "terminal"
    opening_time: time = time(7)
    closing_time: time = time(20)
    sunday_opening_time: time = time(7)
    sunday_closing_time: time = time(16)
    holiday_opening_time: time = time(7)
    holiday_closing_time: time = time(16)
    pickup_window_hours: int = Field(default=24, ge=1, le=168)
    website_url: str | None = Field(default=None, pattern=r"^https://[^\s]+$", max_length=300)

    @model_validator(mode="after")
    def valid_hours(self):
        for opening, closing in (
            (self.opening_time, self.closing_time),
            (self.sunday_opening_time, self.sunday_closing_time),
            (self.holiday_opening_time, self.holiday_closing_time),
        ):
            if opening >= closing:
                raise ValueError("La hora de cierre debe ser posterior a la apertura.")
        return self


class SiteCompanyAccess(Form):
    company_id: str = Field(min_length=2, max_length=60)


class OperatorCreate(Form):
    username: str = Field(min_length=3, max_length=60, pattern=r"^[a-z0-9._-]+$")
    name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=12, max_length=256)
    role: Literal["envios", "recepcion", "ventanilla"]
    site_code: Code


class BankExpansion(Form):
    module_code: Code
    label: str = Field(min_length=2, max_length=120)
    small_doors: int = Field(default=0, ge=0, le=100)
    medium_doors: int = Field(default=0, ge=0, le=100)
    large_doors: int = Field(default=0, ge=0, le=100)

    @model_validator(mode="after")
    def require_doors(self):
        if self.small_doors + self.medium_doors + self.large_doors == 0:
            raise ValueError("Configura al menos una puerta.")
        return self


class Contract(Form):
    company_id: str = Field(min_length=2, max_length=60)
    site_code: Code
    modality: Literal["dedicated_monthly", "shared_monthly"]
    contracted_capacity: int = Field(gt=0, le=10000)
    monthly_fee: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    setup_fee: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    pickup_fee: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
