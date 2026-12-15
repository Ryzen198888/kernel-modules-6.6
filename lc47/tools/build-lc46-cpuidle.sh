#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/tools/clang-r510928/bin:/usr/sbin:$PATH"
S=active/lc46-suspend
D=$PWD/active/lancelot/kernel_device_modules-6.6
O=$PWD/scratch/lc46-cpuidle-20261214
T=drivers/misc/mediatek/cpuidle
test "$(git -C "$S" rev-parse HEAD)" = 4b4308461ad922e739f1829227487f158f7e12e4
! git -C "$S" symbolic-ref -q HEAD || exit 1
git -C "$S" diff --check
git -C "$S" diff -- "$T" | cmp - patches/lc46-suspend-cpuidle-null-callback-20261214.patch
mkdir -p "$O/$T"
cp -r "$S/$T/". "$O/$T/"
awk '$3 !~ /\/cpuidle\/mtk_cpuidle$/' scratch/lancelot-seventh-20261210/cmdq-external-Module.symvers > "$O/providers.symvers"
printf '%s\n' "obj-m += $T/" "subdir-ccflags-y += -I$D/include" > "$O/Makefile"
make -C active/lancelot/kernel-6.6 O="$PWD/scratch/lancelot/kernel-6.6" M="$O" ARCH=arm64 LLVM=1 DEVICE_MODULES_PATH="$D" KBUILD_EXTRA_SYMBOLS="$O/providers.symvers" -j4 modules
llvm-strip --strip-debug -o "$O/mtk_cpuidle.ko" "$O/$T/mtk_cpuidle.ko"
modprobe --show-modversions "$O/mtk_cpuidle.ko" > "$O/imports"
llvm-objdump -dr --disassemble-symbols=mtk_enter_idle_state,init_module "$O/mtk_cpuidle.ko" > "$O/disassembly.txt"
