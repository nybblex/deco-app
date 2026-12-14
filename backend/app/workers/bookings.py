"""Tareas de Hatchet de las reservas (la lógica está en app/modules/bookings/service.py).

- `bookings-autocomplete`: cron diario (06:00 UTC, medianoche en El Salvador). Las reservas
  `confirmed` cuyo retiro terminó hace más de 24 h pasan a `completed`.
- `bookings-quote-accepted`: escucha el evento `booking.quote_accepted` (el cliente aceptó la
  cotización desde el link público). Por ahora solo lo registra en la actividad del negocio; más
  adelante, avisos por WhatsApp, Telegram o mail.

Perezoso como `deco-ping`: construir las tareas necesita HATCHET_CLIENT_TOKEN.
"""

from datetime import timedelta
from functools import lru_cache
from uuid import UUID

from hatchet_sdk import Context, Standalone
from pydantic import BaseModel

from app.modules.bookings import quote, service
from app.workers.hatchet import get_hatchet

AUTOCOMPLETE_TASK = "bookings-autocomplete"
QUOTE_ACCEPTED_TASK = "bookings-quote-accepted"


class AutocompleteInput(BaseModel):
    pass


class AutocompleteOutput(BaseModel):
    completed: int


@lru_cache
def get_autocomplete_task() -> Standalone[AutocompleteInput, AutocompleteOutput]:
    @get_hatchet().task(
        name=AUTOCOMPLETE_TASK,
        input_validator=AutocompleteInput,
        on_crons=["0 6 * * *"],
        execution_timeout=timedelta(minutes=10),
        retries=2,
        backoff_factor=4.0,
        backoff_max=timedelta(minutes=5),
    )
    async def bookings_autocomplete(input: AutocompleteInput, ctx: Context) -> AutocompleteOutput:
        return AutocompleteOutput(completed=await service.autocomplete())

    return bookings_autocomplete


class QuoteAcceptedInput(BaseModel):
    tenant_id: UUID
    booking_id: UUID
    acceptance_id: UUID


class QuoteAcceptedOutput(BaseModel):
    recorded: bool


@lru_cache
def get_quote_accepted_task() -> Standalone[QuoteAcceptedInput, QuoteAcceptedOutput]:
    @get_hatchet().task(
        name=QUOTE_ACCEPTED_TASK,
        input_validator=QuoteAcceptedInput,
        on_events=[quote.QUOTE_ACCEPTED_EVENT],
        execution_timeout=timedelta(seconds=30),
        retries=3,
        backoff_factor=4.0,
        backoff_max=timedelta(minutes=2),
    )
    async def bookings_quote_accepted(input: QuoteAcceptedInput, ctx: Context) -> QuoteAcceptedOutput:
        return QuoteAcceptedOutput(recorded=await quote.record_accepted(input.tenant_id, input.acceptance_id))

    return bookings_quote_accepted


def tasks() -> list[Standalone]:
    return [get_autocomplete_task(), get_quote_accepted_task()]
