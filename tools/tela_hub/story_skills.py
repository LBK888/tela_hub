"""Selectable story techniques. Rules are applied *within* the task's media contract."""
from __future__ import annotations

# id -> Traditional Chinese label, English label, planning brief
SKILLS = {
    'foley': ('動作音效','Synchronized Foley','Describe specific contact sounds and their timing relative to existing actions. No music or added speech.'),
    'ambience': ('環境音','Ambience','Build a credible ambient bed from visible surroundings and camera distance, without music or additional dialogue.'),
    'auto': ('自動選擇', 'Automatic', ''),
    'scene': ('場景與逐字對白', 'Scene and verbatim dialogue',
        'Separate immutable lines, speakers and props from gaps. Anchor foreground, working distance and background. '
        'Block 2.5–4 second beats if time permits. Cut for new information, never to repeat a line or invent an event. '
        'Keep exact language, punctuation and speaker order. Carry the action across a change of angle.'),
    'drama15': ('15 秒情緒微劇', '15s emotional micro-drama',
        'Find one concrete want and one emotional change. Enter mid-action, reveal an obstacle through a familiar detail, '
        'show a small decision and let a look or changed habit land. Preserve the ending without forcing a twist. '
        'Keep scripted lines, speakers, silences, viewpoint and ending. Trim redundant views before actions. '
        'Only for an outline explicitly open to new speech, place brief lines at motivated beats, never to fill time. '
        'For a short clip choose just one decisive gesture.'),
    'comedy18': ('18 秒因果微喜劇', '18s cause-and-effect comedy',
        'Start with a mundane goal. Allow one odd premise only. Pick one mechanism (literal misunderstanding, '
        'misplaced efficiency, delayed reveal or role reversal). Show the clue before its consequence. '
        'The protagonist follows the premise seriously. End on visible evidence and a brief reaction, no explanation.'),
    'pov20': ('20 秒近距離互動', '20s close interaction',
        'Establish who holds the camera and whom the speaker addresses. Use reachable eye-level handheld framing when allowed. '
        'Build a request, a probe and a shift of expectation through a look or nearby prop. Track the free hand and off-camera '
        'listener. Maintain a consistent speaking register, room tone and an unforced final beat.'),
    'street': ('街訪跟拍', 'Street interview',
        'Plan one navigable walking line with landmarks and depth parallax. Let a glance, an existing question or a turn '
        'motivate a change of distance. Keep the interviewer on the same side and respect the recorded cadence.'),
    'product': ('產品實證', 'Product demonstration',
        'Identify a practical need, frame the object in use, then reveal the visible result. Maintain scale, labels, '
        'material reflections, grip and surface contact. No invented claims or specifications.'),
    'reveal': ('固定鏡位揭曉', 'Locked-frame reveal',
        'Use a stable viewpoint where possible. Set up a foreground clue, let one occlusion or focus change reveal its '
        'context, then hold the consequence. Account for the path of every moving object.'),
    'match': ('首尾動作銜接', 'Match on action',
        'Compare the two states landmark by landmark. Bridge gaze, weight, joints and prop positions with a continuous '
        'physically possible path. For a loop return to the original placement and velocity without a jump cut.'),
    'performance': ('逐拍動作與重心', 'Performance and weight',
        'Read changes of stance, contacts, limb direction and weight transfers in time order. Track the selected '
        'performer through occlusion. Map the rhythm and camera path onto the intended subject without adding choreography.'),
    'contact': ('道具與手部連戲', 'Prop and hand continuity',
        'Track which hand is occupied, grip changes, the touching surfaces and the release. Maintain scale, finger '
        'occlusion, contact shadows and supporting weight. If no prop is present focus on gaze and body contact.'),
    'identity': ('身份與光影延續', 'Identity and lighting',
        'Preserve stable facial landmarks, silhouette, material, outfit and species through turns and partial occlusion. '
        'Use the correct scene light direction, moving reflections and contact shadows. Never import a sheet background.'),
    'speech': ('口白與呼吸', 'Speech and breathing',
        'Tie mouth movement to the actual speech source. Allow a small breath, blink or gaze shift at real pauses, '
        'keep the lips readable and the jaw relaxed between phrases. Listeners respond through gaze or gesture. '
        'Keep off-camera voices off camera. Do not invent words or additional speakers.'),
    'listener': ('訪談反應', 'Interview reaction',
        'Use consistent eye line, listening posture and a restrained reaction at a phrase boundary. Keep speaker '
        'identity, camera axis and recording duration. Do not insert a reverse angle unless already requested.'),
    'repair': ('局部材質還原', 'Local texture restoration',
        'Locate the exact editable area and restore material, edges, grain and light falloff inside it. Match nearby '
        'detail at the same focal depth. Preserve all pixels outside the edit and avoid temporal flicker.'),
    'moment': ('敘事瞬間', 'Decisive moment',
        'Convey intent in a single readable instant. Use gaze direction, contact and foreground evidence to imply '
        'a cause and its result together. Choose negative space deliberately and specify a single light direction.'),
    'layout': ('海報與資訊層次', 'Poster and typography',
        'Choose a focal point and readable hierarchy. Plan margins, grid, alignment, contrast and exact copy by region. '
        'Preserve spelling, units and line breaks. Do not add unrequested slogans, statistics or watermarks.'),
    'still': ('商品與材質攝影', 'Product still life',
        'Describe one finished arrangement with truthful proportions, legible labels, surface contact, soft reflections '
        'and controlled background separation. Preserve recognizable shapes and brand details.'),
}

