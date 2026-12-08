# /// script
# requires-python = ">=3.12"
# dependencies = [
#     # Fork de uptime-kuma-api con soporte para Kuma 2.x (la oficial solo soporta 1.x).
#     # Probado contra nuestra instancia (2.5.11). Ver infra/monitoring/README.md.
#     "uptime-kuma-api2==2.11.2",
# ]
# ///
"""Configuración declarativa de Uptime Kuma (status.ops.autoflex.app).

Uso:  uv run infra/monitoring/kuma_sync.py

- Lee ~/.config/deco/monitoring.env (KUMA_URL, KUMA_USERNAME, KUMA_PASSWORD,
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID).
- Crea o actualiza por nombre la notificación y los monitores de MONITORS. Nunca duplica y no
  toca los monitores que no están en la lista.
- Escribe las push URLs en ~/.config/deco/kuma-push.env (chmod 600).
- Imprime solo nombres y "creado" / "actualizado" / "sin cambios": nunca tokens ni URLs con token.
"""

from __future__ import annotations

import os
import secrets
import string
import sys
import warnings
from pathlib import Path

from uptime_kuma_api import MonitorType, NotificationType, UptimeKumaApi

CONFIG_DIR = Path.home() / ".config" / "deco"
MONITORING_ENV = CONFIG_DIR / "monitoring.env"
PUSH_ENV = CONFIG_DIR / "kuma-push.env"

NOTIFICATION_NAME = "telegram-ops"

# Node no acepta timers de más de 2^31-1 ms (~24,8 días): con un intervalo mayor, Kuma
# revisa el monitor enseguida (TimeoutOverflowWarning) en vez de esperar. Es el máximo real.
KUMA_MAX_INTERVAL_S = 2_147_483
DAY = 86_400

HTTPS_HEALTH = {
    "type": MonitorType.KEYWORD,
    "keyword": '"status":"ok"',
    "interval": 60,
    "retryInterval": 60,
    "maxretries": 3,
    "expiryNotification": True,
}

# Push: Kuma revisa a los `interval` s del último push. Si no llegó, PENDING (sin aviso) y
# reintenta cada `retryInterval`; con `maxretries` faltas seguidas pasa a DOWN y avisa.
# Un push con status=down también cuenta como falta: con maxretries=0 avisa enseguida.
#
# deep: el timer corre cada 5 min (+0-30 s). deep-check.sh ya reintenta una vez (20 s) antes
# de mandar down, así que el monitor va con 0 reintentos: el primer down pasa a DOWN y el aviso
# lleva el error real. Sin push: aviso a los 12 min (más de dos corridas perdidas).
DEEP = {"type": MonitorType.PUSH, "interval": 12 * 60, "retryInterval": 5 * 60, "maxretries": 0}
# backup: diario a las 06:00 UTC (+0-15 min). Un backup fallido avisa enseguida.
BACKUP = {"type": MonitorType.PUSH, "interval": 26 * 3600, "retryInterval": 26 * 3600, "maxretries": 0}
# restore: los días 1 y 15 de cada mes (hasta 17 días entre pushes), por debajo del máximo de
# Kuma (~24,8 días). Se usan 24 días. Un restore fallido avisa enseguida.
RESTORE = {"type": MonitorType.PUSH, "interval": 24 * DAY, "retryInterval": 24 * DAY, "maxretries": 0}
assert RESTORE["interval"] <= KUMA_MAX_INTERVAL_S

# nombre -> (config, variable de kuma-push.env o None)
MONITORS: dict[str, tuple[dict, str | None]] = {
    "deco prod /health": (dict(HTTPS_HEALTH, url="https://deco.autoflex.app/health"), None),
    "deco test /health": (dict(HTTPS_HEALTH, url="https://test.deco.autoflex.app/health"), None),
    "hatchet dashboard": (
        {
            "type": MonitorType.HTTP,
            "url": "https://hatchet.ops.autoflex.app",
            "interval": 60,
            "retryInterval": 60,
            "maxretries": 3,
            "expiryNotification": True,
        },
        None,
    ),
    "deco prod deep": (DEEP, "DEEP_PUSH_URL_PROD"),
    "deco test deep": (DEEP, "DEEP_PUSH_URL_TEST"),
    "backup deco": (BACKUP, "BACKUP_PUSH_URL_DECO"),
    "backup platform": (BACKUP, "BACKUP_PUSH_URL_PLATFORM"),
    "restore deco": (RESTORE, "RESTORE_PUSH_URL_DECO"),
    "restore platform": (RESTORE, "RESTORE_PUSH_URL_PLATFORM"),
}


