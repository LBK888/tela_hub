"""Shared UI/CLI task catalog. Numbers match the upstream showcase sections."""
SAMPLERS = ('lcm','euler','piflow','res_multistep','res_2s','er_sde','euler_ancestral','dpmpp_2m','dpmpp_2m_sde','dpmpp_3m_sde')

def task(label, section, output='mp4', defaults=None, help='', **extra):
    return dict(label=label, section=section, output=output, defaults=defaults or {}, help=help, **extra)

TASKS = {
 'motion':task('Motion control（用影片動作驅動圖片中的主角）',1,adapter='segments'),
 'swap':task('Character Swap（替換影片人物，保留原背景與動作）',1,adapter='segments'),
 'lip':task('Lip Sync（人物圖配長音訊，分段生成說話影片）',5,adapter='segments'),
 'multi_reference':task('Multi-Reference（融合多部影片、角色圖與聲音）',2,help='所選素材合成同一部影片；各類參考依勾選順序編號。',defaults={'audio':'generate'}),
 'native_long_video':task('Long Video（原生重疊視窗生成長影片）',3,defaults={'window_frames':141,'window_overlap':39,'window_blend':'average','window_rope':'local'}),
 'image':task('H3 Image（文字或參考圖生成高解析度靜圖）',4,'png',defaults={'image_vae':'auto'},profile='image'),
 'reference_video':task('I2V + Audio（把參考圖變成有聲影片）',4,defaults={'audio':'generate'}),
 'talking_video':task('Talking Head（按完整對白生成說話影片）',5,help='生成對白請用 (S1) 與 <d>[語言]逐字對白</d>；指定音檔則鎖定該聲音。',defaults={'audio':'generate'}),
 'pi_video':task('pi-H3 DWD（用蒸餾模型直接解碼影片）',5,profile='pi',defaults={'sampler':'piflow','steps':4,'cfg':1}),
 'keyframe_video':task('FL2VA（由首張與尾張影格控制影片）',6,profile='fl2va',help='在選項中指定 first_frame_id、last_frame_id；可用同圖作循環。'),
 'reference_cache':task('Reference Cache（重用參考編碼以加速生成）',7,defaults={'ref_cache':'auto'}),
 'viggle_swap':task('Viggle Swap（用專用模型替換影片角色）',8,profile='viggle_swap'),
 'viggle_edit':task('Viggle Edit（按提示詞編輯影片內容）',8,profile='viggle_edit'),
 'refmod_build':task('RefMod Build（把角色或場景烘焙為可重用參考）',9,'safetensors',defaults={'concept':'character','dtype':'f16'}),
 'refmod_render':task('RefMod Render（套用已烘焙的參考生成）',9),
 'storyboard':task('Storyboard（依有序分鏡與提示詞生成）',9,help='選項的 shots 是官方分鏡陣列；素材路徑使用 asset:素材ID。'),
 'inpaint':task('Inpainting（用遮罩局部重繪圖片或影片）',10,help='白色區域重繪、黑色保留；必須指定 canvas_id、mask_id。',defaults={'denoise':1}),
 'facefix':task('FaceFix（依臉部遮罩重繪並貼回影片）',10,help='需要臉部遮罩，不會自動偵測人臉。',defaults={'denoise':.65}),
 'flow_sampler':task('Flow Samplers（使用指定採樣器生成）',11,defaults={'sampler':'euler'}),
 'anyflow_video':task('AnyFlow 2.0（用匹配蒸餾權重快速生成影片）',12,profile='anyflow',minimum='0.5.6',defaults={'steps':4,'cfg':1,'sampler':'euler'}),
 'upscale':task('Upscale（用 RelayVSR／SeedVR2 放大圖片或影片）',0,defaults={'upscaler':'relayvsr'},minimum='0.5.19'),
 'character_prompt':task('角色 VLM 提示詞（辨識人物固定外觀）',0,adapter='vlm'),
 'motion_prompt':task('場景 VLM 提示詞（辨識角色、背景與畫風）',0,adapter='vlm'),
 'install_tela':task('安裝 Tela（在目標機器安裝原生引擎）',0,adapter='maintenance'),
 'update_tela':task('更新 Tela（安裝新版本並保留舊版）',0,adapter='maintenance'),
 'update_hub':task('更新 Tela Hub（更新本機控制台並重新啟動）',0,adapter='maintenance'),
}

def catalog():
    return {'tasks':TASKS,'samplers':list(SAMPLERS),'upstream':'https://github.com/sfumato-ai/tela#visual-showcase'}
