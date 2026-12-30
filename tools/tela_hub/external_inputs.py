"""Normalize external-file requests before the ordinary ID-based planning contract."""
from __future__ import annotations

import copy
from pathlib import Path

from .catalog import TASKS
from batch_render import IMAGES, VIDEOS, AUDIOS

FILE_FIELDS = {
    'latents':'Ordered H3 .safetensors paths for latent_decode or one for extend',
    'images':'Image path or ordered list; ref_char for swap/character_prompt, otherwise ref_pics',
    'secondary_images':'Ordered extra references for image_edit, character_designer or ideogram_edit',
    'control_image':'One ControlNet guide image, mutually exclusive with a source video',
    'videos':'Video path or ordered list; sources, or the inpainting canvas',
    'audio':'Audio path or ordered list; sources for lip, otherwise voices',
    'first_frames':'First-frame image path or ordered list',
    'last_frames':'Last-frame image path or ordered list',
    'canvas':'Original image/video paths for inpainting, or one legacy FaceFix canvas',
    'mask':'One image/video mask path',
}


def path_list(value, name):
    values=[value] if isinstance(value,str) else value
    if not isinstance(values,list) or any(not isinstance(x,str) or not x.strip() for x in values):
        raise ValueError('files.'+name+' must be a path or a list of nonempty paths')
    return list(dict.fromkeys(values))


def normalize_cli_files(request, base):
    """CLI flags use cwd; relative paths in a JSON file use that file's directory."""
    if 'files' not in request:return request
    result=copy.deepcopy(request);files=result['files']
    if not isinstance(files,dict):raise ValueError('files must be an object')
    for name,value in files.items():
        paths=path_list(value,name)
        resolved=[]
        for value in paths:
            if '://' in value:raise ValueError('External inputs must be local/shared file paths, not URLs')
            path=Path(value).expanduser()
            resolved.append(str((path if path.is_absolute() else Path(base)/path).resolve()))
        files[name]=resolved
    return result


