#!/system/bin/sh
set -u
umask 077
run=$1
case "$run" in ''|*[!a-zA-Z0-9-]*) exit 64;; esac
[ ${#run} -le 48 ] || exit 64
IFS= read -r boot < /proc/sys/kernel/random/boot_id || exit 65
base=/data/local/tmp/lc-evidence
dir=$base/$run-$boot-logcat
# /data/local/tmp is init-managed, encrypted and shell_data_file. Creation
# below it belongs to shell, whose existing policy permits write/add_name.
# Both independent services can race to create the same private base.
mkdir -m 700 "$base" 2>/dev/null || :
[ -d "$base" ] && [ ! -L "$base" ] || exit 66
[ "$(stat -c '%u:%a' "$base")" = '2000:700' ] || exit 66
mkdir -m 700 "$dir" || exit 67
printf 'LC_LOG_START run=%s boot=%s\n' "$run" "$boot" > "$dir/identity.txt"
toybox timeout 2 toybox fsync "$dir/identity.txt" "$dir" "$base" /data/local/tmp || exit 68
# Existing authenticated-shell access; independent init service lifetime.
# 8 x 1024KiB + per-entry rotation overshoot. Existing files never reused.
# Kernel buffer availability must be checked in output, not assumed.
# logcat writes aren't fsynced: abrupt-reset tail durability isn't guaranteed.
exec toybox timeout 300 logcat -b all -v monotonic -v usec -v printable -v uid -f "$dir/logcat" -r 1024 -n 7
