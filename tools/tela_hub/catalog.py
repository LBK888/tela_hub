"""Shared UI/CLI task catalog. Numbers match the upstream showcase sections."""
SAMPLERS = ('lcm','euler','piflow','res_multistep','res_2s','er_sde','euler_ancestral','dpmpp_2m','dpmpp_2m_sde','dpmpp_3m_sde')

def task(label, section, output='mp4', defaults=None, help='', **extra):
    return dict(label=label, section=section, output=output, defaults=defaults or {}, help=help, **extra)

TASKS = {
 'motion':task('Motion control（用影片動作驅動圖片中的主角）',1,adapter='segments'),
 'swap':task('Character Swap（替換影片人物，保留原背景與動作）',1,adapter='segments'),
 'lip':task('Lip Sync（人物圖配長音訊，分段生成說話影片）',5,adapter='segments'),
 'multi_reference':task('Multi-Reference（融合多部影片、角色圖與聲音）',2,help='圖片、影片、聲音至少選一種；所選素材共同生成同一部影片，各類依勾選順序編號。',defaults={'audio':'generate'}),
 'native_long_video':task('Long Video（原生重疊視窗生成長影片）',3,defaults={'window_frames':141,'window_overlap':39,'window_blend':'average','window_rope':'local'}),
 'image':task('H3 Image（文字或參考圖生成高解析度靜圖）',4,'png',defaults={'image_vae':'auto'},profile='image'),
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

PICTURES = role('ref_pics,ref_char', '圖片參考（可選）')
VIDEOS = role('ref_vids', '動作影片（可選）')
VOICES = role('ref_voice', '聲音參考／指定音軌（可選）')
FORMS = {
 'motion':dict(fields=['resolution','seed','segments','performer','pose'],roles={'image':role('ref_pics','場景／人物圖（必選）',1),'source':role('ref_vids','動作影片（必選）',1)}),
 'swap':dict(fields=['resolution','seed','segments','performer'],roles={'image':role('ref_char','角色圖（必選）',1),'source':role('ref_vids','動作影片（必選）',1)}),
 'lip':dict(fields=['resolution','seed','segments'],roles={'image':role('ref_pics','人物圖（必選）',1),'source':role('ref_voice','說話音訊（必選）',1)}),
 'character_prompt':dict(fields=['cpu'],roles={'image':role('ref_char','角色圖（必選）',1)}),
 'motion_prompt':dict(fields=['cpu'],roles={'image':role('ref_pics','場景／人物圖（必選）',1)}),
 'multi_reference':dict(roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'native_long_video':dict(seconds=20,roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'image':dict(fields=['resolution','seed','prompt','advanced'],roles={'image':PICTURES}),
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
 'facefix':dict(fields=['resolution','seed','audio','prompt','advanced','face_mask'],canvas_role='source',roles={'image':role('ref_pics,ref_char','人臉參考圖（可多選，每張分別修復）',0,10000),'source':role('ref_vids','要修復的影片（至少一部）',0,10000),'voice':VOICES}),
 'flow_sampler':dict(roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'anyflow_video':dict(roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'upscale':dict(fields=['advanced'],roles={'image':role('ref_pics,ref_char','待放大的圖片（可多選）',0,10000),'source':role('ref_vids','待放大的影片（可多選）',0,10000)}),
}
for kind,mode in (('facefix','face_video'),('upscale','per_file'),('inpaint','per_canvas')):
    TASKS[kind]['batch']=mode
for kind, form in FORMS.items():
    TASKS[kind]['form'] = dict(fields=['resolution','seed','duration','audio','prompt','advanced'],seconds=5)
    TASKS[kind]['form'].update(form)
TASKS['refmod_build']['help']='圖片、影片或聲音至少選一項，烘焙為可重用的 RefMod；合計最多256個素材。'
TASKS['upscale']['help']='圖片和影片可一起選取，每個檔案各自放大，保留來源影格率與音軌。'
for kind in ('viggle_swap','viggle_edit'):TASKS[kind]['help']='Viggle Remake 為獨立模型架構，需要專用權重，無法以 Sulphur 直接替代；Video VAE 編解碼仍共用 INT8 權重。一般換角請選 Character Swap。'
TASKS['storyboard']['help']='逐鏡指定完整提示詞、長度與素材；共用參考素材可在下方選取。'
TASKS['keyframe_video']['help']='首幀與尾幀分別多選，依首幀 × 尾幀建立任務；只選一側時，每張各生成一部。可用同圖作循環。'
TASKS['reference_video']['help']='一般圖片動畫，生成音訊適合環境音、動作音效或配樂；也可鎖定既有音檔。每張圖片 × 每個聲音分別生成。'
TASKS['talking_video']['help']='人物說話影片：可生成文字對白，或鎖定既有音檔。生成對白可用 (S1) <d>[語言]逐字對白</d>；此格式為建議。'
for kind in ('reference_video','talking_video'):TASKS[kind]['audio_required']=True

# Editable starting points, shared by UI and CLI. Tokens resolve per output,
# after the Cartesian product, so each image keeps its own VLM description.
BASE='{{character}}\n{{scene}}\n'
TEMPLATES={
 'multi_reference':BASE+'Combine the selected references into one coherent scene. Preserve subject identities and make movement natural. Use only the intended reference actions and sounds; do not invent dialogue.',
 'native_long_video':BASE+'A continuous shot with natural, gradual movement. Maintain the same identity, clothing, setting and lighting throughout. Avoid cuts, sudden pose changes and repeated motion loops. Natural ambience; no invented dialogue.',
 'image':BASE+'Create one detailed still image with consistent anatomy, deliberate composition and natural lighting. Preserve the reference identity and visual style.',
 'reference_video':BASE+'Animate the reference with subtle, coherent subject and camera movement. Preserve identity, clothing and setting. Generate natural ambience and synchronized action sounds. No invented dialogue or music.',
 'talking_video':BASE+'A medium close-up of one speaker facing the camera. Natural expressions and small gestures; synchronize lips with the following exact dialogue. (S1) <d>[English] Hello, welcome to today\'s conversation.</d> Quiet room tone; no background music.',
 'pi_video':BASE+'A smooth, continuous shot with believable motion. Respect supplied first and last frames. Preserve identity, anatomy, composition and visual style. Natural ambience; no invented dialogue.',
 'keyframe_video':BASE+'Make a smooth, plausible transition from the supplied first frame to the supplied last frame. Follow the reference poses, camera framing and scene geometry. Keep identity and clothing consistent; avoid sudden cuts or morphing. Natural ambience; no invented dialogue.',
 'reference_cache':BASE+'A coherent scene based on the supplied references. Preserve subject identity, clothing and environment. Natural motion, stable anatomy and consistent lighting. No invented dialogue.',
 'viggle_swap':'{{character}}\n'+'Replace the main performer in <Video 1> with the reference character, including face, hair, body, clothing and accessories. Follow the source performer\'s full-body pose, timing and motion. Preserve the source video background, camera movement, framing and other people.',
 'viggle_edit':BASE+'Edit the main subject of <Video 1> according to the reference image. Describe the desired change here. Preserve source motion, timing, camera movement and everything outside the intended edit.',
 'refmod_render':BASE+'Use the selected RefMod identity and appearance consistently throughout a coherent shot. Natural movement, stable anatomy and realistic contact with the environment. Natural ambience; no invented dialogue.',
 'inpaint':'Redraw only the white mask region to match the desired reference subject or object. {{character}} Match the surrounding perspective, lighting, texture and visual style. Preserve the unmasked content and source timing.',
 'facefix':'Improve the face inside the supplied mask, matching the reference identity. {{character}} Preserve the original head pose, expression, gaze, lighting, body motion and background. Maintain temporal consistency.',
 'flow_sampler':BASE+'A continuous cinematic shot with natural movement and consistent lighting. Preserve identity, anatomy and composition. Natural ambience; no invented dialogue.',
 'anyflow_video':BASE+'Animate the supplied references with clear, natural motion. Keep identity, clothing, anatomy and environment consistent. Smooth camera movement, natural ambience and no invented dialogue.',
}
for kind,text in TEMPLATES.items():TASKS[kind]['prompt_template']=text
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

def supports_vram(kind):
    return kind in TASKS and TASKS[kind].get('adapter') not in ('vlm','maintenance') and kind!='refmod_build'

def catalog():
    # Labels are bilingual for API/agent discovery; prompts and IDs remain opaque.
    from copy import deepcopy
    import json
    from pathlib import Path
    english=json.loads(Path(__file__).with_name('static').joinpath('i18n-en.json').read_text(encoding='utf-8'))
    from .story_skills import choices
    tasks=deepcopy(TASKS)
    for kind,task in tasks.items():
        task['story_routes']=choices(kind)
        task['vram_budget_supported']=supports_vram(kind)
        task['label_en']=english[task['label']]
        task['help_en']=english.get(task['help'],task['help'])
        for role in task.get('form',{}).get('roles',{}).values():role['label_en']=english[role['label']]
    return {'languages':['zh-Hant','en'],'tasks':tasks,'samplers':list(SAMPLERS),'upstream':'https://github.com/sfumato-ai/tela#visual-showcase'}
