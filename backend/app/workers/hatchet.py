"""Cliente y tareas de Hatchet.

El SDK exige HATCHET_CLIENT_TOKEN al construir `Hatchet()`, así que todo es perezoso:
importar este módulo no necesita token (la API arranca sin Hatchet).
"""

from datetime import timedelta
from functools import lru_cache

from hatchet_sdk import Context, Hatchet, Standalone
from pydantic import BaseModel

PING_TASK = "deco-ping"


class PingInput(BaseModel):
    pass


class PingOutput(BaseModel):
    pong: bool = True


@lru_cache
def get_hatchet() -> Hatchet:
    return Hatchet()


@lru_cache
def get_ping_task() -> Standalone[PingInput, PingOutput]:
    hatchet = get_hatchet()

    # El SDK 2.0.2 solo acepta timedelta (no "10s").
    @hatchet.task(
        name=PING_TASK,
        input_validator=PingInput,
        execution_timeout=timedelta(seconds=10),
        retries=0,
    )
    async def deco_ping(input: PingInput, ctx: Context) -> PingOutput:  # noqa: ARG001
        return PingOutput(pong=True)

    return deco_ping
