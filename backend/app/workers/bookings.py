"""Tareas de Hatchet de las reservas (la lógica está en app/modules/bookings/service.py).

- `bookings-autocomplete`: cron diario (06:00 UTC, medianoche en El Salvador). Las reservas
  `confirmed` cuyo retiro terminó hace más de 24 h pasan a `completed`.

Perezoso como `deco-ping`: construir las tareas necesita HATCHET_CLIENT_TOKEN.
"""

from datetime import timedelta
from functools import lru_cache

from hatchet_sdk import Context, Standalone
from pydantic import BaseModel

from app.modules.bookings import service
from app.workers.hatchet import get_hatchet

AUTOCOMPLETE_TASK = "bookings-autocomplete"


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


def tasks() -> list[Standalone]:
    return [get_autocomplete_task()]
