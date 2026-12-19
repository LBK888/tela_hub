"""Versioned engine installation and conservative Hub update operations."""
from __future__ import annotations
import argparse,hashlib,json,os,platform,re,shutil,sys,tarfile,tempfile,time,urllib.request,zipfile
from pathlib import Path
import quiet_process as subprocess

UPSTREAM='https://github.com/sfumato-ai/tela'
HUB='https://github.com/LBK888/tela_hub'

def prepare(kind,machine,options,hub_home=None):
    if kind=='install_models':
        try:from . import model_store
        except ImportError:import model_store
        report=model_store.inspect(machine,options.get('models'))
        return dict(ok=report['ok'],models=report,options={'models':[x['id'] for x in report['items']],'model_plan':report})
    if kind=='update_hub':
        home=Path(hub_home)
        remote=subprocess.check_output(['git','-C',str(home),'ls-remote','origin','refs/heads/main'],text=True).split()[0] if (home/'.git').exists() else fetch_json('https://api.github.com/repos/LBK888/tela_hub/commits/main')['sha']
        return dict(ok=True,target_version=remote,options={'hub_revision':remote})
    if kind not in ('install_tela','update_tela'):raise ValueError('Unsupported maintenance operation')
    requested=options.get('version','latest')
    release=fetch_json('https://api.github.com/repos/sfumato-ai/tela/releases/'+('latest' if requested=='latest' else 'tags/'+requested))
    tag=release['tag_name'];cuda=options.get('cuda','cu128');arch=platform.machine().lower()
    if cuda not in ('cu128','cu134'):raise ValueError('CUDA must be cu128 or cu134')
    arm=arch in ('aarch64','arm64')
    selected=[]
    if not arm:
        name=f'tela-{"windows" if os.name=="nt" else "linux"}-x86_64-{cuda}'+('.zip' if os.name=='nt' else '.tar.gz')
        selected=[a for a in release['assets'] if a['name']==name]
        if len(selected)!=1:raise ValueError('Release has no compatible archive: '+name)
    try:current=subprocess.check_output([machine['tela'],'--version'],text=True,timeout=15).strip()
    except (OSError,subprocess.SubprocessError):current='Not installed'
    frozen={'tag_name':tag,'assets':selected}
    if arm:
        rows=subprocess.check_output(['git','ls-remote',UPSTREAM+'.git','refs/tags/'+tag,'refs/tags/'+tag+'^{}'],text=True,timeout=60)
        refs=dict((line.split()[1],line.split()[0]) for line in rows.splitlines())
        frozen['source_commit']=refs.get('refs/tags/'+tag+'^{}') or refs.get('refs/tags/'+tag)
        if not frozen['source_commit']:raise ValueError('Cannot pin the ARM64 source revision')
    return dict(ok=True,current_version=current,target_version=tag,architecture=arch,
                method='ARM64 source build' if arm else selected[0]['name'],
                options={'version':tag,'cuda':cuda,'release_data':frozen})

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
    release=o.get('release_data') or fetch_json('https://api.github.com/repos/sfumato-ai/tela/releases/'+('latest' if not o.get('version') or o['version']=='latest' else 'tags/'+o['version']))
    tag=release['tag_name']
    if not re.fullmatch(r'v?\d+\.\d+\.\d+(?:[-.a-zA-Z0-9]*)?',tag):raise ValueError('Invalid release tag')
    home=Path(machine.get('engine_home') or (Path(machine['root']).parent/'tela-engine')).expanduser().resolve()
    arch=platform.machine().lower()
    arm=arch in ('aarch64','arm64')
    variant='arm64-source' if arm else ('windows' if os.name=='nt' else 'linux')+'-x86_64-'+o.get('cuda','cu128')
    release_dir=home/'releases'/tag/variant
    executable=release_dir/'bin'/('tela.exe' if os.name=='nt' else 'tela')
    manifest=release_dir/'installation.json'
    if manifest.is_file():
        relative=json.loads(manifest.read_text())['executable']
        executable=(release_dir/relative).resolve()
        if not executable.is_relative_to(release_dir.resolve()):raise ValueError('Invalid installation manifest')
    if not executable.exists():
        stage=release_dir.with_name(tag+'.staging-'+str(time.time_ns()));stage.mkdir(parents=True)
        if arm:
            source=stage/'source';build=stage/'build'
            subprocess.run(['git','clone','--depth','1','--branch',tag,UPSTREAM+'.git',str(source)],check=True)
            if release.get('source_commit') and subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()!=release['source_commit']:raise ValueError('Source tag changed after inspection; inspect again')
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
        relative=candidate.relative_to(stage)
        atomic_json(stage/'installation.json',{'executable':str(relative),'variant':variant,'release':tag})
        os.replace(stage,release_dir)
        executable=release_dir/relative
    result=subprocess.check_output([str(executable),'--version'],text=True).strip()
    return {'tela':str(executable.resolve()),'engine_home':str(home),'engine_version':result,'release':tag}

