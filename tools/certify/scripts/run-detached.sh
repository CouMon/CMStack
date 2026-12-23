#!/bin/sh
# Run only on the external Linux generator. One unit, one run, no automatic retries.
set -eu
if [ "$#" -lt 2 ]; then
    printf '%s\n' 'Usage: sh scripts/run-detached.sh LABEL --config client-main.json --suite main [other run-next arguments]' >&2
    exit 2
fi
label=$1
shift
case "$label" in
    ''|*[!a-zA-Z0-9_-]*) printf '%s\n' 'LABEL must contain only letters, digits, underscores and hyphens' >&2; exit 2 ;;
esac
if [ "${#label}" -gt 64 ]; then
    printf '%s\n' 'LABEL must be at most 64 characters' >&2
    exit 2
fi
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
unit="cmstack-cert-client-$label"
log="$root/control/$label.log"
if [ "$(systemctl show "$unit.service" -p LoadState --value)" != 'not-found' ]; then
    printf '%s\n' 'Unit already exists: inspect its state and evidence before starting another run' >&2
    exit 1
fi
umask 077
mkdir -p "$root/control"
# Do not overwrite or append another run's log if a label is reused.
(set -C; : > "$log")
python=$(command -v python3)
sudo -n systemd-run --unit="$unit" --service-type=exec --uid="$(id -un)" \
    --working-directory="$root" \
    --property="StandardOutput=append:$log" \
    --property="StandardError=append:$log" \
    --property=RemainAfterExit=yes --property=Restart=no \
    --setenv="PATH=$root/load-tools/bin:/usr/local/bin:/usr/bin:/bin" \
    --setenv=PYTHONUNBUFFERED=1 \
    "$python" -m tools.certify.client "$@"
systemctl show "$unit.service" -p ActiveState -p SubState -p MainPID -p Result -p ExecMainStatus
printf 'Log: %s\n' "$log"
