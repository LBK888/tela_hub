"""Pinned official weights; DWD folding uses the compatible INT8 FL2VA base."""
MODELS = {'fl2va_nvfp4': {'name': 'minimax-h3-fl2va-nvfp4.safetensors',
                 'category': 'diffusion_models',
                 'repo': 'sfumato-ai/MiniMax-H3-NVFP4',
                 'file': 'dit/minimax-h3-fl2va-nvfp4.safetensors',
                 'revision': '6af851af6324d21d9791bda0a7492effe707185e',
                 'bytes': 12830127120,
                 'sha256': '3128710e4f35bf059a66aa2ffa35c3c85054ded666a80ade8792f37d871b6f1a'},
 'fl2va_int4': {'name': 'minimax-h3-fl2va-int4.safetensors',
                'category': 'diffusion_models',
                'repo': 'sfumato-ai/MiniMax-H3-INT4',
                'file': 'dit/minimax-h3-fl2va-int4.safetensors',
                'revision': '7b3aca37f1a8447cf60e64108a0e6ae12a5cec2b',
                'bytes': 11776375210,
                'sha256': '2ac9f51e2aa70aa4e2808fd0c8d3f8d45965a5b5bf2e2242728fb0bccee47153'},
 'fl2va': {'variant': {'nvfp4': 'fl2va_nvfp4', 'int4': 'fl2va_int4'}},
 'ref2va_base_nvfp4': {'name': 'minimax-h3-ref2va-nvfp4.safetensors',
                       'category': 'diffusion_models',
                       'repo': 'sfumato-ai/MiniMax-H3-NVFP4',
                       'file': 'dit/minimax-h3-ref2va-nvfp4.safetensors',
                       'revision': '6af851af6324d21d9791bda0a7492effe707185e',
                       'bytes': 12827374648,
                       'sha256': '060c38e988c9796789fe6c1934bad439912112d2f3a33f520af7edc4bbda82ac'},
 'ref2va_base_int4': {'name': 'minimax-h3-ref2va-int4.safetensors',
                      'category': 'diffusion_models',
                      'repo': 'sfumato-ai/MiniMax-H3-INT4',
                      'file': 'dit/minimax-h3-ref2va-int4.safetensors',
                      'revision': '7b3aca37f1a8447cf60e64108a0e6ae12a5cec2b',
                      'bytes': 11773628456,
                      'sha256': '158ea7d687b3d91a71a99eb6ebbac342b11a651d8c34481331be88ecac69d7ea'},
 'ref2va_base': {'variant': {'nvfp4': 'ref2va_base_nvfp4', 'int4': 'ref2va_base_int4'}},
 'viggle_swap_nvfp4': {'name': 'viggle-remake-swap-nvfp4.safetensors',
                       'category': 'diffusion_models',
                       'repo': 'sfumato-ai/Viggle-Remake-NVFP4',
                       'file': 'dit/viggle-remake-swap-nvfp4.safetensors',
                       'revision': '5751227c04b3051f86f41cbf7870fd4464c75486',
                       'bytes': 12830127120,
                       'sha256': '45e495aefc6631ee41379b55366b482fbff805633ebc4b522d2de40fb2c8c540'},
 'viggle_swap_int4': {'name': 'viggle-remake-swap-int4.safetensors',
                      'category': 'diffusion_models',
                      'repo': 'sfumato-ai/Viggle-Remake-INT4',
                      'file': 'dit/viggle-remake-swap-int4.safetensors',
                      'revision': '1bd2d4455814c56d6baa5e371115674e47a85c2d',
                      'bytes': 11776381104,
                      'sha256': '419b62125442d76f6e3b6a5dab946bd2edef53908288c26017f1e577bd885988'},
 'viggle_swap': {'variant': {'nvfp4': 'viggle_swap_nvfp4', 'int4': 'viggle_swap_int4'}},
 'viggle_edit_nvfp4': {'name': 'viggle-remake-edit-nvfp4.safetensors',
                       'category': 'diffusion_models',
                       'repo': 'sfumato-ai/Viggle-Remake-NVFP4',
                       'file': 'dit/viggle-remake-edit-nvfp4.safetensors',
                       'revision': '5751227c04b3051f86f41cbf7870fd4464c75486',
                       'bytes': 12830127120,
                       'sha256': '4723d73e97599d5894707e1e5d49bcc7ac7d00f90628e57314299dd5c0363b11'},
 'viggle_edit_int4': {'name': 'viggle-remake-edit-int4.safetensors',
                      'category': 'diffusion_models',
                      'repo': 'sfumato-ai/Viggle-Remake-INT4',
                      'file': 'dit/viggle-remake-edit-int4.safetensors',
                      'revision': '1bd2d4455814c56d6baa5e371115674e47a85c2d',
                      'bytes': 11776381104,
                      'sha256': '15ceee74666c223978fe9f60e0e19f78e2118adf914e9d1f96d80f09dbf466ad'},
 'viggle_edit': {'variant': {'nvfp4': 'viggle_edit_nvfp4', 'int4': 'viggle_edit_int4'}},
 'pi_dwd': {'name': 'pi_h3_1_5_4step_dwd_adapter_int8_convrot.safetensors',
            'category': 'loras',
            'repo': 'Lakonik/pi-H3',
            'file': 'pi_h3_1_5_4step_dwd_adapter_int8_convrot.safetensors',
            'revision': 'dc5e89e06d898f014f705e6b1108fa5b25f3b396',
            'bytes': 2192176240,
            'sha256': '107f17aa1b6e4e228f0fdfd7620090546c6b23fdc6a90d515a33dcfff7b7f3a6'},
 'anyflow_ref': {'name': 'anyflow2_h3_ref2va_33b_4step_bf16.safetensors',
                 'category': 'loras',
                 'repo': 'sfumato-ai/AnyFlow2-H3-safetensors',
                 'file': 'anyflow2_h3_ref2va_33b_4step_bf16.safetensors',
                 'revision': '307aed09492004934638de633180ac1b718b82fb',
                 'bytes': 2781163424,
                 'sha256': 'edd7064a18d9d491be483fae8474800cd3d9a60ef6295c9b2d46493448251262'},
 'anyflow_t2v': {'name': 'anyflow2_h3_t2va_33b_4step_bf16.safetensors',
                 'category': 'loras',
                 'repo': 'sfumato-ai/AnyFlow2-H3-safetensors',
                 'file': 'anyflow2_h3_t2va_33b_4step_bf16.safetensors',
                 'revision': '307aed09492004934638de633180ac1b718b82fb',
                 'bytes': 2781163424,
                 'sha256': '22234786c8abab54e06c4dabfc848ab0815b4b06f298be05184a053f563d5f9e'},
 'relayvsr': {'name': 'relayvsr_x2_lightx2v_int8_convrot.safetensors',
              'category': 'diffusion_models',
              'repo': 'Comfy-Org/RelayVSR',
              'file': 'diffusion_models/relayvsr_x2_lightx2v_int8_convrot.safetensors',
              'revision': '202c35eb0a5bb64b7017d5a09ea9acea87b7a081',
              'bytes': 5163295248,
              'sha256': '240e75e0c17cf2845d559b25254a230ff7458f81449d7a8c5e7e3fb8275c7b3c'},
 'relay_vae': {'name': 'relayvsr_flash_vae_x2_fp32.safetensors',
               'category': 'vae',
               'repo': 'Comfy-Org/RelayVSR',
               'file': 'vae/relayvsr_flash_vae_x2_fp32.safetensors',
               'revision': '202c35eb0a5bb64b7017d5a09ea9acea87b7a081',
               'bytes': 127759464,
               'sha256': 'b5bb0339acb5b52545911ea29a51b4c5b805776a779222b5a14591571f42e21c'},
 'seedvr2': {'name': 'seedvr2_3b_int8_convrot.safetensors',
             'category': 'diffusion_models',
             'repo': 'Comfy-Org/SeedVR2',
             'file': 'diffusion_models/seedvr2_3b_int8_convrot.safetensors',
             'revision': 'a31b4bb015e3c4c5e0f518cfbe071c808e3929ce',
             'bytes': 3458259704,
             'sha256': 'c3dec8bcc5916843a8a858572970597462e1f2dc598d6dfd818f6cd40f53a157'},
 'seedvr_vae': {'name': 'seedvr2_ema_vae_fp16.safetensors',
                'category': 'vae',
                'repo': 'Comfy-Org/SeedVR2',
                'file': 'vae/seedvr2_ema_vae_fp16.safetensors',
                'revision': 'a31b4bb015e3c4c5e0f518cfbe071c808e3929ce',
                'bytes': 501324814,
                'sha256': '20678548f420d98d26f11442d3528f8b8c94e57ee046ef93dbb7633da8612ca1'},
 'image': {'name': 'minimax_h3_image_pruned_int8_convrot.safetensors',
           'category': 'diffusion_models',
           'repo': 'Comfy-Org/MiniMax-H3-Image',
           'file': 'diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors',
           'revision': 'bacff39403ac8e4a4cb6e34d5a130455b3da3bf2',
           'bytes': 20979314802,
           'sha256': '83eb140f1ff95c068f8a6886e6d3f3d0d4ab2e07bb2fe6d2ef992a51146ee622'},
 'text_encoder': {'name': 'qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors',
                  'category': 'text_encoders'},
 'video_vae': {'name': 'minimax_h3_video_vae_fp16.safetensors',
               'category': 'vae',
               'repo': 'Comfy-Org/MiniMax-H3',
               'file': 'vae/minimax_h3_video_vae_fp16.safetensors',
               'revision': '4b53a35191437de05370da548e59aeabe2a5a09a',
               'bytes': 5207808496,
               'sha256': '7c1f131492e7eddacaac9069a61b81bdd39de5cc96561e677c5eab1cdce5e522'},
 'audio_vae': {'name': 'minimax_h3_audio_vae_fp32.safetensors',
               'category': 'vae',
               'repo': 'Comfy-Org/MiniMax-H3',
               'file': 'vae/minimax_h3_audio_vae_fp32.safetensors',
               'revision': '4b53a35191437de05370da548e59aeabe2a5a09a',
               'bytes': 605254808,
               'sha256': '8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48'},
 'image_vae': {'name': 'minimax_h3_image_vae_fp16.safetensors',
               'category': 'vae',
               'repo': 'Comfy-Org/MiniMax-H3-Image',
               'file': 'vae/minimax_h3_image_vae_fp16.safetensors',
               'revision': 'bacff39403ac8e4a4cb6e34d5a130455b3da3bf2',
               'bytes': 1168505312,
               'sha256': 'd80e9c2e5cfc9844869961ff5a58c9a9e52182df6bfb30b26018dd7f348721af'},
 'pi_base': {'variant': {'nvfp4': 'fl2va_int8', 'int4': 'fl2va_int8'}},
 'video_vae_decode': {'name': 'minimax_h3_video_vae_int8_convrot.safetensors',
                      'category': 'vae',
                      'repo': 'Comfy-Org/MiniMax-H3',
                      'file': 'vae/minimax_h3_video_vae_int8_convrot.safetensors',
                      'revision': '4b53a35191437de05370da548e59aeabe2a5a09a',
                      'bytes': 2811065184,
                      'sha256': '52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e'},
 'fl2va_int8': {'name': 'minimax_h3_fl2va_pruned_int8_convrot.safetensors',
                'category': 'diffusion_models',
                'repo': 'Comfy-Org/MiniMax-H3',
                'file': 'diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors',
                'revision': '4b53a35191437de05370da548e59aeabe2a5a09a',
                'bytes': 20970379616,
                'sha256': 'e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a'}}