def import_files(hub, request):
    """Preflight all paths/roles, import copies, then return a normal planning request.

    Successful imports remain reusable if later task validation fails; no draft is
    created until all imports and the existing planner validation succeed.
    """
    result=copy.deepcopy(request);files=result.pop('files')
    if not isinstance(files,dict):raise ValueError('files must be an object')
    if set(files)-set(FILE_FIELDS):raise ValueError('Unknown files field(s): '+', '.join(sorted(set(files)-set(FILE_FIELDS))))
    kind=result.get('kind');task=TASKS.get(kind)
    if not task or task.get('adapter')=='maintenance':raise ValueError('External inputs require a generation or VLM task kind')
    hub.machine(result['machine'])
    form=task['form'];roles=form['roles'];fields=form['fields']
    options=result.setdefault('options',{})
    if not isinstance(options,dict):raise ValueError('options must be an object')
    for field in ('images','secondary_images','sources','voices'):
        if field in result and (not isinstance(result[field],list) or any(not isinstance(x,str) for x in result[field])):
            raise ValueError(field+' must be an array of asset IDs; use files for paths')
    task_only=result.pop('task_only',False)
    if not isinstance(task_only,bool):raise ValueError('task_only must be a boolean')
    if kind=='inpaint' and not (files.get('mask') or options.get('mask_id') or options.get('mask_prompt')):
        raise ValueError('Provide a mask or a SAM3 target keyword')
    planned=[];destinations=set()
    for name,value in files.items():
        paths=path_list(value,name)
        if not paths:continue
        if name=='latents':
            if kind not in ('extend','latent_decode'):raise ValueError('Latents require Extend or Latent Decode')
            destination=('sources',None);category='ref_latents'
        elif name=='secondary_images':
            if 'secondary' not in roles:raise ValueError('Use image_edit, character_designer or ideogram_edit for secondary references')
            destination=('secondary_images',None);category='ref_pics'
        elif name=='control_image':
            if kind!='controlnet' or len(paths)!=1 or result.get('sources') or files.get('videos'):
                raise ValueError('Choose one ControlNet guide image or one source video')
            destination=('sources',None);category='ref_pics'
        elif name in ('images','videos','audio'):
            role={'images':'image','videos':'source','audio':'source' if kind=='lip' else 'voice'}[name]
            if name=='videos' and 'canvas' in fields and role not in roles:
                destination=('options','canvas_id');category=None
            else:
                if role not in roles:raise ValueError('files.'+name+' does not apply to '+kind)
                destination=({'image':'images','source':'sources','voice':'voices'}[role],None)
                category='ref_char' if (kind in ('swap','character_prompt') or kind in ('facefix','facefix_pro') and task_only) and role=='image' else {'image':'ref_pics','source':'ref_voice' if kind=='lip' else 'ref_vids','voice':'ref_voice'}[role]
                if category not in roles[role]['categories']:raise ValueError('files.'+name+' has an incompatible category for '+kind)
        elif name in ('first_frames','last_frames'):
            if 'keyframes' not in fields:raise ValueError('files.'+name+' requires a keyframe task')
            destination=('options','first_frame' if name=='first_frames' else 'last_frame');category='ref_pics'
            key=destination[1]
            if options.get(key+'_id') and key+'_ids' in options:raise ValueError('Use singular or plural '+key+' IDs, not both')
            if key+'_ids' in options and not isinstance(options[key+'_ids'],list):raise ValueError(key+'_ids must be an array')
        elif name=='canvas':
            if 'canvas' not in fields and kind!='facefix':raise ValueError('files.canvas does not apply to '+kind)
            destination=('options','canvas_id');category=None
        else:
            if not ('canvas' in fields or 'face_mask' in fields or kind=='refmod_build'):
                raise ValueError('files.mask does not apply to '+kind)
            destination=('options','mask_id');category='ref_masks'
        if destination[1]=='canvas_id' and kind=='inpaint' and (len(paths)>1 or 'canvas_ids' in options):
            if options.get('canvas_id') or ('options','canvas_id') in destinations or not isinstance(options.get('canvas_ids',[]),list):
                raise ValueError('Use canvas_ids for multiple canvases')
            destination=('options','canvas_ids')
        single=destination[1] in ('canvas_id','mask_id')
        if single:
            if len(paths)!=1 or destination in destinations or options.get(destination[1]):
                raise ValueError('Provide exactly one '+destination[1]+' through IDs or files')
        destinations.add(destination)
        for value in paths:
            if '://' in value:raise ValueError('External inputs must be local/shared file paths, not URLs')
            path=Path(value).expanduser()
            if not path.is_absolute():raise ValueError('API file paths must be absolute; the CLI resolves relative paths')
            path=path.resolve(strict=True)
            if not path.is_file():raise ValueError('Not a regular input file: '+str(path))
            selected=category or ('ref_vids' if path.suffix.lower() in VIDEOS else 'ref_pics')
            extensions={'ref_latents':{'.safetensors'},'ref_pics':IMAGES,'ref_char':IMAGES,'ref_vids':VIDEOS,'ref_voice':AUDIOS,'ref_masks':IMAGES|VIDEOS}[selected]
            if path.suffix.lower() not in extensions:raise ValueError('Unsupported file type for '+name+': '+str(path))
            with path.open('rb') as stream:stream.read(1)
            planned.append((destination,selected,path))
    # There are no library mutations before every path and destination is checked.
    for destination,category,path in planned:
        asset=hub.asset_import(path,category,task_only=task_only);field,key=destination
        if field!='options':result.setdefault(field,[]).append(asset['id'])
        elif key=='canvas_ids':options.setdefault(key,[]).append(asset['id'])
        elif key in ('canvas_id','mask_id'):options[key]=asset['id']
        else:
            scalar=options.pop(key+'_id',None)
            options.setdefault(key+'_ids',[])
            if scalar and scalar not in options[key+'_ids']:options[key+'_ids'].append(scalar)
            options[key+'_ids'].append(asset['id'])
    return result
