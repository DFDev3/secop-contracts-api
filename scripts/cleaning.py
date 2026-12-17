"""Cleaning rules for raw SECOP values (design note D3).

Pure functions: one raw value in, one clean value out. No files, no network, no database,
so each rule can be checked (and later tested) on its own.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

NULL_MARKERS = {"", "no definido", "no especificado"}  # compared case-insensitively

MAX_AMOUNT = Decimal("9999999999999999.99")  # what a numeric(18, 2) column holds (D2)

# SECOP timestamps carry no zone. They are Colombian local time, and Colombia has been
# UTC-5 all year since 1993 (no daylight saving), so a fixed offset is exact.
COLOMBIA = timezone(timedelta(hours=-5), "COT")


def clean_text(value: str | None) -> str | None:
    """Trim spaces; placeholders like 'No Definido' become None."""
    if value is None:
        return None
    text = value.strip()
    return None if text.casefold() in NULL_MARKERS else text


def clean_category(value: str | None) -> str | None:
    """Like clean_text, plus a capital first letter: 'terminado' -> 'Terminado'."""
    text = clean_text(value)
    return text[0].upper() + text[1:] if text else None


def parse_timestamp(value: str | None) -> datetime | None:
    """'2025-08-19T14:57:32.639' (Colombian time) -> an exact moment."""
    text = clean_text(value)
    if text is None:
        return None
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is not None:  # the source changed: reading it as Colombian would shift it
        raise ValueError(f"a time with a zone: {value!r}")
    return moment.replace(tzinfo=COLOMBIA)


def parse_date(value: str | None) -> date | None:
    """'2025-08-20T07:00:00.000' -> 2025-08-20 (a calendar day, no time)."""
    text = clean_text(value)
    return date.fromisoformat(text[:10]) if text else None


def parse_money(value: str | None) -> Decimal | None:
    """'20366666.66' -> Decimal('20366666.66'). Never goes through float."""
    text = clean_text(value)
    if text is None:
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"not an amount: {value!r}") from None
    if not amount.is_finite():  # Decimal accepts 'NaN' and 'Infinity'
        raise ValueError(f"not an amount: {value!r}")
    if abs(amount) > MAX_AMOUNT:
        raise ValueError(f"an amount too large: {value!r}")
    return amount


def parse_code(value: str | None) -> int | None:
    """'700445042' -> 700445042."""
    text = clean_text(value)
    return int(text) if text else None


def parse_yes_no(value: str | None) -> bool | None:
    """'Si' / 'Sí' -> True, 'No' -> False, anything else -> None."""
    text = (clean_text(value) or "").casefold()
    return {"si": True, "sí": True, "no": False}.get(text)


def parse_url(value: dict | str | None) -> str | None:
    """The source sends {'url': '...'}; keep just the string."""
    if isinstance(value, dict):
        value = value.get("url")
    return clean_text(value)


# --- Whole rows -------------------------------------------------------------------------


class Rejected(ValueError):
    """A row that breaks a rule. The message is the reason, counted in the report."""


def required(value, what: str):
    """The value, or Rejected if it's missing: the database column doesn't accept a NULL, and one
    such row would make the whole load fail."""
    if value is None:
        raise Rejected(f"no {what}")
    return value


def to_entity(raw: dict) -> dict:
    """One clean entity, or Rejected with the reason."""
    return {
        "id": required(parse_code(raw.get("codigo_entidad")), "entity code"),
        "name": required(clean_text(raw.get("nombre_entidad")), "entity name"),
        "nit": clean_text(raw.get("nit_entidad")),
        "department": clean_text(raw.get("departamento")),
        "city": clean_text(raw.get("ciudad")),
        "level": clean_category(raw.get("orden")),
        "sector": clean_category(raw.get("sector")),
        "branch": clean_category(raw.get("rama")),
    }


def to_contract(raw: dict) -> dict:
    """One clean contract, or Rejected with the reason."""
    signed_at = required(parse_timestamp(raw.get("fecha_de_firma")), "signing date")
    value = required(parse_money(raw.get("valor_del_contrato")), "value")
    if value < 0:
        raise Rejected("negative value")
    return {
        "id": required(clean_text(raw.get("id_contrato")), "contract ID"),
        "entity_id": required(parse_code(raw.get("codigo_entidad")), "entity code"),
        "reference": clean_text(raw.get("referencia_del_contrato")),
        "process_id": clean_text(raw.get("proceso_de_compra")),
        "status": clean_category(raw.get("estado_contrato")),
        "contract_type": clean_category(raw.get("tipo_de_contrato")),
        "procurement_method": clean_category(raw.get("modalidad_de_contratacion")),
        "description": clean_text(raw.get("objeto_del_contrato")),
        "signed_at": signed_at,
        "start_date": parse_date(raw.get("fecha_de_inicio_del_contrato")),
        "end_date": parse_date(raw.get("fecha_de_fin_del_contrato")),
        "value": value,
        "amount_paid": parse_money(raw.get("valor_pagado")),
        "supplier_name": clean_text(raw.get("proveedor_adjudicado")),
        "supplier_doc_type": clean_category(raw.get("tipodocproveedor")),
        "supplier_nit": clean_text(raw.get("supplier_nit")),
        "is_sme": parse_yes_no(raw.get("es_pyme")),
        "url": parse_url(raw.get("urlproceso")),
        "source_updated_at": parse_timestamp(raw.get("ultima_actualizacion")),
    }


@dataclass
class Result:
    entities: dict[int, dict] = field(default_factory=dict)
    contracts: dict[str, dict] = field(default_factory=dict)
    rejected: Counter = field(default_factory=Counter)  # reason -> count
    notes: Counter = field(default_factory=Counter)  # things worth seeing, not errors


def is_newer(new: dict, old: dict) -> bool:
    """Which copy of a contract wins: the later source_updated_at. A missing date counts
    as oldest; on a tie, the copy seen last wins (the most recent download)."""
    floor = datetime.min.replace(tzinfo=COLOMBIA)
    return (new["source_updated_at"] or floor) >= (old["source_updated_at"] or floor)


def transform(rows: list[dict]) -> Result:
    result = Result()
    for raw in rows:
        try:
            contract = to_contract(raw)
            entity = to_entity(raw)
        except Rejected as reason:
            result.rejected[str(reason)] += 1
            continue
        except ValueError as error:  # a value that can't be parsed: say which and why
            result.rejected[f"malformed: {error}"] += 1
            continue

        known = result.entities.setdefault(entity["id"], entity)
        if known != entity:
            result.notes["entity rows that disagree with the first one seen"] += 1

        old = result.contracts.get(contract["id"])
        if old is None or is_newer(contract, old):
            result.contracts[contract["id"]] = contract
        if old is not None:
            result.notes["duplicate contract ids merged"] += 1
        if contract["value"] == 0:
            result.notes["contracts worth 0 (kept)"] += 1
    return result
