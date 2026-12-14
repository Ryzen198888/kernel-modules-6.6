#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/tools/clang-r510928/bin:/usr/sbin:$PATH"
S=active/lc39-temperature
D=$PWD/active/lancelot/kernel_device_modules-6.6
O=$PWD/scratch/lc39-temperature
T=drivers/misc/mediatek/thermal
test "$(git -C "$S" rev-parse HEAD)" = e9e26e8bff5df2e3f4b6cf9d39dcf7b80bdeaca6
! git -C "$S" symbolic-ref -q HEAD || exit 1
git -C "$S" diff --check
git -C "$S" diff -- "$T" | cmp - patches/lc39-battery-temperature-20261213.patch
mkdir -p "$O/$T"
cp -r "$S/$T/". "$O/$T/"
awk '$3 !~ /\/thermal_monitor$/' scratch/lancelot-seventh-20261210/cmdq-external-Module.symvers > "$O/providers.symvers"
cat > "$O/Makefile" <<EOF
obj-m += $T/
subdir-ccflags-y += -I$D/include
EOF
make -C active/lancelot/kernel-6.6 O="$PWD/scratch/lancelot/kernel-6.6" M="$O" ARCH=arm64 LLVM=1 DEVICE_MODULES_PATH="$D" KBUILD_EXTRA_SYMBOLS="$O/providers.symvers" -j6 modules
llvm-strip --strip-debug -o "$O/thermal_monitor.ko" "$O/$T/thermal_monitor.ko"
modprobe --show-modversions "$O/thermal_monitor.ko" > "$O/imports"
modprobe --show-modversions scratch/lc39-thermal-contract-20261213/thermal_monitor.ko > "$O/old-imports"
comm -3 <(sort "$O/old-imports") <(sort "$O/imports")