# Explicit Sulphur policy never falls back to a lower precision base.
MODELS['sulphur']={'name':'Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors','category':'diffusion_models'}

MODELS['sam3']={'name':'sam3.1_multiplex_fp16.safetensors','category':'checkpoints','repo':'Comfy-Org/sam3.1','file':'checkpoints/sam3.1_multiplex_fp16.safetensors','revision':'7bb8374780a725b4353ed31f3a9395c9742b5621','bytes':1745546848,'sha256':'9ba99c92703c2e8b4f47de2d34a539bb8e18923049e238b780d70dbe6368eb03'}


# Pinned native Tela 0.5.25 assets. Authentication is resolved on the worker only.
def _register(key,repo,revision,path,size,digest,gated=False):
    category,name=path.split('/')
    MODELS[key]=dict(name=name,category=category,repo=repo,revision=revision,file=path,
                     bytes=size,sha256=digest,gated=gated)

_ideo=('ideogram-ai/Ideogram-4.6-dev-Comfy','d93b2476272e07ca999f8931ed950b7d8691c2ac')
_register('ideogram',*_ideo,'diffusion_models/ideogram_4.6_int8_convrot.safetensors',9588217306,
          '065b12b2ccd96cf7a79a89d8bb8bd932e7fd756b24ed249c980d1a712042d5af',True)
