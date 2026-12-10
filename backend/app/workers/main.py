"""Worker de Hatchet: `python -m app.workers.main`.

Variables: HATCHET_CLIENT_TOKEN (obligatoria), WORKER_SLOTS (default 10) y MEDIA_S3_* (fotos
del catálogo; sin ellas las tareas de imágenes fallan).
"""

import os

from app.workers import catalog_images
from app.workers.hatchet import get_hatchet, get_ping_task


def main() -> None:
    slots = int(os.environ.get("WORKER_SLOTS", "10"))
    worker = get_hatchet().worker(
        "deco-worker", slots=slots, workflows=[get_ping_task(), *catalog_images.tasks()]
    )
    worker.start()


if __name__ == "__main__":
    main()
