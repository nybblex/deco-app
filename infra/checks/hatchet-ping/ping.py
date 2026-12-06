"""Prueba de punta a punta de Hatchet: un worker registra la tarea `ping`,
se dispara una run y se espera el resultado.

Corre adentro de un contenedor en el droplet de Deco (ver run.sh).
Variables: HATCHET_CLIENT_TOKEN (token del tenant deco-eventos).
"""

import multiprocessing
import sys
import time

from hatchet_sdk import Context, EmptyModel, Hatchet

hatchet = Hatchet()


@hatchet.task(name="infra-ping")
def ping(input: EmptyModel, ctx: Context) -> dict:
    return {"pong": True}


def run_worker() -> None:
    worker = hatchet.worker("infra-ping-worker", slots=1, workflows=[ping])
    worker.start()


if __name__ == "__main__":
    proc = multiprocessing.Process(target=run_worker, daemon=True)
    proc.start()
    time.sleep(8)  # registro del worker

    try:
        result = ping.run(EmptyModel())
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: la run no terminó: {exc!r}")
        proc.terminate()
        sys.exit(1)

    proc.terminate()
    if result == {"pong": True}:
        print("OK: worker conectado por gRPC+TLS y tarea infra-ping ejecutada")
        sys.exit(0)
    print(f"FAIL: resultado inesperado: {result!r}")
    sys.exit(1)
