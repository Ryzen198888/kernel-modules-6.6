#!/usr/bin/env python3
"""LC39 combined offline packaging, using the LC38 DTBO signing procedure."""
from pathlib import Path
import copy, hashlib, os, runpy, shutil, subprocess, re, json
spec=runpy.run_path(str(Path(__file__).with_name('spec-lc39.py')))
R,prep,sha,load,save,NAME,MD,LOADER,REL=[spec[k] for k in ('R','O','sha','read','save','NAME','MD','LOADER','REL')]
O=R/'scratch'/NAME
M=Path('manifests')/(NAME+'.json')
V=Path('reports/lc39-development-validation-binding-20261213.json')
base=R/'scratch/lancelot-eighth-20261210/mt6768.dtb'

def run(args,name):
    p=subprocess.run(list(map(str,args)),capture_output=True)
    (O/(name+'.log')).write_bytes(p.stdout+p.stderr)
    p.check_returncode()
    return p.stdout

def sign(parent):
    run(['python3',R/'scripts/pack-dtbo-diagnostic.py','--reference',R/parent['images']['dtbo']['path'],'--overlay',prep/'combined.dtbo','--output',O/'candidate.dtbo-table'],'table')
    s=runpy.run_path(str(R/'scripts/sign-integration-candidate.py'));a,parse,avb=s['a'],s['parse'],s['avb']
    for p,h in s['TOOLS'].items():assert sha(p)==h
    oldroot=R/parent['images']['vbmeta']['path'];olddtbo=R/parent['images']['dtbo']['path']
    desc=next(d for d in parse(oldroot)[2] if isinstance(d,a.AvbHashDescriptor) and d.partition_name=='dtbo')
    pub=R/'scratch/lc20-watchdog-handoff-20261212-r2/signed/development-public.avbpubkey';systempub=s['BASE']/'vbmeta_system.avbpubkey'
    assert sha(pub)==s['PUBLIC_SHA']
    def chains():return ['--expected_chain_partition','vbmeta_system:2:'+str(systempub),'--expected_chain_partition','vbmeta_vendor:3:'+str(pub)]
    for name in ['signed','reproduction-signed']:
        out=O/name;out.mkdir()
        for n,row in parent['images'].items():
            if n not in ['dtbo','vbmeta']:(out/(n+'.img')).symlink_to(R/row['path'])
        (out/'system_ext.img').symlink_to(s['BASE']/'system_ext.img')
        (out/'development-public.avbpubkey').symlink_to(pub)
        shutil.copyfile(O/'candidate.dtbo-table',out/'dtbo.img')
        avb('add_hash_footer','--image',out/'dtbo.img','--partition_name','dtbo','--partition_size',parent['images']['dtbo']['partition_bytes'],'--hash_algorithm',desc.hash_algorithm,'--salt',desc.salt.hex(),*s['prop_args'](olddtbo),log=out/'dtbo-footer.log')
        root=out/'vbmeta.img'
        head=parse(oldroot)[1]
        avb('make_vbmeta_image','--output',root,'--algorithm','SHA256_RSA2048','--key',s['KEY'],'--flags',head.flags,'--rollback_index',head.rollback_index,'--rollback_index_location',head.rollback_index_location,'--chain_partition','vbmeta_system:2:'+str(systempub),'--chain_partition','vbmeta_vendor:3:'+str(pub),'--include_descriptors_from_image',out/'boot.img','--include_descriptors_from_image',out/'dtbo.img',log=out/'sign.log',sign=True)
        run(['sudo','-n','chown',f'{os.getuid()}:{os.getgid()}',root],name+'-ownership')
        with root.open('r+b') as f:f.truncate(4096)
        for before,after,alg in [(oldroot,root,1),(olddtbo,out/'dtbo.img',0)]:s['header_contract'](before,after,algorithm=alg)
        keep=lambda p:[d.encode() for d in parse(p)[2] if getattr(d,'partition_name',None)!='dtbo']
        assert keep(oldroot)==keep(root)
        avb('verify_image','--image',root,'--follow_chain_partitions',*chains(),log=out/'recursive-avb.log')
        s['copy_pad'](root,out/'vbmeta.padded.img',parent['images']['vbmeta']['partition_bytes'])
    for n in ['dtbo.img','vbmeta.padded.img']:assert sha(O/'signed'/n)==sha(O/'reproduction-signed'/n)
    inspect=runpy.run_path(str(R/'scripts/inspect-android-inputs.py'))['inspect']
    ni=inspect(O/'signed/dtbo.img');oi=inspect(olddtbo)
    for k in ['id','rev','custom0','custom1','custom2','custom3']:assert ni['entries'][0][k]==oi['entries'][0][k]
    assert ni['header']['page_size']==oi['header']['page_size']
    e=ni['entries'][0];signed_overlay=(O/'signed/dtbo.img').read_bytes()[e['dt_offset']:e['dt_offset']+e['dt_size']]
    assert signed_overlay==(prep/'combined.dtbo').read_bytes()
    assert inspect(O/'signed/boot.img')['components']['dtb']['sha256']==sha(base)
    # New DTBO corruption must be rejected by actual signed root.
    neg=O/'negative';neg.mkdir()
    for n in ['boot','vendor','system','system_ext','product','vbmeta','vbmeta_vendor','vbmeta_system']:(neg/(n+'.img')).symlink_to(O/'signed'/(n+'.img'))
    shutil.copyfile(O/'signed/dtbo.img',neg/'dtbo.img')
    with (neg/'dtbo.img').open('r+b') as f:f.seek(100);v=f.read(1);f.seek(100);f.write(bytes([v[0]^1]))
    avb('verify_image','--image',neg/'vbmeta.img','--follow_chain_partitions',*chains(),log=neg/'rejection.log',expect_failure=True)
    images=copy.deepcopy(parent['images'])
    for n,file in [('dtbo','dtbo.img'),('vbmeta','vbmeta.padded.img')]:
        p=O/'signed'/file;images[n]=dict(path=str(p.relative_to(R)),partition_bytes=p.stat().st_size,sha256=sha(p))
    assert all(r['partition_bytes']==parent['images'][n]['partition_bytes'] for n,r in images.items())
    return images