GENERAL = ('scene','drama15','comedy18','pov20','street','product','reveal','match','contact')
ROUTES = {
    'ideogram': ('layout','still','moment'),
    'ideogram_edit': ('identity','repair','layout','still'),
    'controlnet': ('performance','contact','identity'),
    'extend': ('match','scene','contact'),
    'dub': ('foley','ambience','speech'),
    **{kind: GENERAL for kind in ('reference_video','multi_reference','native_long_video','reference_cache',
                                'refmod_render','storyboard','flow_sampler','anyflow_video')},
    'pi_video': ('match',) + GENERAL[:-2] + ('contact',),
    'keyframe_video': ('match',) + GENERAL[:-2] + ('contact',),
    'talking_video': ('speech','listener') + GENERAL,
    'lip': ('speech','listener','pov20'),
    'motion': ('performance','contact','identity'),
    'swap': ('identity','performance','contact'),
    'viggle_swap': ('identity','performance','contact'),
    'viggle_edit': ('contact','identity','performance','repair'),
    'facefix_pro': ('repair','identity','speech'),
    'facefix': ('repair','identity','speech'),
    'inpaint': ('repair','identity','contact'),
    'image': ('moment','layout','still'),
    'character_designer': ('identity','still','repair'),
    'image_edit': ('identity','repair','still'),
}


def choices(kind):
    if kind not in ROUTES:
        return []
    magic = [dict(id='magic',label='Ideogram 4.6 · Magic Prompt（Muse JSON）',label_en='Ideogram 4.6 · Magic Prompt (Muse JSON)')] if kind in ('ideogram','ideogram_edit') else []
    muse = [dict(id='muse',label='故事-分段動作（相容選項）',label_en='Motion cues (legacy alias)')] if kind=='motion' else []
    return magic + [dict(id=key, label='故事-'+SKILLS[key][0], label_en='Story · '+SKILLS[key][1])
            for key in ('auto', *ROUTES[kind])] + muse


def resolve(kind, key, prompt, seconds, locked):
    if key != 'auto':
        if key not in ROUTES[kind]:
            raise ValueError('Unsupported story route')
        return key
    if kind in ('talking_video','reference_video') and locked:
        return 'speech'
    if kind == 'image':
        if any(x in prompt.lower() for x in ('poster','chart','diagram','海報','圖表','資訊圖')):
            return 'layout'
        if any(x in prompt.lower() for x in ('product','商品','產品')):
            return 'still'
    if ROUTES[kind] == GENERAL:
        if any(x in prompt.lower() for x in ('comedy','funny','喜劇','搞笑')):
            return 'comedy18'
        if any(x in prompt.lower() for x in ('pov','selfie','自拍','獨白')):
            return 'pov20'
        if 12 <= seconds <= 16 and '<d>' not in prompt:
            return 'drama15'
    return ROUTES[kind][0]
