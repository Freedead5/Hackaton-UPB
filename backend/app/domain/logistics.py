from datetime import datetime, timezone
from itertools import permutations
from zoneinfo import ZoneInfo

BOLIVIA = ZoneInfo("America/La_Paz")
SIZES = {"pequeno": 0, "mediano": 1, "grande": 2}
SENDABLE = {"programada", "en_carga"}
TRANSITIONS = {
    "registrada": {"pendiente_transporte", "asignada_bus"},
    "pendiente_transporte": {"asignada_bus", "cancelada"},
    "asignada_bus": {"asignada_bus", "pendiente_transporte", "en_carga", "en_transito", "cancelada"},
    "en_carga": {"en_transito", "cancelada"},
    "en_transito": {"recibida_destino"},
    "recibida_destino": {"revision", "espera_espacio", "pendiente_deposito"},
    "revision": {"recibida_destino", "cancelada"},
    "espera_espacio": {"pendiente_deposito", "revision", "cancelada"},
    "pendiente_deposito": {"pendiente_deposito", "almacenada_rack", "almacenada_casillero", "espera_espacio", "cancelada"},
    "almacenada_rack": {"disponible"},
    "almacenada_casillero": {"disponible"},
    "disponible": {"disponible", "retiro_en_proceso", "entregada"},
    "retiro_en_proceso": {"disponible", "entregada"},
}


def utcnow():
    return datetime.now(timezone.utc)


def format_guide(destination, local_day, sequence):
    return f"{destination}-{local_day:%y%m%d}-{sequence:04d}"


def orientations(parcel):
    dimensions = (parcel["width"], parcel["height"], parcel["depth"])
    return sorted(set(permutations(dimensions))) if parcel["can_rotate"] else [dimensions]


LOCKER_LIMITS = {
    "pequeno": (48, 18, 58, 10),
    "mediano": (48, 38, 58, 15),
    "grande": (48, 58, 58, 25),
}


def locker_compatible(parcel):
    return any(
        parcel["weight"] <= weight and any(
            all(value <= limit for value, limit in zip(axes, dimensions))
            for axes in orientations(parcel)
        )
        for dimensions, weight in ((limits[:3], limits[3]) for limits in LOCKER_LIMITS.values())
    )


def classify(parcel):
    for label, limits in LOCKER_LIMITS.items():
        if any(all(value <= limit for value, limit in zip(axes, limits[:3]))
               for axes in orientations(parcel)):
            return label
    return "grande"


def eligible(parcel):
    payment_authorized = (
        (parcel["mode"] == "prepago" and parcel["balance"] == 0)
        or (parcel["mode"] == "cuenta_corporativa" and parcel.get("corporate_account_eligible", False))
    )
    return (
        payment_authorized and locker_compatible(parcel)
        and parcel.get("service_type", "encomienda") == "encomienda"
        and not parcel.get("is_moving", False) and parcel["pieces"] == 1
        and parcel["authorized"] and not any(parcel[key] for key in (
            "fragile", "special_conditions", "requires_review",
        ))
    )


def recommend_position(parcel, positions):
    choices, rejected = [], []
    for slot in positions:
        reason = None
        axes = None
        if slot["city"] != parcel["destination"]:
            reason = "Fuera del almacén de destino"
        elif slot["state"] != "disponible":
            reason = slot["state"]
        elif slot["kind"] == "casillero" and not eligible(parcel):
            reason = "Requiere entrega asistida"
        elif parcel["fragile"] and not slot["accepts_fragile"]:
            reason = "Posición sin protección para frágiles"
        elif parcel["weight"] > slot["weight"]:
            reason = "Supera el límite de peso"
        else:
            usable_width = min(slot["width"], float(slot["opening_width"]))
            usable_height = min(slot["height"], float(slot["opening_height"]))
            usable_depth = min(slot["depth"], float(slot.get("opening_depth", slot["depth"])))
            axes = next((axes for axes in orientations(parcel)
                         if axes[0] <= usable_width and axes[1] <= usable_height
                         and axes[2] <= usable_depth), None)
            if axes is None:
                reason = "Las dimensiones o la abertura resultan insuficientes"
        if reason:
            rejected.append({"code": slot["code"], "reason": reason})
            continue
        capacity = slot["width"] * slot["height"] * slot["depth"]
        rank = (
            slot["kind"] != "casillero", SIZES[slot["size"]], capacity - parcel["volume_cm3"],
            (slot["level"] or 0) if parcel["weight"] > 10 else 0,
            float(slot["x"]) + float(slot["y"]), slot["code"],
        )
        choices.append((rank, {
            "code": slot["code"], "kind": slot["kind"], "orientation": axes,
            "utilization": parcel["volume_cm3"] / capacity,
            "reason": "Posición habilitada y compatible por tamaño, abertura, peso y manejo",
        }))
    ranked = [choice for _, choice in sorted(choices, key=lambda item: item[0])]
    return {"recommended": ranked[0] if ranked else None, "alternatives": ranked[1:], "rejected": rejected}


def suitable_departures(departures, parcel, earliest, current_departure=None):
    for trip in departures:
        if not trip["enabled"] or trip["status"] not in SENDABLE or trip["scheduled_at"] < earliest:
            continue
        if (trip["origin"], trip["destination"]) != (parcel["origin"], parcel["destination"]):
            continue
        if trip.get("transport_mode", "terrestre") != parcel.get("transport_mode", "terrestre"):
            continue
        current = current_departure == trip["id"]
        weight = 0 if current else parcel["weight"]
        volume = 0 if current else parcel["volume_cm3"]
        if (float(trip["weight_used"]) + weight <= float(trip["max_weight_kg"])
                and float(trip["volume_used"]) + volume <= float(trip["max_volume_cm3"])
                and trip["parcel_count"] + (not current) <= trip["parcel_limit"]):
            yield trip
