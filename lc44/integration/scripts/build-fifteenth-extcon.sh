#!/usr/bin/env bash
set -Eeuo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
SOURCE_ROOT="$ROOT/active/lancelot"
DEVICE="$SOURCE_ROOT/kernel_device_modules-6.6"
KERNEL="$SOURCE_ROOT/kernel-6.6"
OUT="$ROOT/scratch/lancelot/kernel-6.6"
CLANG_DIR="$ROOT/tools/clang-r510928"
export PATH="$CLANG_DIR/bin:/usr/sbin:$PATH"
export KBUILD_BUILD_USER=lancelot-bringup KBUILD_BUILD_HOST=linux KBUILD_BUILD_VERSION=1
export KBUILD_BUILD_TIMESTAMP="$(git -C "$KERNEL" show -s --format=%cD HEAD)"
export SOURCE_DATE_EPOCH="$(git -C "$KERNEL" show -s --format=%ct HEAD)"
export KERNEL_SRC="$KERNEL" OUT_DIR="$OUT" DEVICE_MODULES_REL_DIR=../kernel_device_modules-6.6
export DEVICE_MODULES_PATH="$DEVICE" KCONFIG_EXT_PREFIX="$DEVICE/"
export LANCELOT_SOURCE_LOCK="$ROOT/manifests/lancelot-fifteenth-sources.lock.json"
python3 "$ROOT/scripts/verify-lancelot-inputs.py" device "$SOURCE_ROOT" "$OUT" "$CLANG_DIR"
make -C "$KERNEL" O="$OUT" ARCH=arm64 LLVM=1 LLVM_IAS=1 -j10 \
 KCONFIG_EXT_PREFIX="$KCONFIG_EXT_PREFIX" DEVICE_MODULES_REL_DIR="$DEVICE_MODULES_REL_DIR" \
 DEVICE_MODULES_PATH="$DEVICE_MODULES_PATH" DEVCIE_MODULES_INCLUDE="-I$DEVICE/include" \
 KBUILD_EXTRA_SYMBOLS="$ROOT/scratch/lancelot-seventh-20261210/cmdq-external-Module.symvers" \
 KCFLAGS=-D__ANDROID_COMMON_KERNEL__ M=../kernel_device_modules-6.6 \
 drivers/misc/mediatek/extcon/extcon-mtk-usb.ko
