#!/bin/bash
set -euo pipefail

device=/dev/zram0
sysfs=/sys/block/zram0
size=2147483648
state=/run/fs-zram-2g.swappiness
p0_units=(nginx.service auth-portal.service fc27-cloud-api.service fc27-cloud-worker.service
          dc-proxy-fs.service dc-proxy.service fc-pricing-v3.service fs-order-session.service)

fail() {
    echo "zram-2g: $*" >&2
    exit 1
}

active() {
    awk -v device="$device" '$1 == device {found = 1} END {exit !found}' /proc/swaps
}

protect_pid() {
    local name=$1 pid=$2 cgroup setting
    [[ $pid =~ ^[1-9][0-9]*$ ]] || fail "$name has no running main process"
    cgroup=$(awk -F: '$2 ~ /(^|,)memory(,|$)/ {print $3; exit}' "/proc/$pid/cgroup")
    [[ $cgroup == /* && $cgroup != / ]] || fail "$name has no dedicated v1 memory cgroup"
    setting="/sys/fs/cgroup/memory$cgroup/memory.swappiness"
    if [[ $(cat "$setting") != 0 ]]; then
        printf '0\n' > "$setting" || fail "$name rejected memory.swappiness=0"
    fi
    [[ $(cat "$setting") == 0 ]] || fail "$name did not retain memory.swappiness=0"
}

start() {
    local unit main_pid
    if [[ ! -e $state ]]; then
        if active; then
            fail "$device is already managed outside this unit"
        fi
    fi

    for unit in "${p0_units[@]}"; do
        main_pid=$(systemctl show -p MainPID "$unit")
        protect_pid "$unit" "${main_pid#MainPID=}"
    done
    protect_pid fc27-cloud-browser "$(docker inspect --format '{{.State.Pid}}' fc27-cloud-browser)"

    if active; then
        [[ $(cat "$sysfs/disksize") == "$size" ]] || fail "active $device has unexpected size"
        sysctl -w vm.swappiness=10
        return
    fi
    modprobe zram
    [[ -b $device ]] || udevadm settle --exit-if-exists="$device"
    [[ -b $device ]] || fail "$device is missing"
    if [[ ! -e $state ]]; then
        [[ $(cat "$sysfs/disksize") == 0 ]] || fail "$device already has a filesystem or another owner"
        sysctl -n vm.swappiness > "$state"
    elif [[ $(cat "$sysfs/disksize") != 0 ]]; then
        printf '1\n' > "$sysfs/reset"
    fi
    printf '%s\n' "$size" > "$sysfs/disksize"
    if ! mkswap "$device" || ! sysctl -w vm.swappiness=10 || ! swapon -p 100 "$device"; then
        stop
        fail 'could not activate compressed swap'
    fi
}

stop() {
    [[ -e $state ]] || return 0
    if active; then
        swapoff "$device"
    fi
    if [[ -e $sysfs/disksize && $(cat "$sysfs/disksize") != 0 ]]; then
        printf '1\n' > "$sysfs/reset"
    fi
    sysctl -w "vm.swappiness=$(cat "$state")"
    rm -f -- "$state"
}

case ${1:-} in
    start) start ;;
    stop) stop ;;
    *) fail 'usage: fs-zram-setup.sh {start|stop}' ;;
esac
