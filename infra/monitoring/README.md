# Monitoreo (Uptime Kuma)

Uptime Kuma 2.5.11 corre en el droplet de plataforma (`https://status.ops.autoflex.app`) y avisa
por Telegram (notificación `telegram-ops`). Toda la configuración sale de `kuma_sync.py`: no se
crean ni editan monitores a mano.

```
kuma_sync.py              config declarativa de Kuma (notificación + monitores) y push URLs
apply-push-urls.sh        copia las push URLs a los .env locales de cada stack
deep-check.sh             /health/deep desde adentro del api → push (corre en los droplets de Deco)
systemd/                  deco-deep-check.service y .timer (cada 5 min)
../scripts/install-deep-check.sh <prod|test>   instala el deep check en un droplet
../scripts/push-env.sh <prod|test|platform>    sube solo el .env (sin compose)
```

## Qué se vigila y por qué

| Monitor | Tipo | Cada | Avisa si | Por qué |
|---|---|---|---|---|
| `deco prod /health`, `deco test /health` | HTTP + keyword `"status":"ok"` | 60 s, 3 reintentos | 4 fallos seguidos (~4 min); certificado por vencer | La app responde desde afuera: DNS, Caddy, TLS, api, base y migración. |
| `hatchet dashboard` | HTTP | 60 s, 3 reintentos | ídem | Hatchet (y el Caddy de plataforma) arriba. |
| `deco prod deep`, `deco test deep` | push | cada 5 min | 12 min sin push, o un `down` (al instante, con el error real) | `/health/deep` no es público: prueba db + Hatchet de punta a punta (dispara `deco-ping` y espera al worker). Lo corre `deep-check.sh` en el droplet. |
| `backup deco`, `backup platform` | push | 26 h | 26 h sin push, o un `down` (al instante) | El backup diario (06:00 UTC) corrió y subió el dump. Lo manda `pg-backup.sh`. |
| `restore deco`, `restore platform` | push | 24 días | 24 días sin push, o un `down` (al instante) | La prueba de restore (días 1 y 15) restauró y validó el último backup. Lo manda `pg-restore-test.sh`. |

- **Push**: Kuma revisa a los `interval` segundos del último push. Si no llegó, pasa a PENDING (sin
  aviso) y reintenta cada `retryInterval`; con `maxretries` faltas seguidas pasa a DOWN y avisa. Un
  push con `status=down` cuenta como falta: con `maxretries=0` (todos los push) avisa en el acto, y
  el aviso de Telegram lleva el `msg` de ese push.
- **Deep: el reintento lo hace el script, no Kuma.** Si `/health/deep` falla, `deep-check.sh`
  reintenta una vez a los 20 s; solo si falla dos veces manda `status=down` con el error real
  (por ejemplo `c827d1e | db 4.1ms | hatchet ERROR TimeoutError`). Un fallo suelto (el worker
  reiniciando en un deploy) no avisa. Con reintentos en Kuma, el aviso decía "No heartbeat in the
  time window" en lugar del error.
- **Restore cada 24 días, y el timer quincenal**: Kuma no tiene máximo propio, pero Node no admite
  timers de más de 2^31 ms (~24,8 días): con más, el timer dispara enseguida. Por eso el monitor
  usa 24 días y el restore pasó de mensual a los días 1 y 15 (como mucho 17 días entre pushes).
  Un restore que falla manda `status=down` y avisa en el acto igual.
- Deco tiene backups solo en prod: `backup deco` y `restore deco` son de prod; test no tiene.
- Los monitores nuevos, sin ningún push todavía, avisan al vencer su primer intervalo: después de
  crear un push, cargar la URL y arrancar quien la usa (ver "Primera vez").

## Correr el sync

Requiere `~/.config/deco/monitoring.env` (chmod 600):

```
KUMA_URL=https://status.ops.autoflex.app
KUMA_USERNAME=...
KUMA_PASSWORD=...
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
```

```bash
uv run infra/monitoring/kuma_sync.py
```

- Crea o actualiza **por nombre**: nunca duplica (si encuentra dos con el mismo nombre, corta) y no
  toca monitores que no estén en `MONITORS`. Tampoco reanuda un monitor pausado (lo avisa).
