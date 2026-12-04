#!/bin/sh
set -eu
umask 027
task_id=${1:?task_id_required}
case "$task_id" in *[!a-f0-9-]*) exit 2;; esac
[ ${#task_id} -eq 36 ] || exit 2
timeout 270s docker run --rm --network fc27-cloud-net --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=64m --cap-drop ALL \
  --security-opt no-new-privileges --group-add 11028 \
  --mount type=bind,src=/etc/fc27-cloud/fc27.env,dst=/run/secrets/fc27.env,readonly \
  --mount type=bind,src=/var/lib/fc27-gallery,dst=/var/lib/fc27-gallery \
  --mount type=bind,src=/opt/fc27-gallery,dst=/opt/fc27-gallery,readonly \
  --mount type=bind,src=/opt/fc27-cloud-browser/storefront_monitor.py,dst=/usr/local/bin/storefront_monitor.py,readonly \
  --entrypoint python3 fc27-cloud-session:1 /opt/fc27-gallery/runner.py \
  "/var/lib/fc27-gallery/jobs/$task_id.json"
