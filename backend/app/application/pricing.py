from decimal import Decimal, ROUND_CEILING

from app.application.warehouse import OperationError
from app.domain.logistics import BOLIVIA, locker_compatible, utcnow


def calculate_quote(store, data):
    if data["transport_mode"] != "terrestre":
        raise OperationError("El alcance operativo actual es únicamente terrestre.", 422)
    cities = {city["code"]: city for city in store.destinations()}
    origin, destination = data["origin"], data["destination"]
    if origin == destination or origin not in cities or destination not in cities:
        raise OperationError("Elige un origen y un destino distintos del catálogo.", 422)

    mode = data["transport_mode"]
    today = utcnow().astimezone(BOLIVIA).date()
    company_id = store.tenant()["company_id"]
    if not store.one("SELECT id FROM companies WHERE id=%s AND active", (company_id,)):
        raise OperationError("La empresa no está habilitada para cotizar nuevas guías.", 403)
    tariff = store.one(
        """SELECT * FROM demo_tariffs
           WHERE company_id=%s AND mode=%s AND valid_from <= %s
             AND (valid_until IS NULL OR valid_until >= %s)""",
        (company_id, mode, today, today),
    )
    if tariff is None:
        raise OperationError("No hay una tarifa vigente para esta modalidad.", 422)

    weight = Decimal(str(data["weight_kg"]))
    volume = (Decimal(str(data["width_cm"])) * Decimal(str(data["height_cm"]))
              * Decimal(str(data["depth_cm"])))
    parcel = {
        "width": data["width_cm"], "height": data["height_cm"],
        "depth": data["depth_cm"], "weight": weight,
        "can_rotate": data.get("can_rotate", False),
    }
    service_type = ("carga" if data.get("service_type") == "carga" or data.get("is_moving")
                    or weight >= 30 or not locker_compatible(parcel) else "encomienda")
    divisor = tariff["dimensional_divisor"]
    volumetric = volume / divisor if divisor else None
    billable = max(weight, volumetric or weight).quantize(Decimal("0.1"), rounding=ROUND_CEILING)
    total = max(tariff["minimum"], tariff["base_amount"] + billable * tariff["per_kg"])
    return {
        "origin": origin,
        "destination": destination,
        "transport_mode": mode,
        "service_type": service_type,
        "is_moving": data.get("is_moving", False),
        "operator": tariff["operator"],
        "currency": "BOB",
        "source": "Tarifa de demo",
        "weight_kg": str(weight),
        "volumetric_kg": str(volumetric.quantize(Decimal("0.01"))) if volumetric else None,
        "billable_kg": str(billable),
        "base_amount": str(tariff["base_amount"]),
        "per_kg": str(tariff["per_kg"]),
        "minimum": str(tariff["minimum"]),
        "total": str(total.quantize(Decimal("0.01"))),
        "valid_from": tariff["valid_from"].isoformat(),
        "valid_until": tariff["valid_until"].isoformat() if tariff["valid_until"] else None,
    }
