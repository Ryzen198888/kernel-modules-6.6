#!/usr/bin/env python3
"""Concrete binary FDT checks; no device or image modification."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess


def read_fdt(path):
    data = Path(path).read_bytes()
    header = struct.unpack('>10I', data[:40])
    if header[0] != 0xd00dfeed:
        raise ValueError(f'Not an FDT: {path}')
    strings = data[header[3]:header[3] + header[8]]
    pos = header[2]
    stack = []
    nodes = {}
    while True:
        token, = struct.unpack_from('>I', data, pos)
        pos += 4
        if token == 1:
            end = data.index(0, pos)
            stack.append(data[pos:end].decode())
            pos = (end + 4) & ~3
            nodes['/'.join(stack) or '/'] = {}
        elif token == 2:
            stack.pop()
        elif token == 3:
            size, offset = struct.unpack_from('>II', data, pos)
            pos += 8
            name = strings[offset:strings.index(0, offset)].decode()
            nodes['/'.join(stack) or '/'][name] = data[pos:pos + size]
            pos = (pos + size + 3) & ~3
        elif token == 4:
            continue
        elif token == 9:
            break
        else:
            raise ValueError(f'Unknown FDT token {token}')
    return nodes


def cells(data):
    return list(struct.unpack('>' + 'I' * (len(data) // 4), data))


def strings(data):
    return data.rstrip(b'\0').decode().split('\0')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent.parent)
    args = parser.parse_args()
    root = args.root.resolve()
    merged = root / 'scratch/lancelot/lancelot-merged.dtb'
    dt_dir = root / 'scratch/lancelot/kernel_device_modules-6.6/arch/arm64/boot/dts/mediatek'
    base, overlay = dt_dir / 'mt6768.dtb', dt_dir / 'lancelot.dtb'
    legacy = root / 'scratch/android-inputs/lineage24-reference.dtbo'
    nodes = read_fdt(merged)
    symbols = {name: strings(value)[0] for name, value in nodes['/__symbols__'].items()}
    phandles = {cells(p['phandle'])[0]: path for path, p in nodes.items() if 'phandle' in p}
    checks = []

    def check(name, actual, expected):
        checks.append({'name': name, 'actual': actual, 'expected': expected, 'pass': actual == expected})

    def property_at(symbol, prop, expected, kind='cells'):
        path = symbols.get(symbol, symbol)
        value = nodes[path].get(prop)
        actual = None if value is None else (strings(value) if kind == 'strings' else cells(value))
        check(f'{path}:{prop}', actual, expected)

    def phandle_at(symbol, prop, expected):
        path = symbols.get(symbol, symbol)
        value = nodes[path].get(prop)
        actual = phandles.get(cells(value)[0]) if value else None
        check(f'{path}:{prop} target', actual, symbols.get(expected, expected))

    property_at('/', 'compatible', ['xiaomi,lancelot', 'mediatek,MT6768'], 'strings')
    property_at('/', 'model', ['Xiaomi Redmi 9 (Lancelot)'], 'strings')
    for prop, val in [('size', [0, 0xd00000]), ('alignment', [0, 0x1000000]),
                      ('alloc-ranges', [0, 0x40000000, 0, 0x50000000])]:
        property_at('/reserved-memory/reserve-memory-scp_share', prop, val)
    check('SCP no-map', 'no-map' in nodes['/reserved-memory/reserve-memory-scp_share'], True)
    property_at('/odm/board_id', 'compatible', ['xiaomi,lancelot'], 'strings')
    for prop, pin in [('hw_id-gpios', 158), ('board_id2-gpios', 5), ('board_id3-gpios', 6)]:
        vals = cells(nodes['/odm/board_id'][prop])
        check(f'board ID {prop}', [phandles[vals[0]]] + vals[1:], [symbols['pio'], pin, 0])
    property_at('utos', 'microtrust,real-drv', [1])
    property_at('mgm', 'status', ['disabled'], 'strings')
    phandle_at('gpufreq', 'vgpu-supply', 'mt_pmic_vgpu_buck_reg')
    phandle_at('gpufreq', 'vsram_gpu-supply', 'mt_pmic_vsram_gpu_ldo_reg')
    for alias, target in [('mmc0','mmc0'), ('mmc1','mmc1')]:
        property_at('/aliases', alias, [symbols[target]], 'strings')
    for symbol in ['mmc0', 'mmc1']:
        check(f'{symbol} not disabled', strings(nodes[symbols[symbol]].get('status', b'okay\0'))[0] != 'disabled', True)
    phandle_at('mmc0', 'vmmc-supply', 'mt_pmic_vemc_ldo_reg')
    for sym, props in [('lancelot_charger', {'reg':[0x55], 'interrupts':[20,2,20,0], 'input-current-limit-microamp':[500000]}),
                       ('/i2c@11004000/fusb303@21', {'reg':[0x21], 'interrupts':[41,2,41,0]}),
                       ('/spi0@1100a000/novatek@0', {'reg':[0], 'spi-max-frequency':[8000000], 'interrupts':[1,2,1,0]}),
                       ('/touch', {'tpd-resolution':[1080,2340], 'interrupts':[1,2,1,0]}),
                       ('charger', {'max_charge_temp':[55]})]:
        for prop,val in props.items():
            property_at(sym, prop, val)
    for symbol in ['battery_manager', 'mtk_gauge', 'extcon_usb', 'charger']:
        phandle_at(symbol,'charger','lancelot_charger')
    phandle_at('extcon_usb', 'vbus-supply', 'lancelot_vbus')
    property_at('lancelot_battery', 'constant-charge-voltage-max-microvolt', [4396000])
    property_at('lancelot_battery', 'constant-charge-current-max-microamp', [1800000])
    property_at('mtk_gauge','r-fg-value',[10])
    property_at('mtk_gauge','shutdown-gauge0-voltage',[34000])
    panel = '/soc/dsi@14014000/panel@0'
    property_at(panel,'compatible',['xiaomi,lancelot-j19-panel'],'strings')
    for prop, pinlist in [('reset-gpios',[45]),('bias-gpios',[169,165])]:
        vals=cells(nodes[panel][prop]); triples=[ [phandles[vals[i]]] + vals[i+1:i+3] for i in range(0,len(vals),3)]
        check(f'J19 {prop}',triples,[[symbols['pio'],p,0] for p in pinlist])
    phandle_at('lancelot_panel_in','remote-endpoint','lancelot_dsi_out')
    phandle_at('lancelot_dsi_out','remote-endpoint','lancelot_panel_in')
    check('No Selene board DSC enable', any(b'mediatek,disp,bdg_enabled' in p.get('compatible',b'') for p in nodes.values()),False)
    check('No K19A panels',any(b'k19a_' in p.get('compatible',b'') for p in nodes.values()),False)
    check('No fixed loader panel identity',any(k in nodes.get('/chosen',{}) for k in ['atag,videolfb-lcmname','atag,videolfb-fb_base_l']),False)
    # Every source-audited essential IRQ survives overlay composition.
    irqsource=json.loads((root/'reports/lancelot-dt-source-validation.json').read_text())
    for item in irqsource['essential_interrupts']:
        path=item['target_path']
        phandle_at(path,'interrupt-parent','sysirq')
        vals=[]
        enum={'GIC_SPI':0,'IRQ_TYPE_LEVEL_LOW':8,'IRQ_TYPE_EDGE_FALLING':2,'IRQ_TYPE_EDGE_RISING':1,'IRQ_TYPE_LEVEL_HIGH':4}
        # Stored compact notation loses whitespace between identifiers/numbers;
        # compare binary tuples to explicitly parsed source for faithful data.
        src=(root/'active/lancelot/kernel_device_modules-6.6/arch/arm64/boot/dts/mediatek/lancelot/sysirq.dtsi').read_text()
        text=re.search(re.escape('&{'+path+'}')+r'\s*\{.*?interrupts = (.*?);',src,re.S)[1]
        for token in re.findall(r'GIC_SPI|IRQ_TYPE_[A-Z_]+|0x[0-9a-f]+|\d+',text):
            vals.append(enum[token] if token in enum else int(token,0))
        property_at(path,'interrupts',vals)
    applications=[]
    legacy_nodes=read_fdt(legacy)
    fixups=legacy_nodes.get('/__fixups__',{})
    for input_path in [base,merged]:
        inp=read_fdt(input_path); syms=inp.get('/__symbols__',{})
        missing=sorted(set(fixups)-set(syms))
        out=root/'scratch/lancelot'/('legacy-on-'+input_path.stem+'.diagnostic.dtb')
        proc=subprocess.run([str(root/'scratch/lancelot/kernel-6.6/scripts/dtc/fdtoverlay'),'-i',str(input_path),'-o',str(out),str(legacy)],capture_output=True,text=True)
        applications.append({'input':str(input_path.relative_to(root)),'exit_code':proc.returncode,'stderr':proc.stderr.strip(), 'fixup_symbols':len(fixups),'unresolved_fixup_symbols':missing,'output_created':out.exists(),'classification':'diagnostic only, not a recommended boot DT composition'})
    warnings=[]
    for classification, filename in [('lancelot-initial','lancelot-dtbs-console.txt'),('lancelot','lancelot-dtbs-final-console.txt'),('selene-reference','dtbs-console.txt')]:
        for line in (root/'reports/logs'/filename).read_text().splitlines():
            if 'Warning (' not in line: continue
            m=re.search(r'Warning \(([^)]+)\):\s*(.*)',line)
            warnings.append({'build':classification,'kind':m[1], 'detail':m[2], 'source': 'lancelot-overlay' if re.search(r'/mediatek/lancelot(?:/[^:]+)?\.dts[i]?:|/lancelot\.dtb:',line) else 'inherited-base-or-reference'})
    normalized=lambda w:(w['kind'],w['detail'])
    reference={normalized(w) for w in warnings if w['build']=='selene-reference'}
    # Final incremental run recompiles only changed overlay. Preserve unchanged
    # base warnings from its full compile; do not report repaired initial overlay warnings as current.
    current=[w for w in warnings if w['build']=='lancelot' or
             (w['build']=='lancelot-initial' and w['source']=='inherited-base-or-reference')]
    counts=collections.Counter(w['source'] for w in current)
    fixup_detail = {}
    for app in applications:
        for name in app['unresolved_fixup_symbols']:
            fixup_detail[name] = []
            for location in strings(fixups[name]):
                path, prop, offset = location.rsplit(':', 2)
                fixup_detail[name].append({'location':location, 'overlay_properties':list(legacy_nodes.get(path+'/__overlay__',{})) if prop=='target' else []})
    result={'status':'partial: board properties pass, installed legacy overlay incompatible' if all(c['pass'] for c in checks) else 'failed checks','scope':'binary FDT static properties and diagnostic overlay application; hardware/loader unverified', 'inputs':[{'path':str(p.relative_to(root)),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in [base,overlay,merged,legacy]],'checks':checks,'checks_passed':sum(c['pass'] for c in checks),'checks_total':len(checks),'legacy_overlay_applications':applications,'legacy_unresolved_fixup_detail':fixup_detail,'warning_counts':dict(counts),'dtc_warnings':warnings,'warnings_unique_from_reference':[w for w in current if normalized(w) not in reference], 'runtime_verified':False}
    (root/'reports/phase2-dt-validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'status':result['status'],'checks_passed':result['checks_passed'],'checks_total':len(checks),'failed':[c for c in checks if not c['pass']], 'applications':applications,'warning_counts':dict(counts)},indent=2))

if __name__=='__main__':
    main()
