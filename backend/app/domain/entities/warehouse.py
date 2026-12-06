from dataclasses import dataclass


@dataclass(frozen=True)
class Measurements:
    width_cm: float
    height_cm: float
    depth_cm: float
    weight_kg: float


@dataclass(frozen=True)
class Slot:
    code: str
    kind: str
    capacity: Measurements
    accepts_fragile: bool = False
    occupied: bool = False

    def fits(self, size: Measurements) -> bool:
        return (
            size.width_cm <= self.capacity.width_cm
            and size.height_cm <= self.capacity.height_cm
            and size.depth_cm <= self.capacity.depth_cm
            and size.weight_kg <= self.capacity.weight_kg
        )


@dataclass(frozen=True)
class Intake:
    guide: str
    bus_reference: str
    size: Measurements
    prepaid: bool
    single_piece: bool
    authorized: bool
    fragile: bool
    requires_review: bool

    @property
    def eligible_for_locker(self) -> bool:
        return self.prepaid and self.single_piece and self.authorized and not self.fragile


def choose_slot(intake: Intake, available_slots: list[Slot]) -> Slot | None:
    compatible = [
        slot for slot in available_slots
        if not slot.occupied and slot.fits(intake.size)
        and (not intake.fragile or slot.accepts_fragile)
    ]
    if intake.eligible_for_locker:
        locker = next((slot for slot in compatible if slot.kind == "casillero"), None)
        if locker is not None:
            return locker
    return next((slot for slot in compatible if slot.kind == "rack"), None)
