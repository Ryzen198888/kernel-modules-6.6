#!/usr/bin/env bash
# Use the pinned kernel output and the existing two detached module worktrees.
set -euo pipefail
cd "$(dirname "$0")/.."
D=active/lc28-drm-compat/kernel_device_modules-6.6/drivers/gpu/drm/mediatek/mediatek_v2
S=active/lc31-led/kernel_device_modules-6.6
B=active/lancelot/kernel_device_modules-6.6
O=scratch/lc32-preparation-20261213
export PATH="$PWD/tools/clang-r510928/bin:/usr/sbin:$PATH"
sha256sum -c "$O/build-inputs.sha256"
test "$(git -C active/lancelot/kernel-6.6 rev-parse HEAD)" = 9e7deb2ef4217411a0bad8d55e87e8df450eb370
for src in "$S" active/lc28-drm-compat/kernel_device_modules-6.6; do
    test "$(git -C "$src" rev-parse HEAD)" = e9e26e8bff5df2e3f4b6cf9d39dcf7b80bdeaca6
    ! git -C "$src" symbolic-ref -q HEAD || exit 1
    git -C "$src" diff --check
done
if [[ ${1:-} != --reuse-drm ]]; then
    bash scratch/lc28-legacy-hwc-abi-20261212/build-drm.sh
fi
llvm-strip --strip-debug -o "$O/mediatek_drm.ko" "$D/mediatek-drm.ko"
mkdir -p "$O"/drivers/{leds,oem}
cp "$S/drivers/leds/leds-mtk-disp.c" "$O/drivers/leds/"
cp "$S/drivers/oem/misc.h" "$O/drivers/oem/"
awk '$3 !~ /\/mediatek-drm$/' scratch/lancelot-seventh-20261210/cmdq-external-Module.symvers > "$O/providers.symvers"
cat "$D/Module.symvers" >> "$O/providers.symvers"
test "$(grep -cw mtk_drm_get_primary_backlight_id "$O/providers.symvers")" = 1
printf '%s\n' 'obj-m += drivers/leds/leds-mtk-disp.o' "subdir-ccflags-y += -I$PWD/$B/include -I$PWD/$B/drivers/video/backlight -I$PWD/$S/drivers/leds" > "$O/Makefile"
make -C active/lancelot/kernel-6.6 O="$PWD/scratch/lancelot/kernel-6.6" M="$PWD/$O" ARCH=arm64 LLVM=1 KBUILD_EXTRA_SYMBOLS="$PWD/$O/providers.symvers" -j2 modules
llvm-objdump -dr --disassemble-symbols=led_disp_probe,led_disp_set "$O/drivers/leds/leds-mtk-disp.ko" > "$O/led-disassembly.txt"