def output(*args):
    return subprocess.check_output(args,text=True).strip()

def audit_modules(files,order,later):
    norm=lambda x:Path(x).stem.replace('-','_')
    boot={'aee_aed','pinctrl_mtk_common_v2_debug'}
    assert boot <= {l.split()[0] for l in Path('scratch/lc39-resume-20261213/modules.txt').read_text().splitlines() if l.strip()}
    symbols={}
    for file in ['scratch/lancelot/kernel-6.6/Module.symvers','scratch/lc39-battery/module/extra-Module.symvers',
                 'scratch/lc39-temperature/providers.symvers','scratch/lc39-light-cooling/module/extra-Module.symvers',
                 'scratch/lc39-light-cooling/module/Module.symvers']:
        for line in Path(file).read_text().splitlines():
            crc,sym,provider=line.split()[:3]
            symbols.setdefault(sym,set()).add((int(crc,16),norm(provider)))
    def kmod(p,action):
        return {l.split()[1]:int(l.split()[0],16) for l in output('/usr/sbin/modprobe',action,p).splitlines()}
    result={}
    for target,p in files.items():
        if not target.endswith('.ko'): continue
        name=norm(target)
        assert output('/usr/sbin/modinfo','-F','name',p)==name
        assert output('/usr/sbin/modinfo','-F','vermagic',p)==REL+' SMP preempt mod_unload modversions aarch64'
        deps={norm(d) for d in output('/usr/sbin/modinfo','-F','depends',p).split(',') if d}
        for sequence in (order,later):
            names=list(map(norm,sequence))
            assert names.count(name)==1 and deps<=boot|set(names[:names.index(name)]),(name,deps-boot-set(names[:names.index(name)]))
        imports=kmod(p,'--show-modversions')
        assert imports and 'module_layout' in imports
        for symbol,crc in imports.items():
            assert any(c==crc and d in deps|{'vmlinux'} for c,d in symbols.get(symbol,[])),(name,symbol,crc,symbols.get(symbol))
        result[name]=dict(sha256=sha(p),imports=len(imports),depends=sorted(deps))
    assert len(result)==10
    return result

def audit_vendor(stage,inventory):
    init=runpy.run_path('scripts/validate-active-init.py')
    init['contracts']()
    signed=Path(stage['images']['vendor']['path']).parent
    images=init['Images'](signed)
    inv=load(inventory); old=load(spec['INV'])
    read=lambda target:images.read('/vendor'+target)
    payload=O/'payload';payload.mkdir()
    files={}
    for row in stage['changed_filesystem_paths']['vendor']:
        target=row['target']; p=payload/Path(target).name
        p.write_bytes(read(target));files[target]=p
        assert sha(p)==sha(row['source'])==inv[target]['sha256']
        assert inv[target]['xattrs']==old[row.get('metadata_from',target)]['xattrs']
    assert len(files)==16
    lines=files[LOADER].read_text().splitlines()
    syntax=init['verify_syntax'](lines,[])
    order=[Path(l.split()[1]).name for l in lines if l.strip().startswith('insmod ')]
    later=files[MD+'modules.load.later'].read_text().splitlines()
    assert len(set(order))==len(order)==118 and len(set(later))==len(later)==115
    assert all(MD+n in inv for n in order+later)
    modules=audit_modules(files,order,later)
    stock='/lib64/libtinyxml2.so';conf='/etc/thermal_info_config.json'
    for key in [stock,conf]:assert hashlib.sha256(read(key)).hexdigest()==inv[key]['sha256']==old[key]['sha256']
    assert inv[conf]['sha256']=='3a09e5c656ff91c4069e2eed123ee7bee899814d38bb9befe2b38952acc90ee6'
    cfg=read('/etc/thermald-devices.conf');assert cfg.count(b'cooling_name:mtk-cl-backlight\ndef_target:100\n')==1
    assert hashlib.sha256(cfg.replace(b'def_target:100\n',b'def_target:2047\n')).hexdigest()==old['/etc/thermald-devices.conf']['sha256']
    dynamic=runpy.run_path('scripts/prepare-lc32-pq.py')['dynamic']
    private='p39tinyxml2.so';provider=files['/lib64/'+private]
    assert ('SONAME',private) in dynamic(provider)
    def xmlsyms(p,undefined):
        rows=[l.split() for l in output('/usr/bin/readelf','--dyn-syms','-W',p).splitlines() if 'tinyxml2' in l]
        return {r[7].split('@')[0] for r in rows if (r[6]=='UND')==undefined}
    supplied=xmlsyms(provider,False);consumers={}
    for target,p in files.items():
        if not target.endswith('.so') or p==provider:continue
        assert ('NEEDED',private) in dynamic(p) and ('NEEDED','libtinyxml2.so') not in dynamic(p)
        required=xmlsyms(p,True)
        # A parser function taking an XMLElement is exported by the parser.
        parser=files['/lib64/p32pqxmlparser.so']
        if p!=parser:
            assert ('NEEDED',parser.name) in dynamic(p)
            assert len(required-supplied)==16 and required-supplied<=xmlsyms(parser,False)
            required=required & supplied
        assert len(required)==(10 if p==parser else 11) and required<=supplied
        consumers[target]=len(required)
    assert len(consumers)==2
    return dict(modules=modules,rc_parser=syntax,insmods=len(order),later=len(later),private_tinyxml2_imports=consumers,
                stock_tinyxml2=inv[stock]['sha256'],thermal_config=inv[conf]['sha256'],backlight_default_pct=100,
                exact_signed_payloads={k:sha(v) for k,v in files.items()})

