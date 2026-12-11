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
 'inpaint':task('Inpainting（用遮罩局部重繪圖片或影片）',10,help='白色區域重繪、黑色保留；必須指定 canvas_id、mask_id。',defaults={'denoise':1}),
 'facefix':task('FaceFix（依臉部遮罩重繪並貼回影片）',10,help='需要臉部遮罩，不會自動偵測人臉。',defaults={'denoise':.65}),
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
 'refmod_build':dict(fields=['advanced'],roles={'image':role('ref_pics,ref_char','圖片參考（可選）',0,256),'source':role('ref_vids','影片參考（可選）',0,256),'voice':role('ref_voice','聲音參考（可選）',0,256)}),
 'refmod_render':dict(fields=['resolution','seed','duration','audio','prompt','advanced','refmods'],roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'storyboard':dict(fields=['resolution','seed','advanced','shots'],roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'inpaint':dict(fields=['resolution','seed','audio','prompt','advanced','canvas'],roles={'image':PICTURES,'voice':VOICES}),
 'facefix':dict(fields=['resolution','seed','audio','prompt','advanced','canvas'],roles={'image':PICTURES,'voice':VOICES}),
 'flow_sampler':dict(roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'anyflow_video':dict(roles={'image':PICTURES,'source':VIDEOS,'voice':VOICES}),
 'upscale':dict(fields=['advanced'],roles={'image':role('ref_pics,ref_char','待放大的圖片（與影片擇一）',0,1),'source':role('ref_vids','待放大的影片（與圖片擇一）',0,1)}),
}
for kind, form in FORMS.items():
    TASKS[kind]['form'] = dict(fields=['resolution','seed','duration','audio','prompt','advanced'],seconds=5)
    TASKS[kind]['form'].update(form)
TASKS['refmod_build']['help']='圖片、影片或聲音至少選一項，烘焙為可重用的 RefMod；合計最多256個素材。'
TASKS['upscale']['help']='選擇一張圖片或一部影片，依倍率放大；保留來源影格率與音軌。'
TASKS['storyboard']['help']='逐鏡指定完整提示詞、長度與素材；共用參考素材可在下方選取。'
for kind in ('motion','swap','lip','character_prompt','motion_prompt'):
    for value in TASKS[kind]['form']['roles'].values():value['max']=10000
for kind in ('reference_video','talking_video'):
    TASKS[kind]['form']['roles']={name:dict(value,max=10000) for name,value in TASKS[kind]['form']['roles'].items()}

def catalog():
    return {'tasks':TASKS,'samplers':list(SAMPLERS),'upstream':'https://github.com/sfumato-ai/tela#visual-showcase'}
