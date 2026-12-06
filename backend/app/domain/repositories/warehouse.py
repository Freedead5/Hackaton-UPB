from typing import Protocol, TypedDict

from app.domain.entities.warehouse import Intake, Slot


class ParcelRecord(TypedDict):
    guide: str
    bus_reference: str
    status: str
    slot_code: str | None
    slot_kind: str | None


class PickupCredential(TypedDict):
    digest: str
    expires_at: int
    failed_attempts: int


class RackPosition(TypedDict):
    code: str
    level: int
    max_weight_kg: float
    accepts_fragile: bool
    guide: str | None
    status: str | None


class RackRecord(TypedDict):
    code: str
    label: str
    positions: list[RackPosition]


class Warehouse(Protocol):
    def racks(self) -> list[RackRecord]: ...
    def slots(self) -> list[Slot]: ...
    def parcel(self, guide: str) -> ParcelRecord | None: ...
    def parcels(self) -> list[ParcelRecord]: ...
    def add_parcel(self, intake: Intake, status: str, slot: Slot | None) -> None: ...
    def change_status(self, guide: str, status: str) -> None: ...
    def add_event(self, guide: str, kind: str, slot_code: str | None) -> None: ...
    def events(self, guide: str) -> list[dict]: ...
    def add_pin(self, guide: str, digest: str, expires_at: int) -> None: ...
    def pin(self, guide: str) -> PickupCredential | None: ...
    def increment_failed_attempts(self, guide: str) -> None: ...
    def remove_pin(self, guide: str) -> None: ...
