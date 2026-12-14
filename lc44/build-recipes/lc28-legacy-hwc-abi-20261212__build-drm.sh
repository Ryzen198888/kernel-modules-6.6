#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=/home/justablock/Dev/android/lancelot_workspace/ports/6.6-kernel
DEVICE="$ROOT/active/lc28-drm-compat/kernel_device_modules-6.6"
KERNEL="$ROOT/active/lancelot/kernel-6.6"
OUT="$ROOT/scratch/lancelot/kernel-6.6"
export PATH="$ROOT/tools/clang-r510928/bin:/usr/sbin:$PATH"
export KBUILD_BUILD_USER=lancelot-bringup KBUILD_BUILD_HOST=linux KBUILD_BUILD_VERSION=1
export KBUILD_BUILD_TIMESTAMP="$(git -C "$KERNEL" show -s --format=%cD HEAD)"
export SOURCE_DATE_EPOCH="$(git -C "$KERNEL" show -s --format=%ct HEAD)"
export KERNEL_SRC="$KERNEL" OUT_DIR="$OUT" DEVICE_MODULES_PATH="$DEVICE"
export DEVICE_MODULES_REL_DIR="../../lc28-drm-compat/kernel_device_modules-6.6"
export KCONFIG_EXT_PREFIX="$DEVICE/"
args=(-C "$KERNEL" O="$OUT" ARCH=arm64 LLVM=1 LLVM_IAS=1 -j6)
args+=(KCONFIG_EXT_PREFIX="$KCONFIG_EXT_PREFIX" DEVICE_MODULES_REL_DIR="$DEVICE_MODULES_REL_DIR")
args+=(DEVICE_MODULES_PATH="$DEVICE" DEVCIE_MODULES_INCLUDE="-I$DEVICE/include")
args+=(KBUILD_EXTRA_SYMBOLS="$ROOT/scratch/lc28-legacy-hwc-abi-20261212/normalized-Module.symvers")
args+=(LINUXINCLUDE="-I$DEVICE/include -I$DEVICE/include/uapi $(sed -n 's/^savedcmd_[^:]* := .* -nostdinc //p' "$ROOT/scratch/lancelot/kernel_device_modules-6.6/drivers/gpu/drm/mediatek/mediatek_v2/.mtk_drm_plane.o.cmd" | sed 's/ -D__KERNEL__.*//')")
args+=(KCFLAGS=-D__ANDROID_COMMON_KERNEL__ M="$DEVICE/drivers/gpu/drm/mediatek/mediatek_v2" mediatek-drm.ko)
make "${args[@]}"
