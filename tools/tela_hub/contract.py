"""Discoverable operation arguments. Parameter names use the shared Service contract.

This describes the accepted top-level envelope; task-specific options and input
cardinality are exposed by catalog. Runtime validation stays in Hub.
"""


def operation(summary, required=None, optional=None, *, mutates=False):
    return dict(summary=summary, required=required or {}, optional=optional or {}, mutates=mutates)


ID={'id':'string'}
REV={'id':'string','revision':'integer (latest optimistic-lock revision)'}
PAGE={'offset':'nonnegative integer','limit':'nonnegative integer','search':'string (name or id)'}
OPERATIONS={
 'capabilities':operation('Discover operations, argument types and all task forms'),
 'catalog':operation('List task kinds, applicable settings, media roles and prompt templates'),
 'state':operation('Read machines, batch summaries and asset counts'),
 'machines.list':operation('List configured machines'),
 'machines.save':operation('Add/update a machine; blocked while its queue is active',{'config':'object (machine configuration)'},mutates=True),
 'machines.check':operation('Check Tela/VLM and GPU connectivity',ID,mutates=True),
 'machines.pause':operation('Pause/resume dispatch without stopping active work',{'id':'string','paused':'boolean'},mutates=True),
 'maintenance.prepare':operation('Inspect pinned versions/models; returns a preview id',{'kind':'install_tela | update_tela | update_hub | install_models','machine':'string'},{'options':'object (version, cuda or models)'},mutates=True),
 'maintenance.enqueue':operation('Queue a previously inspected maintenance preview',ID,mutates=True),
 'models.check':operation('Inspect installed models and installation sources; returns preview id',{'machine':'string'},{'models':'array of model ids; omitted = all'},mutates=True),
 'assets.list':operation('List active assets; deleted assets stay available to frozen history',optional=dict(PAGE,category='ref_char | ref_pics | ref_vids | ref_voice | ref_masks | ref_mods')),
 'assets.get':operation('Read asset details, descriptions and revision',ID),
 'assets.import':operation('Copy a local file into the library',{'path':'absolute local file path','category':'asset category'},{'name':'string'},mutates=True),
 'assets.scan':operation('Import existing ref_* folders',optional={'root':'local folder; defaults to local machine root'},mutates=True),
 'assets.edit':operation('Save character/scene descriptions',dict(REV,description='string'),{'scene':'string'},mutates=True),
 'assets.rename':operation('Rename an asset',dict(REV,name='string'),mutates=True),
 'assets.delete':operation('Remove from new selections; preserve frozen job inputs',REV,mutates=True),
 'assets.plan_missing_prompts':operation('Draft VLM jobs only for missing fields; preserve manual text',optional={'machine':'string; default local','cpu':'boolean'},mutates=True),
 'batches.list':operation('List batch summaries',optional=dict(PAGE,status='batch status',machine='machine id',newest='boolean')),
 'batches.plan':operation('Create reviewable jobs with frozen seeds and expanded Cartesian inputs',{'kind':'task kind from catalog','machine':'machine id'},
   {'files':'object of external paths: images, videos, audio, first_frames, last_frames, canvas, mask; paths on Hub host','name':'string','images':'array of asset ids','sources':'array of video ids (audio ids for lip)','voices':'array of audio ids',
    'prompt':'string (any format)','seed':'integer 0..4294967295 or null for random','megapixels':'number; default 1.2','aspect_ratio':'ratio e.g. 9:16, or original',
    'size':'legacy WxH; alternative to megapixels/aspect_ratio','seconds':'number','chunk_seconds':'number; segmented tasks, default 10',
    'overlap_seconds':'number; default 3','performer':'string','pose_priority':'boolean; default true','visual_draft':'boolean; allow generic segmented draft before VLM enhancement','cpu':'boolean; VLM only','vram_gb':'positive number in GiB or null; applicable render modes only',
    'task_only':'boolean; keep new FaceFix, Inpainting or Upscale files out of the library',
    'options':'object; mode-specific keys, including canvas_ids, first_frame_ids, last_frame_ids, audio, shots, auto_mask, mask_prompt, refmods'},mutates=True),
 'batches.enhance':operation('Queue VLM enhancement. By default successful prompts update unchanged drafts. Inspect batches.get jobs[].enhancement.applied',ID,{'ids':'array of draft job ids; default all eligible','route':'catalog story_routes id; default auto','machine':'VLM machine id; defaults to draft host','brief':'optional story and exact dialogue','auto_apply':'boolean, default true; false for manual review'},mutates=True),
 'batches.apply_enhancements':operation('Apply ready suggestions atomically to unchanged drafts',ID,{'workers':'optional mapping of draft job id to reviewed enhancement worker id','ids':'array of draft job ids; default all eligible'},mutates=True),
 'batches.resources':operation('Set/clear Tela VRAM budget on undispatched jobs only',dict(ID,vram_gb='positive number in GiB or null for automatic memory management'),mutates=True),
 'batches.get':operation('Read all per-job configs, status, revisions and elapsed_seconds',ID),
 'batches.enqueue':operation('Submit draft jobs to the durable machine queue',ID,mutates=True),
 'batches.reorder':operation('Reorder waiting batches',{'ids':'array of batch ids in desired order'},mutates=True),
 'batches.cancel':operation('Interrupt work; preserve history and partial final outputs',ID,mutates=True),
 'batches.delete':operation('Active: interrupt and preserve history; terminal: clear logs/intermediates, keep finals',ID,mutates=True),
 'batches.clear_completed':operation('Clear succeeded histories/logs/intermediates; retain flat final outputs',mutates=True),
 'jobs.get':operation('Read frozen config, revision, status, progress and elapsed_seconds',ID),
 'jobs.edit':operation('Edit an undispatched job; retry keeps dispatched settings',REV,{'vram_gb':'positive number in GiB or null; omit to preserve','prompt':'string','seed':'integer','shots':'array of shots or object with shots array; storyboard only'},mutates=True),
 'jobs.skip':operation('Skip one undispatched draft/queued job; retain history and continue other jobs',REV,mutates=True),
 'jobs.cancel':operation('Interrupt one dispatched job; collect partial finals and continue other jobs',REV,mutates=True),
 'jobs.retry':operation('Resume/retry interrupted or failed work using its frozen settings',ID,mutates=True),
 'jobs.logs':operation('Read incremental UTF-8 log text; feed returned offset into next read',ID,{'offset':'integer; default 0'}),
 'jobs.results':operation('Read final local file paths and job metadata, including elapsed_seconds',ID),
 'jobs.import_result':operation('Name and copy a finished artifact into the reusable asset library',dict(ID,name='string'),{'category':'asset category; auto by output type','artifact':'output.mp4 | output.png | output.wav | output.safetensors | comparison.mp4'},mutates=True),
 'jobs.import_refmod':operation('Name/register a finished RefMod (compatibility operation)',ID,{'name':'string'},mutates=True),
 'autostart':operation('Manage hidden Windows login startup',optional={'action':'enable | disable | status; default status'},mutates=True),
}
