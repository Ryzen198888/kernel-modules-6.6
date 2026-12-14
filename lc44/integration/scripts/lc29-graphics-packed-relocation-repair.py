#!/usr/bin/env python3
"""Reproduce LC29 genuine donor providers with Android packed relocations repaired.

LC28 producer's patchelf changes reorder dynamic symbols without updating APS2.
Reuse its bound immutable outputs; repair metadata, never function instructions.
"""
import argparse,hashlib,importlib.util,json,shutil,subprocess
from pathlib import Path
R=Path(__file__).resolve().parent.parent
spec=importlib.util.spec_from_file_location('android_packed',R/'scripts/android-packed-relocations.py')
aps=importlib.util.module_from_spec(spec);spec.loader.exec_module(aps)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
 if not __debug__:raise SystemExit('Optimized Python forbidden: integrity assertions required')
 ap=argparse.ArgumentParser();ap.add_argument('--input',type=Path,default=R/'scratch/lc28-graphics-stack-20261212/donor-island-r2/overlay.json');ap.add_argument('--output',type=Path,required=True);args=ap.parse_args()
 args.output=args.output.resolve();args.input=args.input.resolve()
 assert not args.output.exists(),'Preserve completed outputs';args.output.mkdir(parents=True)
 original=json.loads(args.input.read_text());mapping_path=args.input.parent/'symbols.map';mapping=dict(line.split() for line in mapping_path.read_text().splitlines());result=json.loads(json.dumps(original));repairs=[]
 shutil.copyfile(mapping_path,args.output/'symbols.map')
 for item in result['outputs']:
  pre=R/item['path'];source=Path(item['source']);assert sha(pre)==item['sha256'];assert sha(source)==item['source_sha256']
  dst=args.output/item['target'].lstrip('/');dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(pre,dst)
  fix=aps.repair(source,dst,mapping);before,_=aps.elf(pre);after,_=aps.elf(dst)
  for name in ('.text','.plt','.rodata','.data','.data.rel.ro','.init_array','.fini_array','.relr.dyn','.rela.plt'):
   if name in before:assert before[name][1]==after[name][1],(item['target'],name)
  subprocess.run(['readelf','-aW',str(dst)],capture_output=True,check=True)
  item.update(path=str(dst.relative_to(R)),sha256=sha(dst),bytes=dst.stat().st_size,lc28_preimage_sha256=sha(pre),android_packed_relocation_repair=fix)
  repairs.append(dict(target=item['target'],**fix))
 result.update(schema=3,status='OFFLINE-PRIVATE-DONOR-ISLAND-APS2-REPAIRED',base_overlay=str(args.input.relative_to(R)),base_overlay_sha256=sha(args.input),total_bytes=sum(x['bytes'] for x in result['outputs']),packed_relocation_repairs=sum(x['repaired_symbol_references'] for x in repairs),producer='scripts/lc29-graphics-packed-relocation-repair.py',runtime_verified=False)
 (args.output/'overlay.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'files':result['total_files'],'bytes':result['total_bytes'],'repaired_symbol_references':result['packed_relocation_repairs'],'overlay':str(args.output/'overlay.json')}))
if __name__=='__main__':main()
