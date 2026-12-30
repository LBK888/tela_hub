"""Ideogram 4.6 structured caption route, using the shared Muse worker."""
import json
import re

from vlm_prompts import image_url


T2I = """Write a self-contained Ideogram 4.6 caption for one finished image. Develop the
brief with coherent lighting, layout, colors and styling. Return only JSON with this schema:
{"high_level_description":"...","compositional_deconstruction":{"background":"...",
"elements":[{"type":"obj","desc":"..."},{"type":"text","text":"...","desc":"..."}]}}
Place each distinct subject or prop in its own element. Describe its position relative
to the canvas and other elements. Only use text elements for explicitly requested visible
lettering and keep its exact spelling and language. No bbox, aspect_ratio or extra keys."""

EDIT = """Describe the requested changes to image 1 for Ideogram 4.6. Use subsequent
references in order and identify them by image number. Preserve unspecified details.
Return only JSON in this exact format:
{"instruction_caption":{"high_level_instruction":"...",
"content_change_instructions":[{"type":"obj","desc":"..."}],
"content_that_stay_the_same":[{"type":"obj","desc":"..."}],
"style_change_instructions":"...","style_that_stay_the_same":"..."}}
Keep any requested lettering verbatim. Use empty arrays or strings for unused fields."""


def caption(raw, edit):
    data = json.loads(re.sub(r'\A\x60{3}(?:json)?\s*|\s*\x60{3}\Z', '', raw.strip()))
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object')
    if edit:
        instruction = data.get('instruction_caption')
        if not isinstance(instruction, dict) or not instruction.get('high_level_instruction'):
            raise ValueError('Missing instruction_caption.high_level_instruction')
        keys = ('high_level_instruction', 'content_change_instructions', 'content_that_stay_the_same',
                'style_change_instructions', 'style_that_stay_the_same')
        return dict(instruction_caption={k:instruction[k] for k in keys if k in instruction})
    comp = data.get('compositional_deconstruction')
    if not data.get('high_level_description') or not isinstance(comp, dict) or not isinstance(comp.get('elements'), list):
        raise ValueError('Missing high_level_description or compositional_deconstruction.elements')
    elements = []
    for element in comp['elements']:
        if not isinstance(element, dict) or not element.get('desc') or element.get('type') not in ('obj','text'):
            raise ValueError('Expected obj or text elements with descriptions')
        elements.append({k:element[k] for k in ('type','text','desc','color_palette') if k in element})
    return dict(high_level_description=data['high_level_description'],
                compositional_deconstruction=dict(background=comp.get('background',''), elements=elements))


def expand(engine, item, config, root, progress):
    ids = item['shared']
    edit = item['kind'] == 'ideogram_edit'
    if item['kind'] not in ('ideogram', 'ideogram_edit') or edit != bool(ids):
        raise ValueError('Magic Prompt needs ordered image references for Ideogram Edit only')
    prompt = '\n'.join(s.strip() for s in (item['prompt'], config['brief']) if s.strip())
    if not prompt:
        raise ValueError('Enter a prompt or brief for Magic Prompt')
    progress('magic_prompt')
    parts = [dict(type='text', text=f"Canvas {item['size']}\n{prompt}")]
    for i, key in enumerate(ids, 1):
        url = image_url(root / config['asset_map'][key]['blob'])
        parts.extend([dict(type='text', text=f'Image {i}'), dict(type='image_url', image_url=dict(url=url))])
    for attempt in range(2):
        raw = engine.ask(EDIT if edit else T2I, parts)
        try:
            text = json.dumps(caption(raw, edit), ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            break
        except ValueError as exc:
            if attempt:
                raise
            parts.append(dict(type='text', text=f'Correct this error and return complete JSON only. {exc}'))
    return dict(id=item['id'], route='magic', modes=[item['kind']], observations=[], story=prompt, prompts=[text])
