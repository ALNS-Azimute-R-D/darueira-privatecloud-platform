#!/usr/bin/env bash
# Off-machine encrypted backup to the Qosmio notebook (docs/runbooks/backup-and-disk-migration.md).
# Run it in YOUR terminal: gpg asks for the passphrase (never stored anywhere) and ssh/rsync may ask
# for the Qosmio password. Nothing is written in clear text outside the local staging dir, which is
# removed at the end unless KEEP_STAGING=1.
#
# Usage: scripts/backup_offsite_qosmio.sh [STATE_DIR] [PV_DIR]
#   STATE_DIR  default: newest ~/Backups/darueira-platform-state/<timestamp>   (make backup-state)
#   PV_DIR     default: newest ~/Backups/darueira-platform/<timestamp>         (make backup-pvc)
# Env: QOSMIO=user@host (default nascimento@192.168.178.37), DEST=/home/backup-nb-principal/darueira-platform
set -euo pipefail
QOSMIO=${QOSMIO:-nascimento@192.168.178.37}
DEST=${DEST:-/home/backup-nb-principal/darueira-platform}
BK=$HOME/Backups
STATE_DIR=${1:-$(ls -d "$BK"/darueira-platform-state/2*/ | tail -1)}
PV_DIR=${2:-$(ls -d "$BK"/darueira-platform/2*/ | tail -1)}
STATE_DIR=${STATE_DIR%/}; PV_DIR=${PV_DIR%/}
STAGE=$BK/offsite-staging/$(date +%Y%m%d-%H%M%S)
EXTRA=("$BK"/darueira-platform-state/*.dump "$BK"/darueira-platform-state/temporal-pre-upgrade)

command -v gpg >/dev/null || { echo "gpg missing"; exit 1; }
mkdir -p "$STAGE"; chmod 700 "$STAGE"
echo "state : $STATE_DIR"; echo "pv    : $PV_DIR"; echo "stage : $STAGE"; echo "dest  : $QOSMIO:$DEST"

enc() { # name, paths... -> $STAGE/name.tar.gpg ; gpg prompts for the passphrase twice (typed by you)
  local name=$1; shift
  echo "==> encrypting $name"
  tar -C / -cf - "${@/#\//}" | gpg --symmetric --cipher-algo AES256 --compress-algo none -o "$STAGE/$name.tar.gpg"
}
read -rsp "Passphrase check: you will type it for each archive (use the same one). Enter to continue " _; echo
enc state "$STATE_DIR" "${EXTRA[@]}"
enc pv "$PV_DIR"
( cd "$STAGE" && sha256sum ./*.gpg > SHA256SUMS )

echo "==> creating remote dir and copying"
ssh "$QOSMIO" "mkdir -p '$DEST/$(basename "$STAGE")'"
rsync -ah --partial --info=progress2 "$STAGE"/ "$QOSMIO:$DEST/$(basename "$STAGE")/"
echo "==> verifying checksums on the Qosmio"
ssh "$QOSMIO" "cd '$DEST/$(basename "$STAGE")' && sha256sum -c SHA256SUMS"

[ "${KEEP_STAGING:-0}" = 1 ] || rm -rf "$STAGE"
cat <<EOF
Done. Restore test (do it once, on any machine):
  gpg -d state.tar.gpg | tar -tf - | head      # asks the passphrase; lists the contents
Keep the passphrase OUTSIDE this laptop and outside the cluster (password manager / paper).
EOF
