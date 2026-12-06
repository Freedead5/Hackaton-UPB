from datetime import date, timedelta

import pytest

from app.domain.logistics import (
    classify, format_guide, locker_compatible, recommend_position, suitable_departures, utcnow,
)


def parcel(**changes):
    width = changes.get("width", 29)
    height = changes.get("height", 16)
    depth = changes.get("depth", 18)
    return {
        "width": width, "height": height, "depth": depth, "weight": 2.4,
        "volume_cm3": width * height * depth,
        "pieces": 1, "authorized": True, "fragile": False, "special_conditions": False,
        "requires_review": False, "can_rotate": False, "mode": "prepago", "balance": 0,
        "origin": "LPZ", "destination": "SCZ", "size": "pequeno",
        "service_type": "encomienda", "is_moving": False, **changes,
    }


def slot(code, kind="rack", **changes):
    return {"code": code, "kind": kind, "state": "disponible", "city": "SCZ", "size": "pequeno",
            "width": 50, "height": 20, "depth": 60, "opening_width": 48, "opening_height": 18,
            "opening_depth": 58, "weight": 10, "accepts_fragile": False, "level": 3,
            "x": 0, "y": 0, **changes}


def test_guide_format():
    assert format_guide("LPZ", date(2026, 12, 5), 1) == "LPZ-261205-0001"


@pytest.mark.parametrize(("dimensions", "weight", "expected"), [
    ((48, 18, 58), 10, "pequeno"),
    ((48, 38, 58), 15, "mediano"),
    ((48, 58, 58), 25, "grande"),
])
def test_classification_and_locker_limits(dimensions, weight, expected):
    candidate = parcel(width=dimensions[0], height=dimensions[1], depth=dimensions[2], weight=weight)
    assert classify(candidate) == expected
    assert locker_compatible(candidate)


@pytest.mark.parametrize("candidate", [
    parcel(width=49, height=18, depth=58),
    parcel(width=48, height=58, depth=58, weight=25.1),
])
def test_locker_rejects_packages_outside_inner_clearance(candidate):
    assert not locker_compatible(candidate)


def test_orientation_opening_weight_enabled_and_destination():
    positions = [
        slot("BLOCKED", state="inhabilitada"), slot("OCCUPIED", state="ocupada"),
        slot("RESERVED", state="reservada"), slot("OTHER", city="LPZ"),
        slot("LIGHT", weight=1), slot("SMALL_OPENING", opening_height=10), slot("FIT"),
    ]
    assert recommend_position(parcel(width=50, height=16, depth=18), positions)["recommended"] is None
    result = recommend_position(parcel(width=50, height=16, depth=18, can_rotate=True), positions)
    assert result["recommended"]["code"] == "FIT"
    assert result["recommended"]["orientation"][2] == 50
    assert len(result["rejected"]) == 6


def test_best_fit_locker_then_smallest_and_rack_for_payable():
    options = [slot("R1"), slot("C-LARGE", "casillero", size="mediano", height=40,
                              opening_height=38, weight=15),
               slot("C-SMALL", "casillero")]
    assert recommend_position(parcel(), options)["recommended"]["code"] == "C-SMALL"
    assert recommend_position(parcel(mode="por_pagar", balance=45), options)["recommended"]["code"] == "R1"
    assert recommend_position(parcel(fragile=True), options)["recommended"] is None


def test_next_departure_excludes_near_full_disabled_and_other_route():
    now = utcnow()
    standard = {
        "enabled": True, "status": "programada", "origin": "LPZ", "destination": "SCZ",
        "weight_used": 0, "volume_used": 0, "max_weight_kg": 20, "max_volume_cm3": 50000,
        "parcel_count": 0, "parcel_limit": 10,
    }
    options = [
        dict(standard, id=1, scheduled_at=now + timedelta(minutes=9)),
        dict(standard, id=2, scheduled_at=now + timedelta(minutes=20), weight_used=19),
        dict(standard, id=3, scheduled_at=now + timedelta(minutes=21), volume_used=49900),
        dict(standard, id=4, scheduled_at=now + timedelta(minutes=24), enabled=False),
        dict(standard, id=5, scheduled_at=now + timedelta(minutes=25), destination="ORU"),
        dict(standard, id=6, scheduled_at=now + timedelta(minutes=26)),
        dict(standard, id=7, scheduled_at=now + timedelta(minutes=32)),
    ]
    assert [trip["id"] for trip in suitable_departures(options, parcel(), now + timedelta(minutes=15))] == [6, 7]
