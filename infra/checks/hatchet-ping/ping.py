"""Prueba de punta a punta de Hatchet: un worker registra la tarea `infra-ping`,
se dispara una run y se espera el resultado.

Corre adentro de un contenedor en el droplet de Deco (ver run.sh).
Variables: HATCHET_CLIENT_TOKEN (token del tenant deco-eventos).
"""

import multiprocessing
import signal
import sys
import time

from hatchet_sdk import Context, Hatchet
from pydantic import BaseModel

TIMEOUT_S = 60


class PingInput(BaseModel):
    pass


hatchet = Hatchet()


@hatchet.task(name="infra-ping", input_validator=PingInput)
def ping(input: PingInput, ctx: Context) -> dict:
    return {"pong": True}


def run_worker() -> None:
    worker = hatchet.worker("infra-ping-worker", slots=1, workflows=[ping])
    worker.start()


def finish(proc: multiprocessing.Process, code: int, msg: str) -> None:
    print(msg)
    proc.terminate()
    proc.join(5)
    if proc.is_alive():
        proc.kill()
    sys.exit(code)


def on_timeout(signum, frame):  # noqa: ARG001
    raise TimeoutError(f"sin resultado en {TIMEOUT_S}s")


if __name__ == "__main__":
    # No daemon: el worker del SDK lanza sus propios subprocesos.
    proc = multiprocessing.Process(target=run_worker)
    proc.start()
    time.sleep(8)  # registro del worker

    if not proc.is_alive():
        finish(proc, 1, "FAIL: el worker no arrancó (ver el error de arriba)")

    signal.signal(signal.SIGALRM, on_timeout)
    signal.alarm(TIMEOUT_S)
    try:
        result = ping.run(PingInput())
    except Exception as exc:  # noqa: BLE001
        finish(proc, 1, f"FAIL: la run no terminó: {exc!r}")
    signal.alarm(0)

    if result == {"pong": True}:
        finish(proc, 0, "OK: worker conectado por gRPC+TLS y tarea infra-ping ejecutada")
    finish(proc, 1, f"FAIL: resultado inesperado: {result!r}")