_register('ideogram_text',*_ideo,'text_encoders/qwen3vl_8b_int8_convrot.safetensors',9350798360,
          '8bfd0f6e12abf2d2d697ecc888e5e90b0d6741d6708f05799f53afa560452e8f',True)
_register('ideogram_vae',*_ideo,'vae/flux2-vae.safetensors',336211292,
          '868fe7b343cc8f3a19dbcfcafbc3d5f888802be3f89bd81b65b3621a066ce8f3',True)
_register('controlnet','Comfy-Org/MiniMax-H3','4b53a35191437de05370da548e59aeabe2a5a09a',
          'model_patches/minimax_h3_fun_controlnet_union_2.0_pruned_int8_convrot.safetensors',4531220608,
          '890af58bb350f0c2f6c409b1c67ea8f4196654297d037769b72de1e6f504c612')
_register('seedvr2_7b','Comfy-Org/SeedVR2','a31b4bb015e3c4c5e0f518cfbe071c808e3929ce',
          'diffusion_models/seedvr2_7b_sharp_fp16.safetensors',16480583960,
          '70823bca54b9c24eeb56e1c452697c7c2a430867e58db0e376c6e260f3a4489d')

# The default preset written on first launch names these two exact INT8 weights.
_h3=('Comfy-Org/MiniMax-H3','4b53a35191437de05370da548e59aeabe2a5a09a')
_register('starter_ref2va',*_h3,'diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors',
          20970379616,'9255f52b6677845ad238f20dfaafa94727053694127ab7f255c048f0f9365779')
