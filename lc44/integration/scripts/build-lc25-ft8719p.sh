#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Focused FT8719P build. Reuses prepared kernel, no configuration/image mutation.
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
DEVICE="$ROOT/active/lancelot-ft8719p/kernel_device_modules-6.6"
NOTIFY="$ROOT/scratch/lc25-ft8719p-notifier"
TOUCH="$ROOT/scratch/lc24-ft8719p/source/drivers/input/touchscreen/focaltech_spi"
export PATH="$ROOT/tools/clang-r510928/bin:$PATH"
[[ $(clang --version) == *r510928* ]] || exit 1
# These are small staged source files, never complete kernel/output copies.
mkdir -p "$NOTIFY" "$TOUCH"
for member in mtk_disp_notify.c mtk_disp_notify.h mtk_log.h; do
  # Existing staging can use source symlinks; preserve those links.
  if [[ -L "$NOTIFY/$member" ]]; then
    cmp -- "$NOTIFY/$member" "$DEVICE/drivers/gpu/drm/mediatek/mediatek_v2/$member"
  else
    cp -- "$DEVICE/drivers/gpu/drm/mediatek/mediatek_v2/$member" "$NOTIFY/$member"
  fi
done
cat > "$NOTIFY/Makefile" <<EOF
obj-m += mtk_disp_notify.o
ccflags-y += -I$DEVICE/drivers/misc/mediatek/include/mt-plat
ccflags-y += -I$DEVICE/drivers/misc/mediatek/mme
EOF
for member in "$DEVICE/drivers/input/touchscreen/focaltech_spi/"*.c \
              "$DEVICE/drivers/input/touchscreen/focaltech_spi/"*.h \
              "$DEVICE/drivers/input/touchscreen/focaltech_spi/Makefile" \
              "$DEVICE/drivers/input/touchscreen/focaltech_spi/Kconfig"; do
  cp -- "$member" "$TOUCH/"
done
cp -a -- "$DEVICE/drivers/input/touchscreen/focaltech_spi/include" "$TOUCH/"
km() {
  make -C "$ROOT/active/lancelot/kernel-6.6" \
    O="$ROOT/scratch/lancelot/kernel-6.6" ARCH=arm64 LLVM=1 LLVM_IAS=1 -j4 \
    DEVICE_MODULES_PATH="$DEVICE" DEVCIE_MODULES_INCLUDE="-I$DEVICE/include" \
    KCFLAGS=-D__ANDROID_COMMON_KERNEL__ "$@"
}
km M="$NOTIFY" modules
km M="$TOUCH" CONFIG_TOUCHSCREEN_FOCALTECH_FT8719P=m \
  KBUILD_EXTRA_SYMBOLS="$NOTIFY/Module.symvers $ROOT/scratch/lancelot/kernel_device_modules-6.6/drivers/input/touchscreen/Module.symvers $ROOT/scratch/lancelot/kernel_device_modules-6.6/drivers/oem/hqsysfs/Module.symvers" modules
/usr/sbin/modinfo "$NOTIFY/mtk_disp_notify.ko"
/usr/sbin/modinfo "$TOUCH/focaltech_ft8719p.ko"
