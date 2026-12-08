#!/usr/bin/env bash
# Autoriza la clave del CI (GitHub Actions) en el usuario `deploy` del droplet de un ambiente.
# Idempotente: si la clave ya está, no la duplica.
#
# Uso: ./infra/scripts/install-ci-key.sh <prod|test>
# Usa SOLO la clave pública (~/.ssh/deco_ci.pub, o CI_PUBKEY=<ruta>). La privada va como
# secret DEPLOY_SSH_KEY del environment en GitHub y nunca pasa por este script.
#
# La línea queda con comentario `deco-ci` y sin forwarding (agent, puertos, X11): el CI
# solo necesita ssh/rsync/scp.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=infra/scripts/lib/env.sh
. "$ROOT/infra/scripts/lib/env.sh" "${1:-}"

PUBKEY="${CI_PUBKEY:-$HOME/.ssh/deco_ci.pub}"
case "$PUBKEY" in
  *.pub) ;;
  *) echo "CI_PUBKEY tiene que ser una clave pública (.pub): $PUBKEY" >&2; exit 1 ;;
esac
[ -f "$PUBKEY" ] || { echo "Falta $PUBKEY (ssh-keygen -t ed25519 -C deco-ci -f ~/.ssh/deco_ci)" >&2; exit 1; }
ssh-keygen -lf "$PUBKEY" >/dev/null || { echo "$PUBKEY no es una clave pública válida" >&2; exit 1; }

echo "== [$DECO_ENV] Clave del CI en deploy@$HOST"
# La clave pública (tipo y datos, sin el comentario local) viaja por stdin.
awk '{print $1, $2}' "$PUBKEY" | ssh deploy@"$HOST" '
  set -euo pipefail
  read -r ktype kdata
  [ -n "$kdata" ] || { echo "clave vacía" >&2; exit 1; }
  install -d -m 700 ~/.ssh
  touch ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys
  if awk -v k="$kdata" "{for (i = 1; i <= NF; i++) if (\$i == k) found = 1} END {exit !found}" ~/.ssh/authorized_keys; then
    echo "ya estaba autorizada (sin cambios)"
  else
    printf "no-agent-forwarding,no-port-forwarding,no-X11-forwarding %s %s deco-ci\n" "$ktype" "$kdata" >> ~/.ssh/authorized_keys
    echo "agregada"
  fi
  echo "Claves deco-ci en authorized_keys:"
  grep -F "$kdata" ~/.ssh/authorized_keys | ssh-keygen -lf -
'
