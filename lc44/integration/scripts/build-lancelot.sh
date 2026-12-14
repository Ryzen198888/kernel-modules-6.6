#!/usr/bin/env bash
# Reconstructable Kbuild equivalent of the MediaTek config generator.
set -Eeuo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
SOURCE_ROOT=${SOURCE_ROOT:-"$ROOT/active/lancelot"}
OUT_ROOT=${OUT_ROOT:-"$ROOT/scratch/lancelot"}
CLANG_DIR=${CLANG_DIR:-"$ROOT/tools/clang-r510928"}
JOBS=${JOBS:-8}
STAGE=${1:-kernel}
KERNEL="$SOURCE_ROOT/kernel-6.6"
DEVICE="$SOURCE_ROOT/kernel_device_modules-6.6"
OUT="$OUT_ROOT/kernel-6.6"
mkdir -p "$OUT" "$ROOT/reports/logs"
exec > >(tee "$ROOT/reports/logs/lancelot-${STAGE}-$(date -u +%Y%m%dT%H%M%SZ).log") 2>&1
trap 'rc=$?; printf "Stage %s exited %s at %s\n" "$STAGE" "$rc" "$(date -u +%FT%TZ)"' EXIT
export PATH="$CLANG_DIR/bin:/usr/sbin:$PATH"
export KBUILD_BUILD_USER=lancelot-bringup KBUILD_BUILD_HOST=linux
export KBUILD_BUILD_TIMESTAMP="$(git -C "$KERNEL" show -s --format=%cD HEAD)"
export SOURCE_DATE_EPOCH="$(git -C "$KERNEL" show -s --format=%ct HEAD)"
export KBUILD_BUILD_VERSION=1
export KERNEL_SRC="$KERNEL" OUT_DIR="$OUT"
export DEVICE_MODULES_REL_DIR=../kernel_device_modules-6.6
export DEVICE_MODULES_PATH="$DEVICE"
export KCONFIG_EXT_PREFIX="$DEVICE/"
[[ -x "$CLANG_DIR/bin/clang" ]] || { echo 'Missing pinned Clang; see BUILD.md'; exit 1; }
"$CLANG_DIR/bin/clang" --version
[[ $("$CLANG_DIR/bin/clang" --version) == *r510928* ]] || { echo 'Expected Android Clang r510928'; exit 1; }
[[ $(df -PB1 "$OUT" | awk 'NR==2 {print $4}') -gt 16106127360 ]] || { echo '15 GiB storage reserve reached'; exit 1; }
# Freeze source/config/compiler identities before release build stages.
# configure/kernel may run during board-only development; their inputs are
# captured in logs and must be rerun against the final lock before validation.
python3 "$ROOT/scripts/verify-lancelot-inputs.py" "$STAGE" "$SOURCE_ROOT" "$OUT" "$CLANG_DIR"
km() {
  make -C "$KERNEL" O="$OUT" ARCH=arm64 LLVM=1 LLVM_IAS=1 -j"$JOBS" \
    KCONFIG_EXT_PREFIX="$KCONFIG_EXT_PREFIX" \
    DEVICE_MODULES_REL_DIR="$DEVICE_MODULES_REL_DIR" \
    DEVICE_MODULES_PATH="$DEVICE_MODULES_PATH" \
    DEVCIE_MODULES_INCLUDE="-I$DEVICE/include" \
    KCFLAGS=-D__ANDROID_COMMON_KERNEL__ "$@"
}
case "$STAGE" in
  configure)
    km gki_defconfig
    KCONFIG_CONFIG="$OUT/.config" "$KERNEL/scripts/kconfig/merge_config.sh" -m -O "$OUT" \
      "$OUT/.config" "$DEVICE/arch/arm64/configs/mgk_64_k66_defconfig" \
      "$DEVICE/kernel/configs/mt6768_overlay.config" \
      "$DEVICE/kernel/configs/vendor/xiaomi.config" \
      "$DEVICE/kernel/configs/vendor/lancelot.config" "$DEVICE/kernel/configs/sign.config"
    km olddefconfig
    ;;
  kernel) km Image Image.gz Image.lz4 modules ;;
  device)
    # The selected r56p0 platform DT contains an MGM phandle. Its standalone
    # Kbuild target is omitted by the vendor Mali wrapper, but kbase defers
    # probe until this provider has registered and populated drvdata.
    mgm=../kernel_device_modules-6.6/drivers/gpu/mediatek/gpu_mali/mali_valhall/mali-r56p0/drivers/base/arm
    km M="$mgm" CONFIG_MALI_BASE_MODULES=y CONFIG_MALI_MEMORY_GROUP_MANAGER=y modules
    km KBUILD_EXTRA_SYMBOLS="$OUT_ROOT/kernel_device_modules-6.6/$mgm/Module.symvers" \
      M=../kernel_device_modules-6.6 modules
    ;;
  dtbs)
    km dtstree=../kernel_device_modules-6.6/arch/arm64/boot/dts \
      mediatek/mt6768.dtb mediatek/lancelot.dtb
    ;;
  connectivity)
    # Physical MT6768 connac1x selection, not the generic multi-SoC list.
    symvers="$OUT_ROOT/kernel_device_modules-6.6/Module.symvers"
    for rel in common wlan/adaptor/build/connac1x; do
      module="../vendor/mediatek/kernel_modules/connectivity/$rel"
      km M="$module" MTK_PLATFORM=mt6768 TARGET_BUILD_VARIANT=user KBUILD_EXTRA_SYMBOLS="$symvers" modules
      symvers="$symvers $OUT_ROOT/vendor/mediatek/kernel_modules/connectivity/$rel/Module.symvers"
    done
    km M=../vendor/mediatek/kernel_modules/connectivity/wlan/core/gen4m \
      SEGMENT=SP MODULE_NAME=wlan_drv_gen4m_6768 TARGET_BUILD_VARIANT=user \
      DRIVER_BUILD_DATE="$(date -u -d "@$SOURCE_DATE_EPOCH" +%Y%m%d%H%M%S)" \
      KBUILD_EXTRA_SYMBOLS="$symvers" modules
    for rel in bt/mt66xx/wmt gps/gps_stp fmradio/Build/mt6631_6635; do
      km M="../vendor/mediatek/kernel_modules/connectivity/$rel" BT_PLATFORM=connac1x \
        MTK_PLATFORM=mt6768 TARGET_BUILD_VARIANT=user KBUILD_EXTRA_SYMBOLS="$symvers" modules
    done
    ;;
  install)
    stage="$OUT_ROOT/install"
    km INSTALL_MOD_PATH="$stage" INSTALL_MOD_STRIP=1 modules_install
    km M=../kernel_device_modules-6.6 INSTALL_MOD_PATH="$stage" INSTALL_MOD_DIR=extra INSTALL_MOD_STRIP=1 modules_install
    for rel in common wlan/adaptor/build/connac1x wlan/core/gen4m bt/mt66xx/wmt gps/gps_stp fmradio/Build/mt6631_6635; do
      options=()
      if [[ "$rel" == wlan/core/gen4m ]]; then
        options+=(SEGMENT=SP MODULE_NAME=wlan_drv_gen4m_6768
          "DRIVER_BUILD_DATE=$(date -u -d "@$SOURCE_DATE_EPOCH" +%Y%m%d%H%M%S)")
      fi
      km M="../vendor/mediatek/kernel_modules/connectivity/$rel" "${options[@]}" \
        BT_PLATFORM=connac1x MTK_PLATFORM=mt6768 TARGET_BUILD_VARIANT=user INSTALL_MOD_STRIP=1 \
        INSTALL_MOD_PATH="$stage" INSTALL_MOD_DIR=extra modules_install
    done
    release=$(cat "$OUT/include/config/kernel.release")
    depmod -b "$stage" -a "$release"
    ;;
  *) echo 'Usage: build-lancelot.sh configure|kernel|device|dtbs|connectivity|install'; exit 2 ;;
esac
