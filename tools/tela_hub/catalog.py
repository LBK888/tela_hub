"""Shared UI/CLI task catalog. Numbers match the upstream showcase sections."""
SAMPLERS = ('lcm','euler','piflow','res_multistep','res_2s','er_sde','euler_ancestral','dpmpp_2m','dpmpp_2m_sde','dpmpp_3m_sde')

def task(label, section, output='mp4', defaults=None, help='', **extra):
    return dict(label=label, section=section, output=output, defaults=defaults or {}, help=help, **extra)

TASKS = {
 'motion':task('Motion control（用影片動作驅動圖片中的主角）',1,adapter='segments'),
 'swap':task('Character Swap（替換影片人物，保留原背景與動作）',1,adapter='segments'),
 'lip':task('Lip Sync（人物圖配長音訊，分段生成說話影片）',5,adapter='segments'),
 'multi_reference':task('Multi-Reference（多素材合成單段影片）',2,help='至少選一份圖片、影片或聲音。每則提示詞獨立生成一部單段影片，共用所有參考素材。若要逐段續接，請選 Long Video。',defaults={'audio':'generate'}),
 'latent_decode':task('Latent Decode（合併與解碼）',3,minimum='0.6.1',defaults={'decode_format':'mp4','decode_overlap':'auto'},
    help='按選取順序合併 H3 Latent。自動比對失敗時請指定重疊幀數。'),
 'native_long_video':task('Long Video（多段續接成一部影片）',3,defaults={'latent_chain':True,'window_blend':'auto','window_rope':'local'},
    help='可共用多份參考素材，逐段延續動作與場景。可用 [Chunk 1]、[Chunk 2] 分行指定各段，或建立草稿後用「提示詞強化」分配劇情。未分段時各段共用提示詞。'),
 'image':task('H3 Image（文字或參考圖生成高解析度靜圖）',4,'png',defaults={'image_vae':'auto'},profile='image',batch='per_image'),
 'character_designer':task('H3 Image · Character Designer（角色設定表）',4,'png',defaults={'image_vae':'auto'},profile='image'),
 'image_edit':task('H3 Image（多圖參考）',4,'png',defaults={'image_vae':'auto'},profile='image',help='主要圖片為 Picture 1，次要參考依勾選順序編號。所有圖片共同編輯，不做素材配對批次；可用不同 seed 生成多張候選圖。'),
 'ideogram':task('Ideogram 4.6 dev（文字生圖）',0,'png',profile='ideogram',minimum='0.5.25',megapixels_default=1.1,
    help='無需參考圖。用引號標出畫面要出現的文字，並指定字型、配色和排版。'),
 'ideogram_edit':task('Ideogram 4.6 dev（多圖參考編輯）',0,'png',profile='ideogram',minimum='0.5.25',megapixels_default=1.1,
    help='第一張為主圖，其餘依勾選順序編號。局部修改可開啟背景鎖定，全圖轉換或融合建議關閉。'),
 'controlnet':task('ControlNet（H3 結構控制影片）',0,minimum='0.5.25',defaults={'audio':'none'},
    help='提供已處理的深度圖、骨架或 Canny 邊緣圖／影片。可另選外觀參考圖。起訖比例代表控制生效的採樣區間。'),
 'dub':task('Dub（保留影片重新配音）',0,minimum='0.5.25',defaults={'audio':'generate'},batch='per_video',
    help='每部影片各自配音，沿用原片畫面、解析度和片長。描述要生成的音效或對白。'),
 'extend':task('Extend（影片續接）',0,minimum='0.5.25',defaults={'audio':'generate'},
    help='指定開頭沿用的來源影格數。輸出長度包含開頭片段。硬鎖定時，含聲音用 39、90、141…幀，僅畫面用 5、22、39…幀。'),
 'reference_video':task('I2V + Audio（把參考圖變成有聲影片）',4,defaults={'audio':'generate'},batch='image_voice'),
 'talking_video':task('Talking Head（按完整對白生成說話影片）',5,help='生成對白請用 (S1) 與 <d>[語言]逐字對白</d>；指定音檔則鎖定該聲音。',defaults={'audio':'generate'},batch='image_voice'),
 'pi_video':task('pi-H3 DWD（用蒸餾模型直接解碼影片）',5,profile='pi',defaults={'sampler':'piflow','steps':4,'cfg':1,'shift':'12/3'}),
 'keyframe_video':task('FL2VA（由首張與尾張影格控制影片）',6,profile='fl2va',help='在首幀／尾幀圖片區選擇，兩者至少指定一張；可用同圖作循環。'),
 'reference_cache':task('Reference Cache（重用參考編碼以加速生成）',7,help='至少選一種參考；在同一次生成的去噪步驟間重用參考資訊。auto 視參考佔比決定是否啟用，可在進階選項設 ref_cache 為 dna 明確啟用。',defaults={'ref_cache':'auto'}),
 'viggle_swap':task('Viggle Swap（用專用模型替換影片角色）',8,profile='viggle_swap'),
 'viggle_edit':task('Viggle Edit（按提示詞編輯影片內容）',8,profile='viggle_edit'),
 'refmod_build':task('RefMod Build（把角色或場景烘焙為可重用參考）',9,'safetensors',defaults={'concept':'character','dtype':'f16'}),
 'refmod_render':task('RefMod Render（套用已烘焙的參考生成）',9),
 'storyboard':task('Storyboard（依有序分鏡與提示詞生成）',9,help='選項的 shots 是官方分鏡陣列；素材路徑使用 asset:素材ID。'),
 'inpaint':task('Inpainting（用遮罩局部重繪圖片或影片）',10,help='每個原始素材各生成一項。可用 SAM3.1 關鍵字追蹤一個目標，或手動提供遮罩。白色重繪，黑色保留。',defaults={'denoise':1}),
 'facefix_pro':task('FaceFix Pro（分鏡局部臉部修復）',10,minimum='0.5.25',batch='face_video',
    megapixels_default=None,aspect_ratio_default='original',
    defaults=dict(audio='forced',mask_prompt='face of the main character',sam3_threshold=.5,
                  face_target='reference',max_face_px=200,crop_mp=1,crop_scale=2,denoise=.4,steps=8,
                  blend_px=50,face_vae='fp16',split_scenes=True,vosr2=True,preview_only=False)),
 'facefix':task('FaceFix（自動追蹤臉部並局部修復）',10,help='可用 SAM3.1 依文字自動偵測、追蹤臉部並產生遮罩，或選擇手動 mask。預設保留原影片音訊；未偵測到臉會停止，不會改成全畫面重繪。',defaults={'denoise':.5,'auto_mask':'sam3','audio':'forced'}),
 'flow_sampler':task('Flow Samplers（使用指定採樣器生成）',11,defaults={'sampler':'euler'}),
 'anyflow_video':task('AnyFlow 2.0（用匹配蒸餾權重快速生成影片）',12,profile='anyflow',minimum='0.5.6',defaults={'steps':4,'cfg':1,'sampler':'euler','shift':'12/3'}),
 'upscale':task('Upscale（用 RelayVSR／SeedVR2 放大圖片或影片）',0,defaults={'upscaler':'relayvsr'},minimum='0.5.19'),
 'character_prompt':task('角色 VLM 提示詞（辨識人物固定外觀）',0,adapter='vlm'),
 'motion_prompt':task('場景 VLM 提示詞（辨識角色、背景與畫風）',0,adapter='vlm'),
 'install_tela':task('安裝 Tela（在目標機器安裝原生引擎）',0,adapter='maintenance'),
 'update_tela':task('更新 Tela（安裝新版本並保留舊版）',0,adapter='maintenance'),
 'update_hub':task('更新 Tela Hub（更新本機控制台並重新啟動）',0,adapter='maintenance'),
 'install_models':task('檢查與安裝模型（複製既有權重並補齊專用模型）',0,adapter='maintenance'),
}

