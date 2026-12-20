"""Hub adapter for ukr8b3g-cmyk's native MiniMax H3 Image sheet compiler."""
import json
from .character_sheet.compiler import PART_IDS
from .character_sheet.minimax_image_compiler import compile_minimax_image_state, STYLE_PROMPTS, RESOLUTION_PROFILES
from .character_sheet.state_13 import DEFAULT_STATE, REFERENCE_INPUTS, REFERENCE_ROLES
from .character_sheet.view_catalog_13 import PRESETS, VIEW_IDS, EXPRESSION_DESCRIPTIONS


def choices():
    return dict(presets=PRESETS, views=VIEW_IDS, expressions=EXPRESSION_DESCRIPTIONS,
                roles=REFERENCE_ROLES, parts=PART_IDS, styles=list(STYLE_PROMPTS),
                profiles=RESOLUTION_PROFILES,
                defaults=dict(DEFAULT_STATE, clothing_mode='garment',resolution_profile='high'))


def compile_sheet(designer, references):
    if type(references)!=int or not 0<=references<=3:
        raise ValueError('Select up to three part references')
    if not isinstance(designer,dict) or designer.keys()-{'state','style','use_layout_image'}:
        raise ValueError('Expected designer state, style and use_layout_image')
    state=designer.get('state',{})
    if not isinstance(state,dict) or not isinstance(state.get('size',{}),dict):
        raise ValueError('Expected a sheet settings object')
    saved=dict(choices()['defaults'],**state)
    saved['size']={**DEFAULT_STATE['size'],**state.get('size',{})}
    if saved['schema_version']!=3:raise ValueError('Designer requires schema_version 3')
    layout=designer.get('use_layout_image',False)
    style=designer.get('style','none')
    sheet=compile_minimax_image_state(json.dumps(saved,ensure_ascii=False),use_layout_image=layout,style=style,
        reference_presence={key:i<references for i,key in enumerate(REFERENCE_INPUTS)})
    # Tela tends to stack portraits and duplicate the back view unless the
    # standard one-row layout is made explicit in the image prompt.
    if (not saved.get('expression_sheet') and set(saved['views'])==set(PRESETS['five'])
            and not saved.get('view_prompts') and len({p['rect'][1] for p in sheet['semantic_layout']['panels']})==1):
        sheet['prompt']=sheet['prompt'].replace(
            'Arrange columns from left to right; within a stacked column, read top to bottom:',
            'Exactly FIVE separate views in ONE horizontal row of five columns. '
            'Place two large bust portraits SIDE BY SIDE on the left, then exactly three standing figures on the right. '
            'Only one back view. Leave white space above the hair and below both feet. Left to right:')
    if sheet['pixel_count']>32_000_000:
        raise ValueError('Choose a character sheet size up to 32 MP')
    return sheet


def preview(designer,references):
    result=compile_sheet(designer,references)
    return {k:result[k] for k in ('width','height','prompt','semantic_layout','default_view_prompts',
                                  'view_prompts','reference_plan','guide_enabled')}
