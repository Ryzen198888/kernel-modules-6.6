#!/system/bin/sh
# Init owns this service; it never inherits an adb shell or its descriptors.
# Fixed 300s watchdog wrapper in the service; no root, Binder calls or USB writes.
set -u
umask 077
run=$1
case "$run" in ''|*[!a-zA-Z0-9-]*) exit 64;; esac
[ ${#run} -le 48 ] || exit 64
IFS= read -r boot < /proc/sys/kernel/random/boot_id || exit 65
base=/data/local/tmp/lc-evidence
dir=$base/$run-$boot
# /data/local/tmp is init-managed, encrypted and shell_data_file. Creation
# below it belongs to shell, whose existing policy permits write/add_name.
# Both independent services can race to create the same private base.
mkdir -m 700 "$base" 2>/dev/null || :
[ -d "$base" ] && [ ! -L "$base" ] || exit 66
[ "$(stat -c '%u:%a' "$base")" = '2000:700' ] || exit 66
mkdir -m 700 "$dir" || exit 67
file=$dir/heartbeat.txt
printf 'LC_USER_START run=%s boot=%s uid=%s\n' "$run" "$boot" "$(id -u)" > "$file"
toybox timeout 2 toybox fsync "$file" "$dir" "$base" /data/local/tmp || exit 68
seq=0
while [ "$seq" -lt 150 ]; do
    IFS=' ' read -r uptime rest < /proc/uptime || exit 69
    printf 'LC_USER run=%s boot=%s seq=%s uptime=%s\n' "$run" "$boot" "$seq" "$uptime" >> "$file"
    # Properties do not make Binder calls. A PID/property is not service progress.
    for name in adbd logd zygote surfaceflinger; do
        value=$(toybox timeout 1 getprop init.svc.$name 2>&1)
        printf 'INIT name=%s rc=%s value=%s\n' "$name" "$?" "$value" >> "$file"
    done
    # Own logs remain useful even when logd/adbd/Binder are stuck. Capture PID
    # start ticks and state where existing DAC/SELinux permits; retain failures.
    for name in adbd logd system_server surfaceflinger; do
        pids=$(toybox timeout 1 pidof "$name" 2>/dev/null)
        printf 'TASK name=%s rc=%s pids=%s\n' "$name" "$?" "$pids" >> "$file"
        for pid in $pids; do
            case "$pid" in *[!0-9]*|'') continue;; esac
            toybox timeout 1 head -c 2048 /proc/$pid/stat >> "$file" 2>&1
            printf '\nSTAT_RC=%s\n' "$?" >> "$file"
        done
    done
    if [ $((seq % 5)) -eq 0 ]; then
        printf 'INTERRUPTS\n' >> "$file"
        toybox timeout 1 head -c 16384 /proc/interrupts >> "$file" 2>&1
        printf '\nIRQ_RC=%s\n' "$?" >> "$file"
        for state in /sys/class/udc/*/state /sys/module/lc_evidence/parameters/token; do
            printf 'READ path=%s\n' "$state" >> "$file"
            toybox timeout 1 head -c 128 "$state" >> "$file" 2>&1
            printf '\nREAD_RC=%s\n' "$?" >> "$file"
        done
    fi
    # Per-file fsync, never a global sync. Stop on failure; missing evidence is
    # UNKNOWN. Whole-service timeout bounds probes and storage stalls as possible.
    toybox timeout 2 toybox fsync "$file" || exit 70
    # This marker means the preceding fsync returned, not that future bytes did.
    printf 'LC_USER_SYNC seq=%s\n' "$seq" >> "$file"
    seq=$((seq + 1))
    sleep 2
done
printf 'LC_USER_END run=%s boot=%s samples=%s\n' "$run" "$boot" "$seq" >> "$file"
toybox timeout 2 toybox fsync "$file"