def load_env(path: Path) -> dict[str, str]:
    if not path.is_file():
        sys.exit(f"Falta {path}")
    env: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        env[key] = value
    missing = [k for k in ("KUMA_URL", "KUMA_USERNAME", "KUMA_PASSWORD", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID") if not env.get(k)]
    if missing:
        sys.exit(f"Faltan en {path}: {', '.join(missing)}")
    return env


def norm(value):
    """Valor comparable: enums por su valor, listas ordenadas."""
    if hasattr(value, "value"):
        return value.value
    if isinstance(value, list):
        return sorted(norm(v) for v in value)
    return value


def diff(current: dict, desired: dict) -> list[str]:
    """Campos de `desired` cuyo valor difiere en `current` (solo nombres, nunca valores)."""
    return [k for k, v in desired.items() if norm(current.get(k)) != norm(v)]


def by_name(items: list[dict], name: str, kind: str) -> dict | None:
    found = [i for i in items if i.get("name") == name]
    if len(found) > 1:
        sys.exit(f"Hay {len(found)} {kind} llamados '{name}' en Kuma: dejá uno solo a mano y volvé a correr.")
    return found[0] if found else None


def new_push_token() -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(32))


def sync_notification(api: UptimeKumaApi, env: dict[str, str]) -> int:
    desired = {
        "type": NotificationType.TELEGRAM,
        "telegramBotToken": env["TELEGRAM_BOT_TOKEN"],
        "telegramChatID": env["TELEGRAM_CHAT_ID"],
        "isDefault": True,
    }
    current = by_name(api.get_notifications(), NOTIFICATION_NAME, "notificaciones")
    if current is None:
        # applyExisting=False: no se aplica a monitores fuera de la lista.
        r = api.add_notification(name=NOTIFICATION_NAME, applyExisting=False, **desired)
        report(NOTIFICATION_NAME, "creado")
        return int(r["id"])
    if diff(current, desired):
        api.edit_notification(current["id"], name=NOTIFICATION_NAME, applyExisting=False, **desired)
        report(NOTIFICATION_NAME, "actualizado")
    else:
        report(NOTIFICATION_NAME, "sin cambios")
    return int(current["id"])


def sync_monitors(api: UptimeKumaApi, notification_id: int) -> dict[str, str]:
    """Crea/actualiza los monitores. Devuelve {nombre: pushToken} de los PUSH."""
    existing = api.get_monitors()
    tokens: dict[str, str] = {}
    for name, (config, _) in MONITORS.items():
        desired = dict(config, notificationIDList=[notification_id])
        current = by_name(existing, name, "monitores")
        if current is None:
            r = api.add_monitor(name=name, **desired)
            if desired["type"] == MonitorType.PUSH:
                # add_monitor no acepta pushToken (genera uno de 10 caracteres con `random`):
                # se reemplaza enseguida por uno de 32 con `secrets`.
                api.edit_monitor(r["monitorID"], pushToken=new_push_token())
            current = api.get_monitor(r["monitorID"])
            report(name, "creado")
        else:
            changed = diff(current, desired)
            if desired["type"] == MonitorType.PUSH and not current.get("pushToken"):
                desired["pushToken"] = new_push_token()
                changed.append("pushToken")
            if changed:
                api.edit_monitor(current["id"], **desired)
                current = api.get_monitor(current["id"])
                report(name, "actualizado")
            else:
                report(name, "sin cambios")
            if not current.get("active", True):
                print(f"  (aviso: '{name}' está pausado en Kuma; el script no lo reanuda)")
        if desired["type"] == MonitorType.PUSH:
            tokens[name] = current["pushToken"]
    return tokens


def write_push_env(base_url: str, tokens: dict[str, str]) -> None:
    lines = [
        "# Generado por infra/monitoring/kuma_sync.py. No editar a mano.",
        "# Push URLs de Uptime Kuma (secretos: quien tiene la URL puede marcar el monitor).",
    ]
    for name, (_, var) in MONITORS.items():
        if var:
            lines.append(f"{var}={base_url}/api/push/{tokens[name]}")
    tmp = PUSH_ENV.with_suffix(".tmp")
    old_umask = os.umask(0o077)
    try:
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    finally:
        os.umask(old_umask)
    os.chmod(tmp, 0o600)
    tmp.replace(PUSH_ENV)
    os.chmod(PUSH_ENV, 0o600)


def report(name: str, status: str) -> None:
    print(f"  {name:<22} {status}")


def main() -> None:
    env = load_env(MONITORING_ENV)
    base_url = env["KUMA_URL"].rstrip("/")
    # Avisos de la librería (p. ej. campos v2) no deben ensuciar la salida.
    warnings.simplefilter("ignore")
    api = UptimeKumaApi(base_url, timeout=30)
    try:
        api.login(env["KUMA_USERNAME"], env["KUMA_PASSWORD"])
        version = api.info().get("version", "?")
        print(f"Uptime Kuma {version}")
        notification_id = sync_notification(api, env)
        tokens = sync_monitors(api, notification_id)
    finally:
        api.disconnect()
    write_push_env(base_url, tokens)
    print(f"Push URLs: {PUSH_ENV} (chmod 600)")


if __name__ == "__main__":
    main()