def prune_releases(active,previous,protected):
    """Prune only older Hub installations after successful activation."""
    root=Path(active['engine_home']).resolve()/'releases'
    def linked(path):
        return path.is_symlink() or getattr(path,'is_junction',lambda:False)()
    def version(path):
        return tuple(map(int,path.name.lstrip('v').split('.')))
    def release(exe):
        if not exe:return None
        path=Path(exe).resolve()
        if not path.is_relative_to(root) or not path.is_file():return None
        tag=path.relative_to(root).parts[0]
        if re.fullmatch(r'v?\d+\.\d+\.\d+',tag):return root/tag
    current=release(active['tela'])
    rollback=release(previous)
    if not current or linked(root) or not rollback or current==rollback:return []
    keep={current,rollback}
    keep.update(release(path) for path in protected)
    removed=[]
    for folder in root.iterdir():
        if (folder in keep or not re.fullmatch(r'v?\d+\.\d+\.\d+',folder.name)
                or not folder.is_dir() or linked(folder) or folder.resolve()!=folder
                or version(folder)>=min(version(current),version(rollback))):continue
        variants=list(folder.iterdir())
        if not variants or any(linked(p) or not re.fullmatch(r'arm64-source|(?:windows|linux)-x86_64-cu(?:128|134)',p.name)
                               or not (p/'installation.json').is_file() for p in variants):continue
        for variant in variants:
            manifest=json.loads((variant/'installation.json').read_text(encoding='utf8'))
            exe=(variant/manifest['executable']).resolve()
            if (manifest.get('release')!=folder.name or not exe.is_relative_to(variant)
                    or exe.name not in ('tela','tela.exe') or not exe.is_file()):break
        else:
            if any(linked(p) for p in folder.rglob('*')):continue
            shutil.rmtree(folder)
            removed.append(folder.name)
    return removed


def update_hub(config,folder):
    home=Path(config['hub_home']).resolve()
    if (home/'.git').exists():
        status=subprocess.check_output(['git','-C',str(home),'status','--porcelain'],text=True)
        if status.strip():raise ValueError('Hub has local source edits; commit or stash them before updating. Private data should be ignored.')
        old=subprocess.check_output(['git','-C',str(home),'rev-parse','HEAD'],text=True).strip()
        subprocess.run(['git','-C',str(home),'fetch','origin','main'],check=True)
        revision=config.get('options',{}).get('hub_revision') or 'origin/main'
        subprocess.run(['git','-C',str(home),'merge-base','--is-ancestor',old,revision],check=True)
        # Validate the incoming Python package before the fast-forward.
        archive=folder/'incoming.tar';stage=folder/'incoming'
        with archive.open('wb') as out:subprocess.run(['git','-C',str(home),'archive',revision],stdout=out,check=True)
        extract(archive,stage)
        subprocess.run([sys.executable,'-m','compileall','-q',str(stage/'tools')],check=True)
        subprocess.run(['git','-C',str(home),'merge','--ff-only',revision],check=True)
        revision=subprocess.check_output(['git','-C',str(home),'rev-parse','HEAD'],text=True).strip()
        return {'restart_hub':revision!=old,'revision':revision,'previous_revision':old}
    revision=config.get('options',{}).get('hub_revision','main')
    subprocess.run([sys.executable,'-m','pip','install','--no-deps','--upgrade','git+'+HUB+'.git@'+revision],check=True)
    return {'restart_hub':True,'source':HUB}

def atomic_json(path,value):
    pending=path.with_name(path.name+'.'+str(time.time_ns())+'.tmp')
    pending.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    os.replace(pending,path)

def main():
    p=argparse.ArgumentParser();p.add_argument('config',type=Path);p.add_argument('folder',type=Path);a=p.parse_args()
    config=json.loads(a.config.read_text(encoding='utf-8'))
    if config['kind']=='update_hub':result=update_hub(config,a.folder)
    elif config['kind']=='install_models':
        try:from . import model_store
        except ImportError:import model_store
        result=model_store.install(config['machine'],config['options'].get('models'),config['options'].get('model_plan'))
    elif config['kind'] in ('install_tela','update_tela'):result=install_engine(config,a.folder)
    else:raise ValueError('Unknown maintenance operation')
    atomic_json(a.folder/'activation.json',result)
    print(json.dumps(result,ensure_ascii=False),flush=True)

if __name__=='__main__':main()