_register('starter_text',*_h3,'text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors',
          27141342152,'bc2ced0fbea64757fa9acddccfc0b3f4819d1dcf1da6c124d690d368be283923')
_register('starter_pika',*_h3,'loras/pika_h3_flex_ref2va_v1_bf16.safetensors',
          1956172304,'de3745ceb7d8d5c20898dd8fa3a05f1c0b00089ccd55297b2a8bab95c766b0e0')

# Native Tela expects 3D convolution weights, including for a single still.
for precision,size,digest in (
    ('bf16',690592992,'4f57821f5837f32f7142b67d815606dbd7550f194e5c769f7d6c3f83b146a5e6'),
    ('fp16',690592672,'043e5a48e161610ef6c3ea974645220354d06fa618abca15f76d084812eb55c2'),
):
    name=f'minimax_h3_latent_upscaler_3d_conv_v1_{precision}.safetensors'
    MODELS['latent_h3_'+precision]=dict(
        name=name,category='latent_upscale_models',repo='LBH-123-AI/Minimax_h3_latent_Upscaler',
        revision='ac1ced10fad08fc720546129b2470cbc1d9979dc',bytes=size,sha256=digest,
        file='minimax_h3_latent_upscaler_3d_conv_v1/'+name,label='H3 3D Conv v1 · '+precision.upper())
# Comfy-Org mirrors the identical BF16 file under this shorter name.
MODELS['latent_h3_bf16']['aliases']=['minimax_h3_latent_upscaler_3d_v1_bf16.safetensors']
for component,category,size,digest in (
    ('upsampler','latent_upscale_models',1382224896,'f7f439ad819d257f2c1615fd7bf2b82872f15ad27d1dfc7d831c711c33660d64'),
    ('adapter','loras',2480974048,'c23399f5b9d848308f9620cbb2f62b711f797b379d649d5b00df3c4061b71f86'),
):
    MODELS['refvsr_'+component]=dict(
        name='taomate_refvsr_'+component+'.safetensors',category=category,
        repo='TaoLiveAIGC/TaoMate-RefVSR',revision='af5609462769ef88096229319e75963ed65e4c79',
        file=component+'.safetensors',bytes=size,sha256=digest,
        label='TaoMate-RefVSR · '+('LoRA' if component=='adapter' else '2K'))
MODELS['refvsr_upsampler']['requires']=['refvsr_adapter']


def latent_choices(kind):
    keys=['latent_h3_bf16','latent_h3_fp16']
    if kind in ('multi_reference','reference_video','talking_video'):
        keys.append('refvsr_upsampler')
    return [dict(id=k,label=MODELS[k]['label'],spec=MODELS[k]['name']+
                 (':x2' if k=='refvsr_upsampler' else ':denoise=0.3:x2')) for k in keys]
