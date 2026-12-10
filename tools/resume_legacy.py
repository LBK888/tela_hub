"""Resume a recorded legacy .work job after a verified directory migration.

Use --dry-run first. This reads the recorded job rather than recreating a batch
ID from newly resolved paths. It never changes seeds, prompts or frame plans.
"""
import argparse,json,math,os,sys
from pathlib import Path
import quiet_process as subprocess
from long_render import fingerprint,plan,FPS,model_stamps
from batch_render import lease

def command(work):
    state=json.loads((work/'state.json').read_text(encoding='utf-8'));i=state['identity']
    for key in ('source','reference','preset'):
        if fingerprint(Path(i[key]['path']))!=i[key]:raise ValueError('Recorded input changed: '+key)
    schedule=i['schedule'];total=sum(s['core_count'] for s in schedule)
    core=max(s['core_count'] for s in schedule);context=max(s['keep_start'] for s in schedule)
    from dataclasses import asdict
    if [asdict(s) for s in plan(total,core,context)]!=schedule:raise ValueError('Cannot reconstruct the exact recorded frame plan')
    if subprocess.check_output([i['tela'],'--version'],text=True).strip()!=i['version']:raise ValueError('Recorded Tela version changed')
    args=[sys.executable,str(Path(__file__).with_name('long_render.py')),i['mode'],'--tela',i['tela'],
          '--preset',i['preset']['path'],'--ref',i['reference']['path'],'--input',i['source']['path'],
          '--output',str(work.with_suffix('.mp4')),'--work-dir',str(work),'--size','x'.join(map(str,i['size'])),
          '--chunk-seconds',str(core/FPS),'--context-seconds',str(context/FPS),'--seed',str(i['seed']),
          '--ref-size',i.get('ref_size','1mp'),'--guide-size',i['guide_size'],
          '--prompt',str(work/'prompt.txt'),'--resume']
    for key in ('checkpoint','vram_budget'):
        if i.get(key):args+=['--'+key.replace('_','-'),str(i[key])]
    if i.get('final_size'):args+=['--final-size','x'.join(map(str,i['final_size']))]
    return args,i

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('work',type=Path);p.add_argument('--dry-run',action='store_true');a=p.parse_args()
    args,i=command(a.work.resolve())
    if a.dry_run:print(json.dumps({'verified':True,'command':args},ensure_ascii=False,indent=2));return
    (a.work/'prompt.txt').write_text(i['prompt'],encoding='utf-8')
    with lease(Path.home()/'.cache/tela/batch-gpu0.lock'):
        subprocess.run(args,check=True)

if __name__=='__main__':main()