def main():
    os.chdir(R)
    assert __debug__ and not M.exists() and not V.exists() and not O.exists()
    assert shutil.disk_usage(R).free>19<<30
    document=prep/'spec.json';config=load(document)
    child=Path('manifests')/(config['name']+'.json')
    if not child.exists():
        subprocess.run(['python3','scripts/package-development-files.py',document],check=True)
    stage=load(child);origin=load(spec['P']);pins=stage['inputs_sha256'].copy()
    assert stage['parent']==str(spec['P']) and stage['only_changed_images']==['vbmeta_vendor','vendor']
    assert stage['full_filesystem_inventory_passed'] and stage['fsck_readonly_passed'] and stage['recursive_AVB']
    # Preserve the exact host checker used to prepare the intermediate stage.
    previous=Path('scratch/lc39-xml-audit-first-20261213/package-lc39.py')
    script='scripts/package-lc39.py'
    if pins[script]!=sha(script):
        pins[str(previous)]=pins[script]
        pins[script]=sha(script)
    for p,h in pins.items():assert sha(p)==h,p
    assert pins[str(document)]==sha(document)
    root=Path('scratch')/config['name'];inventory=root/'vendor-inventory.json'
    O.mkdir();save(O/'status.json',dict(status='validating'))
    checks=audit_vendor(stage,inventory)
    save(O/'vendor-checks.json',checks)
    images=sign(stage)
    changed=[n for n in ['vendor','dtbo','vbmeta_vendor','vbmeta'] if images[n]!=origin['images'][n]]
    assert set(changed)=={n for n in images if images[n]!=origin['images'][n]} and len(changed)==4
    for p in [child,inventory,root/'vendor-fsck.log',root/'vendor-diff.json',O/'vendor-checks.json',O/'signed/recursive-avb.log',O/'negative/rejection.log']:
        pins[str(p)]=sha(p)
    manifest=dict(schema=1,name=NAME,parent=str(spec['P']),vendor_stage=str(child),images=images,inputs_sha256=pins,
        only_changed_images=changed,changed_filesystem_paths=stage['changed_filesystem_paths'],dt_review=str(prep/'dt-review.json'),
        status='signed-offline-validated-runtime-unaccepted',kernel_rebuilt=False,modules_rebuilt=sorted(checks['modules']),
        diagnostic_run_id=origin['diagnostic_run_id'],freshness=origin['freshness'],validation=str(V),
        installation_authorized=False,boot_authorized=False,hardware_verified=False,full_LOS24_verified=False,
        limitations=stage['limitations']+['Gauge probe, temperature readings, cooling actuation, illumination and HAL stability require hardware evidence.'],
        expected_peak_generated_bytes=4<<30,reserve_bytes=15<<30)
    save(M,manifest)
    save(V,dict(status='PASS-offline-only',candidate=NAME,manifest_sha256=sha(M),recursive_AVB=True,
        dtbo_corruption_rejected=True,dtbo_signing_reproduced=True,full_vendor_inventory=True,fsck_readonly=True,
        evidence_sha256={str(p):pins[str(p)] for p in [inventory,child,O/'vendor-checks.json',prep/'dt-review.json',O/'signed/recursive-avb.log',O/'negative/rejection.log']},
        module_crcs=sum(row['imports'] for row in checks['modules'].values()),private_imports=checks['private_tinyxml2_imports'],
        vendor_paths=len(checks['exact_signed_payloads']),hardware_verified=False))
    save(O/'status.json',dict(status='PASS-offline-only',manifest=str(M),validation=str(V)))
    print('PASS combined LC39',sha(M))

if __name__=='__main__': main()
