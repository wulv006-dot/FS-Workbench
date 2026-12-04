#!/bin/sh
set -eu
umask 027
task_id=${1:?task_id_required}
case "$task_id" in *[!a-f0-9-]*) exit 2;; esac
[ ${#task_id} -eq 36 ] || exit 2
exec timeout 270s runuser -u fc27chrome -g fc27chrome -G fc27cloud -- \
  /opt/python39/bin/python3 -B /opt/fc27-gallery/runner.py \
  "/var/lib/fc27-gallery/jobs/$task_id.json"
