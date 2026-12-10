"""Versioned engine installation and conservative Hub update operations."""
from __future__ import annotations
import argparse,hashlib,json,os,platform,re,shutil,sys,tarfile,tempfile,time,urllib.request,zipfile
from pathlib import Path
import quiet_process as subprocess

UPSTREAM='https://github.com/sfumato-ai/tela'
HUB='https://github.com/LBK888/tela_hub'

def fetch_json(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Tela-Hub/0.2'}),timeout=60) as r:return json.load(r)

def extract(archive,target):
    target=Path(target).resolve();target.mkdir(parents=True,exist_ok=True)
    def safe(name):
        dest=(target/name).resolve()
        if not dest.is_relative_to(target):raise ValueError('Unsafe archive member')
    if str(archive).endswith('.zip'):
        with zipfile.ZipFile(archive) as z:
            for member in z.infolist():safe(member.filename)
            z.extractall(target)
    else:
        with tarfile.open(archive) as t:
            for member in t.getmembers():
                safe(member.name)
                if member.issym() or member.islnk() or member.isdev():raise ValueError('Unsafe archive link')
            t.extractall(target)

def install_engine(config,folder):
    machine=config['machine'];o=config.get('options',{})
    release=fetch_json('https://api.github.com/repos/sfumato-ai/tela/releases/'+('latest' if not o.get('version') or o['version']=='latest' else 'tags/'+o['version']))
    tag=release['tag_name']
    if not re.fullmatch(r'v?\d+\.\d+\.\d+(?:[-.a-zA-Z0-9]*)?',tag):raise ValueError('Invalid release tag')
    home=Path(machine.get('engine_home') or (Path(machine['root']).parent/'tela-engine')).expanduser().resolve()
    release_dir=home/'releases'/tag
    executable=release_dir/'bin'/('tela.exe' if os.name=='nt' else 'tela')
    if not executable.exists():
        stage=release_dir.with_name(tag+'.staging-'+str(time.time_ns()));stage.mkdir(parents=True)
        arch=platform.machine().lower()
        if arch in ('aarch64','arm64'):
            source=stage/'source';build=stage/'build'
            subprocess.run(['git','clone','--depth','1','--branch',tag,UPSTREAM+'.git',str(source)],check=True)
            subprocess.run(['cmake','-S',str(source/'native'),'-B',str(build),'-G','Ninja','-DCMAKE_BUILD_TYPE=Release','-DCMAKE_CUDA_ARCHITECTURES=native'],check=True)
            subprocess.run(['cmake','--build',str(build),'--parallel',str(min(8,os.cpu_count() or 2))],check=True)
            subprocess.run(['cmake','--install',str(build),'--prefix',str(stage)],check=True)
        else:
            variant=o.get('cuda','cu128')
            if variant not in ('cu128','cu134'):raise ValueError('CUDA must be cu128 or cu134')
            name=f'tela-{"windows" if os.name=="nt" else "linux"}-x86_64-{variant}'+('.zip' if os.name=='nt' else '.tar.gz')
            asset=next((a for a in release['assets'] if a['name']==name),None)
            if not asset:raise ValueError('Release has no compatible prebuilt: '+name)
            archive=folder/name
            print('Downloading',asset['browser_download_url'],flush=True)
            with urllib.request.urlopen(asset['browser_download_url'],timeout=120) as r,archive.open('wb') as f:shutil.copyfileobj(r,f,1<<20)
            expected=asset.get('digest','') or ''
            if expected.startswith('sha256:'):
                with archive.open('rb') as f:actual=hashlib.file_digest(f,'sha256').hexdigest()
                if actual!=expected[7:]:raise ValueError('Release checksum mismatch')
            extract(archive,stage)
        candidate=stage/'bin'/executable.name
        if not candidate.exists():
            candidates=list(stage.rglob(executable.name))
            if len(candidates)!=1:raise ValueError('Cannot locate installed engine executable')
            candidate=candidates[0]
        subprocess.run([str(candidate),'--version'],check=True)
        if release_dir.exists():raise ValueError('Release directory exists; preserving it for inspection')
        os.replace(stage,release_dir)
        executable=release_dir/candidate.relative_to(stage)
    result=subprocess.check_output([str(executable),'--version'],text=True).strip()
    return {'tela':str(executable.resolve()),'engine_home':str(home),'engine_version':result,'release':tag}

def update_hub(config,folder):
    home=Path(config['hub_home']).resolve()
    if (home/'.git').exists():
        status=subprocess.check_output(['git','-C',str(home),'status','--porcelain'],text=True)
        if status.strip():raise ValueError('Hub has local source edits; commit or stash them before updating. Private data should be ignored.')
        old=subprocess.check_output(['git','-C',str(home),'rev-parse','HEAD'],text=True).strip()
        subprocess.run(['git','-C',str(home),'fetch','origin','main'],check=True)
        subprocess.run(['git','-C',str(home),'merge-base','--is-ancestor',old,'origin/main'],check=True)
        # Validate the incoming Python package before the fast-forward.
        archive=folder/'incoming.tar';stage=folder/'incoming'
        with archive.open('wb') as out:subprocess.run(['git','-C',str(home),'archive','origin/main'],stdout=out,check=True)
        extract(archive,stage)
        subprocess.run([sys.executable,'-m','compileall','-q',str(stage/'tools')],check=True)
        subprocess.run(['git','-C',str(home),'merge','--ff-only','origin/main'],check=True)
        revision=subprocess.check_output(['git','-C',str(home),'rev-parse','HEAD'],text=True).strip()
        return {'restart_hub':revision!=old,'revision':revision,'previous_revision':old}
    subprocess.run([sys.executable,'-m','pip','install','--no-deps','--upgrade','git+'+HUB+'.git'],check=True)
    return {'restart_hub':True,'source':HUB}

def main():
    p=argparse.ArgumentParser();p.add_argument('config',type=Path);p.add_argument('folder',type=Path);a=p.parse_args()
    config=json.loads(a.config.read_text(encoding='utf-8'))
    result=update_hub(config,a.folder) if config['kind']=='update_hub' else install_engine(config,a.folder)
    (a.folder/'activation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False),flush=True)

if __name__=='__main__':main()