- La notificación `telegram-ops` queda como default (preseleccionada en monitores nuevos hechos a
  mano) y se aplica a todos los monitores de la lista, sin `applyExisting`.
- Imprime solo `<nombre> creado | actualizado | sin cambios`. Correrlo dos veces seguidas tiene que
  dar todo "sin cambios".
- Si alguien cambia un monitor de la lista desde la UI, el próximo sync lo vuelve a lo del script.
- Librería: `uptime-kuma-api2` (fork con soporte para Kuma 2.x; la oficial `uptime-kuma-api` solo
  soporta 1.x), versión fija en el bloque `# /// script` (PEP 723). Antes de subirla, o de subir
  Kuma, probar el sync contra la instancia. `uptime-kuma-api-v2` se descartó: `delete_monitor`
  devuelve error y no borra.

### Primera vez (o instancia nueva)

```bash
uv run infra/monitoring/kuma_sync.py              # monitores + ~/.config/deco/kuma-push.env
./infra/monitoring/apply-push-urls.sh             # push URLs → deco.env, deco-test.env, platform.env
./infra/scripts/push-env.sh prod                  # sube solo los .env (no reinicia nada)
./infra/scripts/push-env.sh test
./infra/scripts/push-env.sh platform
./infra/scripts/install-deep-check.sh test        # antes de ~12 min, o avisa "deco test deep"
./infra/scripts/install-deep-check.sh prod
```

Los backups leen `BACKUP_PUSH_URL`/`RESTORE_PUSH_URL` del `.env` en cada corrida: no hace falta
reinstalarlos. Si cambia `infra/backup/` (por ejemplo, el timer de restore), sí:
`./infra/scripts/install-backups.sh deco` y `platform`.

## Agregar un monitor

1. Agregarlo a `MONITORS` en `kuma_sync.py` (nombre → config, y para push el nombre de la
   variable de `kuma-push.env`).
2. `uv run infra/monitoring/kuma_sync.py` → "creado".
3. Si es push: agregar el mapeo en `apply-push-urls.sh`, correrlo, `push-env.sh <stack>` y hacer
   que el script que corresponda haga el push.
4. PR como cualquier cambio de `infra/`.

Para sacar un monitor: borrarlo de `MONITORS` **y** de la UI de Kuma (el sync no borra nada).

## Push URLs

- Una push URL es `https://status.ops.autoflex.app/api/push/<token>`: quien la tiene puede marcar
  el monitor como up o down. Son secretos: viven solo en `~/.config/deco/kuma-push.env` (chmod 600),
  en los `.env` locales y en los `.env` de los droplets. No van a GitHub y los scripts no las
  imprimen.
- Los scripts agregan `status=up|down`, `msg` (corto) y, en el deep, `ping` (ms de Hatchet):
  `curl -G <url> --data-urlencode status=... --data-urlencode msg=...`.
- El token lo genera `kuma_sync.py` al crear el monitor (32 caracteres, `secrets`) y no cambia
  después. Para rotarlo: en la UI, editar el monitor → *Reset Token* → guardar; después
  `kuma_sync.py` (reescribe `kuma-push.env`), `apply-push-urls.sh` y `push-env.sh` del stack.

## Deep check

`deep-check.sh` corre en cada droplet de Deco (`deco-deep-check.timer`, cada 5 min,
`RandomizedDelaySec=30s`, `User=deploy`). Hace `/health/deep` desde adentro del contenedor `api`
(igual que `deploy.sh`) y hace push con `status=up` y `msg=<versión> | db <ms> | hatchet <ms>`.
Si falla, reintenta una vez a los 20 s y, si vuelve a fallar, manda un solo `status=down` con el
error. Si `/srv/deco/.env` no tiene `DEEP_PUSH_URL`, sale sin error.

```bash
./infra/scripts/install-deep-check.sh prod          # instalar o actualizar (corre uno al final)
ssh deploy@<ip> 'journalctl -u deco-deep-check.service -n 20 -o cat'
```

## Backup de la config de Kuma

No tiene. La configuración se recrea con `kuma_sync.py` en una instancia vacía (después de crear
el usuario admin a mano). Lo que se pierde es el historial de heartbeats y los tokens de push: con
tokens nuevos hay que repetir "Primera vez" desde `apply-push-urls.sh`.
