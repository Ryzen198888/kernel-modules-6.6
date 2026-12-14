#!/system/bin/sh
# Enter via shell_exec, then existing execute_no_trans for toolbox_exec.
exec /system/bin/toybox timeout 300 /system/bin/sh /system/etc/lc-evidence-userspace.sh "$1"
