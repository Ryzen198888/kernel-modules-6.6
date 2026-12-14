#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
root=$PWD
device=$root/active/lancelot-ft8719p/kernel_device_modules-6.6
stage=$root/scratch/lc42-touch-20261213
out=$stage/ft-build
export PATH="$root/tools/clang-r510928/bin:$PATH"
[[ $(clang --version) == *r510928* ]]
[[ $(git -C "$device" rev-parse HEAD) == e9e26e8bff5df2e3f4b6cf9d39dcf7b80bdeaca6 ]]
[[ $(git -C active/lancelot/kernel-6.6 rev-parse HEAD) == 9e7deb2ef4217411a0bad8d55e87e8df450eb370 ]]
mkdir -p "$out"
cp "$device/lc42/focaltech_spi/"{*.c,*.h,Makefile} "$out/"
make -C "$root/active/lancelot/kernel-6.6" O="$root/scratch/lancelot/kernel-6.6" ARCH=arm64 LLVM=1 LLVM_IAS=1 -j4 \
  DEVICE_MODULES_PATH="$device" LC42_PANEL="$stage/panel" KCFLAGS=-D__ANDROID_COMMON_KERNEL__ \
  M="$out" CONFIG_TOUCHSCREEN_FOCALTECH_FT8719P=m \
  KBUILD_EXTRA_SYMBOLS="$stage/panel/Module.symvers $root/scratch/lancelot/kernel_device_modules-6.6/drivers/oem/hqsysfs/Module.symvers" modules
/usr/sbin/modinfo "$out/focaltech_ft8719p.ko"
