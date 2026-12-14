"""Condiciones de la cotización y formato de montos y fechas para el cliente (funciones puras).

El texto de las condiciones lo escribe cada negocio (`settings.quote_terms`; vacío = el texto por
defecto en su idioma) con un formato mínimo: párrafos separados por una línea en blanco, títulos
con `## ` y viñetas con `- `. Nada de HTML: el template escapa todo y arma el HTML a partir de los
bloques que devuelve `blocks()`.

Variables: `{business_name}`, `{expires_on}`, `{deposit_amount}`, `{deposit_percent}` y
`{total}`. Una variable desconocida da 422 al guardar (`bookings.quote_terms_unknown_variable`).
"""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.core.errors import DomainError

VARIABLES = ("business_name", "expires_on", "deposit_amount", "deposit_percent", "total")
TERMS_MAX = 10_000  # = migración 0009

DEFAULT_TERMS = {
    "es": """## Condiciones de la reserva

- Esta cotización es válida hasta el {expires_on}. Después de esa fecha, los precios y la disponibilidad pueden cambiar.
- La reserva se confirma con el pago de la seña de {deposit_amount}. Hasta que {business_name} registre la seña, los elementos no quedan apartados para su fecha.
- El saldo se paga antes del montaje.
- Si cambian la fecha, el horario o el lugar del evento, se recalculan los costos de transporte, montaje y desmontaje.

## Cancelaciones y cambios

- Si cancela la reserva, la seña no se devuelve.
- Puede cambiar la fecha una vez, sujeto a disponibilidad. La seña se aplica a la nueva fecha.
- Los daños, roturas o faltantes en los elementos alquilados se cobran aparte.""",
    "en": """## Booking terms

- This quote is valid until {expires_on}. After that date, prices and availability may change.
- The booking is confirmed once the deposit of {deposit_amount} is paid. Until {business_name} records the deposit, the items are not held for your date.
- The balance is paid before setup.
- If the date, time or venue of the event changes, transport, setup and teardown costs are recalculated.

## Cancellations and changes

- If you cancel the booking, the deposit is not refunded.
- You can change the date once, subject to availability. The deposit is applied to the new date.
- Damage, breakage or missing rented items are charged separately.""",
}

_VAR = re.compile(r"\{([^{}\n]*)\}")


def default_terms(locale: str) -> str:
    return DEFAULT_TERMS.get(locale, DEFAULT_TERMS["es"])


def unknown_variables(text: str) -> list[str]:
    return sorted({m for m in _VAR.findall(text) if m not in VARIABLES})


def clean(text: str | None) -> str | None:
    """Lo que se guarda: sin espacios al final de cada línea ni líneas en blanco de más; vacío =
    None (el default). 422 si tiene una variable desconocida o es demasiado largo."""
    lines = [line.rstrip() for line in (text or "").replace("\r\n", "\n").split("\n")]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if not out:
        return None
    if len(out) > TERMS_MAX:
        raise DomainError("bookings.quote_terms_too_long", {"max": TERMS_MAX}, status_code=422)
    unknown = unknown_variables(out)
    if unknown:
        raise DomainError(
            "bookings.quote_terms_unknown_variable",
            {"names": ", ".join("{" + v + "}" for v in unknown), "variables": list(VARIABLES)}, status_code=422,
        )
    return out


def effective(text: str | None, locale: str) -> str:
    return text or default_terms(locale)


def render(text: str, values: dict[str, str | None]) -> str:
    """Reemplaza las variables conocidas (las desconocidas no llegan: se validan al guardar).
    Sin vencimiento (una reserva que nunca se cotizó con R3b), las líneas que lo usan no van."""
    if values.get("expires_on") is None:
        text = "\n".join(line for line in text.split("\n") if "{expires_on}" not in line)
    return _VAR.sub(lambda m: values.get(m.group(1)) or m.group(0), text)


def blocks(text: str) -> list[dict[str, Any]]:
    """Párrafos, títulos (`## `) y listas (`- `), en orden: [{type, text | items}]."""
    out: list[dict[str, Any]] = []
    para: list[str] = []

    def flush() -> None:
        if para:
            out.append({"type": "paragraph", "text": " ".join(para)})
            para.clear()

    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            flush()
        elif line.startswith("#"):
            flush()
            out.append({"type": "heading", "text": line.lstrip("#").strip()})
        elif line.startswith(("- ", "* ")) or line in ("-", "*"):
            flush()
            item = line[1:].strip()
            if out and out[-1]["type"] == "list":
                out[-1]["items"].append(item)
            else:
                out.append({"type": "list", "items": [item]})
        elif out and out[-1]["type"] == "list" and raw[:1] in (" ", "\t"):
            out[-1]["items"][-1] += " " + line  # continuación de una viñeta
        else:
            para.append(line)
    flush()
    return [b for b in out if b.get("text") or b.get("items")]


# ------------------------------------------------------------------ formato

_SYMBOLS = {"USD": "$"}


def fmt_number(value: Decimal) -> str:
    return f"{value:,.2f}"


def fmt_money(value: Decimal, currency: str) -> str:
    """`$1,234.50` en dólares (como Intl con es-SV); otra moneda, `1,234.50 EUR`."""
    sign = "-" if value < 0 else ""
    symbol = _SYMBOLS.get(currency)
    n = fmt_number(abs(value))
    return f"{sign}{symbol}{n}" if symbol else f"{sign}{n} {currency}"


def fmt_percent(value: Decimal, locale: str) -> str:
    n = f"{value.normalize():f}"
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return f"{n} %" if locale == "es" else f"{n}%"


_MONTHS = {
    "es": ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"),
}
_DAYS = {
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}


def _loc(locale: str) -> str:
    return locale if locale in _MONTHS else "es"


def fmt_date(d: date, locale: str) -> str:
    """`16/12/2026` (es) o `12/16/2026` (en)."""
    return d.strftime("%d/%m/%Y") if _loc(locale) == "es" else d.strftime("%m/%d/%Y")


def fmt_long_date(d: date, locale: str) -> str:
    """`sábado 19 de diciembre de 2026` o `Saturday, December 19, 2026`."""
    loc = _loc(locale)
    day, month = _DAYS[loc][d.weekday()], _MONTHS[loc][d.month - 1]
    if loc == "es":
        return f"{day} {d.day} de {month} de {d.year}"
    return f"{day}, {month} {d.day}, {d.year}"


def fmt_time(dt: datetime, locale: str) -> str:
    """`16:00` (es) o `4:00 PM` (en). `dt` ya en la hora del negocio."""
    if _loc(locale) == "es":
        return dt.strftime("%H:%M")
    hour = dt.hour % 12 or 12
    return f"{hour}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'}"


def fmt_when(dt: datetime, locale: str) -> str:
    """`sábado 19 de diciembre de 2026, 16:00`."""
    return f"{fmt_long_date(dt.date(), locale)}, {fmt_time(dt, locale)}"


def values(
    *, business_name: str, expires_on: date | None, deposit_amount: Decimal, deposit_percent: Decimal,
    total: Decimal, currency: str, locale: str,
) -> dict[str, str | None]:
    return {
        "business_name": business_name,
        "expires_on": fmt_date(expires_on, locale) if expires_on else None,
        "deposit_amount": fmt_money(deposit_amount, currency),
        "deposit_percent": fmt_percent(deposit_percent, locale),
        "total": fmt_money(total, currency),
    }