# Each role describes a media input independently of the output format.
def role(categories, label, minimum=0, maximum=16):
    return dict(categories=categories.split(','), label=label, min=minimum, max=maximum)

PICTURES = role('ref_pics,ref_char,ref_objects', '圖片參考（可選）')
VIDEOS = role('ref_vids', '動作影片（可選）')
VOICES = role('ref_voice', '聲音參考／指定音軌（可選）')
FORMS = {
 'motion':dict(fields=['resolution','seed','segments','pose'],roles={'image':role('ref_pics','場景／人物圖（必選）',1),'source':role('ref_vids','動作影片（必選）',1)}),
 'swap':dict(fields=['resolution','seed','segments','performer'],roles={'image':role('ref_char','角色包（必選）',1),'source':role('ref_vids','動作影片（必選）',1)}),
 'lip':dict(fields=['resolution','seed','segments'],roles={'image':role('ref_pics','人物圖（必選）',1),'source':role('ref_voice','說話音訊（必選）',1)}),
 'character_prompt':dict(fields=['cpu'],roles={'image':role('ref_char','角色包（必選）',1)}),
 'motion_prompt':dict(fields=['cpu'],roles={'image':role('ref_pics','場景／人物圖（必選）',1)}),
 'multi_reference':dict(roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'latent_decode':dict(fields=['advanced','decode'],roles={'source':role('ref_latents','Latent 片段（按選取順序）',1,500)}),
 'native_long_video':dict(seconds=20,fields=['resolution','seed','duration','target_segments','audio','prompt','advanced'],roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'image':dict(fields=['resolution','seed','prompt','advanced'],roles={'image':role('ref_pics,ref_char','圖片參考（每張各自生成，可不選）',0,10000)}),
 'character_designer':dict(fields=['seed','designer','image_count','advanced'],roles={
     'image':role('ref_pics,ref_char','圖片參考（主要）',1,1),'secondary':role('ref_pics,ref_char','部位參考（最多 3 張）',0,3)}),
 'image_edit':dict(fields=['resolution','seed','prompt','advanced','image_count'],roles={'image':role('ref_pics,ref_char','圖片參考（主要）',1,1),'secondary':role('ref_pics,ref_char','次要參考（可多選）',0,15)}),
 'ideogram':dict(fields=['resolution','seed','prompt','advanced','image_count'],roles={}),
 'ideogram_edit':dict(fields=['resolution','seed','prompt','advanced','image_count','snapback'],roles={'image':role('ref_pics,ref_char','圖片參考（主要）',1,1),'secondary':role('ref_pics,ref_char','次要參考（可多選）',0,15)}),
 'controlnet':dict(fields=['resolution','seed','duration','audio','prompt','advanced','controlnet'],roles={'source':role('ref_pics,ref_char,ref_vids','結構控制圖／影片（必選）',1,1),'image':PICTURES}),
 'dub':dict(fields=['seed','prompt','advanced'],roles={'source':role('ref_vids','配音影片（必選，可多選）',1,10000)}),
 'extend':dict(fields=['resolution','seed','duration','prompt','advanced','extend'],roles={'source':role('ref_vids,ref_latents','續接影片或 Latent（必選）',1,1)}),
 'reference_video':dict(roles={'image':role('ref_pics,ref_char','參考圖片（必選）',1),'voice':VOICES}),
 'talking_video':dict(roles={'image':PICTURES,'voice':VOICES}),
 'pi_video':dict(fields=['resolution','seed','duration','audio','prompt','advanced','keyframes'],roles={'voice':VOICES}),
 'keyframe_video':dict(fields=['resolution','seed','duration','audio','prompt','advanced','keyframes'],roles={'voice':VOICES}),
 'reference_cache':dict(roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'viggle_swap':dict(roles={'image':role('ref_pics,ref_char','角色／固定影格圖片（必選）',1),'source':role('ref_vids','動作影片（必選一部）',1,1)}),
 'viggle_edit':dict(roles={'image':role('ref_pics,ref_char','編輯／固定影格圖片（必選）',1),'source':role('ref_vids','原始影片（必選一部）',1,1)}),
 'refmod_build':dict(fields=['refmod_name','advanced'],roles={'image':role('ref_pics,ref_char','圖片參考（可選）',0,256),'source':role('ref_vids','影片參考（可選）',0,256),'voice':role('ref_voice','聲音參考（可選）',0,256)}),
 'refmod_render':dict(fields=['resolution','seed','duration','audio','prompt','advanced','refmods'],roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'storyboard':dict(fields=['resolution','seed','advanced','shots'],roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'inpaint':dict(fields=['resolution','seed','audio','prompt','advanced','canvas'],roles={'image':PICTURES,'voice':VOICES}),
 'facefix_pro':dict(fields=['resolution','seed','prompt','advanced','face_pro'],canvas_role='source',roles={
    'image':role('ref_pics,ref_char','主角參考圖（參考匹配時必選）',0,10000),
    'source':role('ref_vids','要修復的影片（至少一部）',1,10000)}),
 'facefix':dict(fields=['resolution','seed','audio','prompt','advanced','face_mask'],canvas_role='source',roles={'image':role('ref_pics,ref_char','人臉參考圖（可多選，每張分別修復）',0,10000),'source':role('ref_vids','要修復的影片（至少一部）',0,10000),'voice':VOICES}),
 'flow_sampler':dict(roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'anyflow_video':dict(roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'upscale':dict(fields=['advanced'],roles={'image':role('ref_pics,ref_char','待放大的圖片（可多選）',0,10000),'source':role('ref_vids','待放大的影片（可多選）',0,10000)}),
}
for kind,mode in (('facefix','face_video'),('upscale','per_file'),('inpaint','per_canvas')):
    TASKS[kind]['batch']=mode
for kind, form in FORMS.items():
    for slot in ('image','secondary'):
        categories=form.get('roles',{}).get(slot,{}).get('categories',[])
        if categories and kind in ('image','image_edit','ideogram_edit','reference_video','refmod_build','upscale','viggle_edit') and 'ref_objects' not in categories:
            categories.append('ref_objects')
    TASKS[kind]['form'] = dict(fields=['resolution','seed','duration','audio','prompt','advanced'],seconds=5)
    TASKS[kind]['form'].update(form)
TASKS['refmod_build']['help']='圖片、影片或聲音至少選一項，烘焙為可重用的 RefMod；合計最多256個素材。'
TASKS['upscale']['help']='圖片和影片可一起選取，每個檔案各自放大，保留來源影格率與音軌。'
for kind in ('viggle_swap','viggle_edit'):TASKS[kind]['help']='Viggle Remake 為獨立模型架構，需要專用權重，無法以 Sulphur 直接替代；Video VAE 編解碼仍共用 INT8 權重。一般換角請選 Character Swap。'
TASKS['storyboard']['help']='逐鏡指定完整提示詞、長度與素材；共用參考素材可在下方選取。'
TASKS['keyframe_video']['help']='首幀與尾幀分別多選，依首幀 × 尾幀建立任務；只選一側時，每張各生成一部。可用同圖作循環。'
TASKS['reference_video']['help']='一般圖片動畫，生成音訊適合環境音、動作音效或配樂；也可鎖定既有音檔。每張圖片 × 每個聲音分別生成。'
TASKS['talking_video']['help']='人物說話影片：可生成文字對白，或鎖定既有音檔。生成對白可用 (S1) <d>[語言]逐字對白</d>；此格式為建議。'
TASKS['image']['help']='不選圖片時使用文字生圖；多選圖片時，每張各自套用同一份 prompt，每項工作最多一張參考圖。'
TASKS['motion']['pose_alignment_supported']=True
TASKS['facefix'].update(megapixels_default=None,aspect_ratio_default='original')
for kind in ('image','image_edit'):TASKS[kind]['megapixels_default']=2.0
for kind in ('reference_video','talking_video'):TASKS[kind]['audio_required']=True

# Editable starting points, shared by UI and CLI. Tokens resolve per output,
# after the Cartesian product, so each image keeps its own VLM description.
BASE='{{character}}\n{{scene}}\n'
TEMPLATES={
 'multi_reference':BASE+'Combine the selected references into one coherent scene. Preserve subject identities and make movement natural. Use only the intended reference actions and sounds; do not invent dialogue.',
 'native_long_video':BASE+'One continuous take. Preserve facial features, clothing, landmarks, light direction and camera axis. Carry each movement forward from its current position and velocity. Keep objects where they were placed. Each action and contact sound happens once. Maintain continuous ambience without invented dialogue.',
 'image':BASE+'Create one detailed still image with consistent anatomy, deliberate composition and natural lighting. Preserve the reference identity and visual style.',
 'reference_video':BASE+'Animate the reference with subtle, coherent subject and camera movement. Preserve identity, clothing and setting. Generate natural ambience and synchronized action sounds. No invented dialogue or music.',
 'talking_video':BASE+'A medium close-up of one person facing the camera. Natural expressions and small gestures. Speak only the supplied lines, once each, with synchronized lips during each phrase. Relax between phrases. Quiet room tone.',
 'pi_video':BASE+'A smooth, continuous shot with believable motion. Respect supplied first and last frames. Preserve identity, anatomy, composition and visual style. Natural ambience; no invented dialogue.',
 'keyframe_video':BASE+'Make a smooth, plausible transition from the supplied first frame to the supplied last frame. Follow the reference poses, camera framing and scene geometry. Keep identity and clothing consistent; avoid sudden cuts or morphing. Natural ambience; no invented dialogue.',
 'reference_cache':BASE+'A coherent scene based on the supplied references. Preserve subject identity, clothing and environment. Natural motion, stable anatomy and consistent lighting. No invented dialogue.',
 'viggle_swap':'{{character}}\n'+'Replace the main performer in <Video 1> with the reference character, including face, hair, body, clothing and accessories. Follow the source performer\'s full-body pose, timing and motion. Preserve the source video background, camera movement, framing and other people.',
 'viggle_edit':BASE+'Edit the main subject of <Video 1> according to the reference image. Describe the desired change here. Preserve source motion, timing, camera movement and everything outside the intended edit.',
 'refmod_render':BASE+'Use the selected RefMod identity and appearance consistently throughout a coherent shot. Natural movement, stable anatomy and realistic contact with the environment. Natural ambience; no invented dialogue.',
 'inpaint':'Redraw only the white mask region to match the desired reference subject or object. {{character}} Match the surrounding perspective, lighting, texture and visual style. Preserve the unmasked content and source timing.',
 'facefix_pro':'Restore the masked face to match the person in <Picture 1>. Reconstruct clear, natural eyes, lips and skin detail. Follow the original performance exactly, preserving expression, gaze, head direction, lighting and lip sync throughout.',
 'facefix':'Improve the face inside the supplied mask, matching the reference identity. {{character}} Preserve the original head pose, expression, gaze, lighting, body motion and background. Maintain temporal consistency.',
 'flow_sampler':BASE+'A continuous cinematic shot with natural movement and consistent lighting. Preserve identity, anatomy and composition. Natural ambience; no invented dialogue.',
 'anyflow_video':BASE+'Animate the supplied references with clear, natural motion. Keep identity, clothing, anatomy and environment consistent. Smooth camera movement, natural ambience and no invented dialogue.',
}
for kind,text in TEMPLATES.items():TASKS[kind]['prompt_template']=text
TASKS['facefix_pro']['prompt_template_locked']=TEMPLATES['facefix_pro']
TASKS['image_edit']['prompt_templates']=[
 {'id':'replace_person','label':'人物取代','label_en':'Replace person','prompt':'Replace the main person in <Picture 1> with the person from <Picture 2>. Preserve the identity, face, hair and clothing from <Picture 2>. Match the pose, camera angle, framing, lighting and background of <Picture 1>. Keep all other elements unchanged.'},
 {'id':'place_in_scene','label':'人物融入場景','label_en':'Place person in scene','prompt':'Use <Picture 1> as the main scene. Place the person from <Picture 2> naturally in this scene. Preserve their face, hairstyle, body proportions and clothing. Match the perspective, scale, light direction, color temperature and contact shadows of <Picture 1>. Describe the intended position and action here.'},
 {'id':'replace_object','label':'更換主照片物體','label_en':'Replace object','prompt':'In <Picture 1>, replace the specified object with the object from <Picture 2>. Describe the target object here. Preserve the reference object shape, material and details. Match the main image perspective, scale, lighting and contact shadows. Keep the rest of <Picture 1> unchanged.'},
 {'id':'outfit','label':'更換衣物','label_en':'Change outfit','prompt':'Dress the person in <Picture 1> in the outfit shown in <Picture 2>. Preserve the face, hairstyle, body proportions, pose, camera angle and background of <Picture 1>. Fit the new clothing naturally with realistic folds, seams and lighting. Transfer clothing only, not the identity of the person in <Picture 2>.'},
 {'id':'style','label':'風格轉換','label_en':'Transfer style','prompt':'Transfer the visual style, color palette, textures and rendering technique of <Picture 2> to <Picture 1>. Preserve the subjects, identities, pose, composition and scene geometry of <Picture 1>. Use <Picture 2> for style only.'},
 {'id':'fusion','label':'多人物融合','label_en':'Combine people','prompt':'Create one coherent image using <Picture 1> as the main composition and setting. Include the people from the additional references, preserving each person distinct identity, face, hairstyle and clothing. Specify which person goes where. Match scale, perspective, lighting and shadows; avoid blending identities or adding duplicate people.'},
]
TASKS['image_edit']['prompt_template']=TASKS['image_edit']['prompt_templates'][0]['prompt']
TASKS['image_edit']['prompt_guide']='https://github.com/MiniMax-AI/MiniMax-H3-Image#prompting-tips'
for kind in ('reference_video','talking_video'):
    TASKS[kind]['prompt_template_locked']=BASE+('One speaker facing the camera. Synchronize mouth movements exactly with the supplied audio; preserve its words, timing and delivery. Natural expressions and small gestures. No added dialogue or music.' if kind=='talking_video' else 'Animate the reference in time with the supplied soundtrack. Preserve identity, clothing and setting. If the subject speaks, synchronize lips to the existing words. Keep the provided audio unchanged; no additional dialogue.')
TASKS['storyboard']['shots_template']=[
 {'seconds':3,'prompt':BASE+'An establishing shot introducing the subject and setting. Slow, natural movement; no invented dialogue.'},
 {'seconds':3,'first_frame':'prev','prompt':BASE+'Continue seamlessly from the previous shot with a gentle camera move closer. Preserve identity, clothing and lighting; no invented dialogue.'},
]
for kind in ('motion','swap','lip','character_prompt','motion_prompt'):
    for value in TASKS[kind]['form']['roles'].values():value['max']=10000
for kind in ('reference_video','talking_video'):
    TASKS[kind]['form']['roles']={name:dict(value,max=10000) for name,value in TASKS[kind]['form']['roles'].items()}

for kind in ('ideogram','ideogram_edit'):
    TASKS[kind]['defaults']=dict(checkpoint='ideogram_4.6_int8_convrot.safetensors',
        text_encoder='qwen3vl_8b_int8_convrot.safetensors',vae='flux2-vae.safetensors',steps=12)
TASKS['ideogram_edit']['defaults']['snapback']='off'
TASKS['ideogram']['prompt_template']='A minimalist editorial poster featuring the exact words "OPEN STUDIO" in bold black type, warm ivory paper, a cobalt blue geometric shape and generous margins.'
TASKS['ideogram_edit']['prompt_templates']=[dict(t,prompt=t['prompt'].replace('<Picture 1>','the first image').replace('<Picture 2>','the second image')) for t in TASKS['image_edit']['prompt_templates']]
TASKS['ideogram_edit']['prompt_templates'].insert(0,dict(id='lettering',label='替換海報文字',label_en='Replace poster lettering',
    prompt='In the first image, replace only the headline with "OPEN STUDIO". Match the original font, ink texture, alignment and perspective. Preserve all other text and artwork.'))
TASKS['ideogram_edit']['prompt_template']='Edit the first image. Preserve the composition and lighting. Describe the change here.'
TASKS['ideogram_edit']['prompt_guide']='https://github.com/sfumato-ai/tela/blob/v0.5.25/skills/tela/models/ideogram-4.6.md'
TASKS['controlnet']['prompt_template']='Follow the supplied structure precisely. Natural movement, consistent shapes, steady camera.'
TASKS['dub']['prompt_template']='Foley sound only. Soft footsteps and rustling leaves, synchronized to visible movement. No music.'
TASKS['extend']['prompt_template']='Continue the opening shot smoothly with the same subject, light and camera motion. Natural ambient sound only.'
for kind in ('motion','swap','lip','image','image_edit','reference_video','multi_reference','keyframe_video','talking_video','flow_sampler','pi_video','anyflow_video','reference_cache','refmod_render'):
    TASKS[kind]['form']['fields'].append('spectral')

def supports_vram(kind):
    return kind in TASKS and TASKS[kind].get('adapter') not in ('vlm','maintenance') and kind!='refmod_build'

LORA_TASKS=frozenset(['motion','swap','lip','image','image_edit','character_designer','ideogram','ideogram_edit','multi_reference','reference_video','talking_video','controlnet','dub','extend','flow_sampler','keyframe_video','native_long_video','reference_cache','storyboard','inpaint','facefix','facefix_pro','refmod_render'])

LATENT_FIELDS={
 'native_long_video':('latent_chain','prefix_noise_aug','keep_latent','initial_latent_id','latent_lengths'),
 'extend':('anchor_side','prefix_noise_aug','keep_latent'),
 'latent_decode':('decode_format','decode_overlap','decode_overlaps'),
 **{k:('latent_upscaler','spark_warmup','keep_latent') for k in ('image','image_edit','multi_reference','reference_video','talking_video')},
}

def catalog():
    # Labels are bilingual for API/agent discovery; prompts and IDs remain opaque.
    from copy import deepcopy
    import json
    from pathlib import Path
    english=json.loads(Path(__file__).with_name('static').joinpath('i18n-en.json').read_text(encoding='utf-8'))
    from .story_skills import choices
    from .model_catalog import latent_choices
    tasks=deepcopy(TASKS)
    from .designer import choices as designer_choices
    tasks['character_designer']['designer']=designer_choices()
    for kind,task in tasks.items():
        task['lora_modes']=(['fold'] if kind.startswith('ideogram') else ['fold','branch']) if kind in LORA_TASKS else []
        if kind in ('native_long_video','extend','latent_decode','image','image_edit','multi_reference','reference_video','talking_video'):
            task['latent_options']={'minimum':'0.6.1','fields':list(LATENT_FIELDS[kind])}
            if 'latent_upscaler' in LATENT_FIELDS[kind]:
                task['latent_options']['upscalers']=latent_choices(kind)
        if kind=='motion':task['pose_methods']=['ideogram','outline','controlnet','h3']
        if kind=='upscale':task['upscalers']=['relayvsr','seedvr2','seedvr2-7b']
        if 'spectral' in task.get('form',{}).get('fields',[]):task['spectral_modes']=['off','on','speed']
        task['story_routes']=choices(kind)
        task['vram_budget_supported']=supports_vram(kind)
        task['label_en']=english[task['label']]
        task['help_en']=english.get(task['help'],task['help'])
        for role in task.get('form',{}).get('roles',{}).values():role['label_en']=english[role['label']]
    return {'languages':['zh-Hant','en'],'tasks':tasks,'samplers':list(SAMPLERS),'upstream':'https://github.com/sfumato-ai/tela#visual-showcase'}
