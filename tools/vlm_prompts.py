"""Write image-specific H3 prompts using the installed local Qwen3.8 VLM."""
from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack, contextmanager
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from batch_render import files, IMAGES, lease, SECTIONS, template_prompt

MODEL_NAME = 'Qwen3.8-27B-Ultra-Uncensored-Heretic-Native-MTP-Preserved-Q6_K.gguf'
MMPROJ_NAME = 'Qwen3.8-27B-Ultra-Uncensored-Heretic-Native-MTP-Preserved-mmproj-BF16.gguf'
SYSTEM = (
    'Document only the visible facts in the supplied reference image, neutrally and precisely. '
    'Do not invent biography, nationality, exact age, measurements, hidden clothing or body parts. '
    'Do not sexualize the description or detail intimate anatomy. Preserve species and rendering '
    'style: do not turn an anthropomorphic animal into a human or anime into live action. '
    'Multiple character-sheet views depict the same character, not multiple actors. '
    'Do not guess left/right, exact materials or garment lengths when ambiguous. '
    'Separate character appearance from the environment. Do not invent motion, dialogue, '
    'sound, future events, camera moves or a new story. Output one JSON object only.'
)
TASK = (
    'Return exactly five keys: subject, scene, subject_invariants, scene_invariants, uncertain_details. '
    'subject: one concrete English paragraph about the main visible subject: species, rendering '
    'style, face, hair/fur color and hairstyle, bangs/updo/braids if visible, accessories, broad '
    'build, actual visible clothing, patterns/colors, closures and footwear. Include no background. '
    'Do not infer hidden feet or clothing. If multiple views show one character, say so. '
    'subject_invariants: 5-9 visible appearance features to preserve during movement, not the '
    'snapshot pose, gaze or expression. uncertain_details: a list of ambiguous details, without guesses. '
)
MOTION_TASK = TASK + (
    'scene: an English paragraph describing the actual visible environment, background objects '
    'and their spatial relationships, surfaces, colors, lighting and visual style. Preserve the '
    'picture location without copying its exact pose or freezing the guide camera movement. '
    'Describe only visible parts of the environment; do not invent what is behind the camera. '
    'scene_invariants: 3-7 visible environmental features. Keep the entire JSON under 550 English words.'
)
SWAP_TASK = TASK + (
    'This is character replacement: omit the reference image background entirely. '
    'Set scene to an empty string and scene_invariants to an empty list. '
    'Keep the entire JSON under 350 English words.'
)
PRESERVE = (' The reference hairstyle, hair or fur color, accessories and complete visible outfit '
            'remain consistent throughout head turns and body gestures.')
SAMPLING = {'temperature': 0.3, 'top_k': 20, 'top_p': 0.8, 'min_p': 0.0, 'repeat_penalty': 1.0}
SNAPSHOT = re.compile(
    r'\b(?:standing|sitting|seated|leaning|kneeling|crouching|posture|smile|smiling)\b|'
    r'\b(?:looking|gazing)\s+(?:at|toward|away|up|down|to)\b|'
    r'\b(?:neutral|happy|sad|serious)\s+(?:facial\s+)?expression\b|'
    r'\b(?:open|closed)\s+mouth\b|\bmouth\b.{0,35}\b(?:open|closed|tongue)\b|'
    r'\b(?:arms?|hands?|paws?)\b.{0,32}\b(?:raised|extended|holding|holds|resting|positioned|clasped)\b|'
    r'\b(?:hands?|paws?)\s+(?:are\s+)?on\b', re.I)
UNCERTAIN = re.compile(r'\b(?:likely|possibly|perhaps|resembles?|suggests?|suggesting|might|may|appears?)\b', re.I)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_hash(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.vlm-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def atomic_text(path: Path, text: str) -> None:
    atomic_bytes(path, text.encode('utf-8'))


def save(path: Path, data: dict) -> None:
    atomic_text(path, json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def output_paths(root: Path, mode: str, image: Path) -> dict[str, Path]:
    paths = {'description': image.with_name(image.name + '.description.txt'),
             'prompt': root / 'prompts' / mode / (image.name + '.txt'),
             'silent': root / 'prompts' / mode / (image.name + '.silent.txt')}
    if mode == 'motion':
        paths['scene'] = image.with_name(image.name + '.scene.txt')
    return paths


def clean_fact(value, name, minimum=1):
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= 6000:
        raise ValueError('Missing or invalid ' + name)
    value = ' '.join(value.split())
    if any(section + ':' in value for section in SECTIONS) or re.search(r'<(?:Video|Audio)\s+\d+>', value):
        raise ValueError('VLM returned prompt instructions instead of visible facts: ' + name)
    return value


def parse_analysis(raw: str, mode: str) -> dict:
    text = re.sub(r'<think>.*?</think>', '', raw, flags=re.S).strip()
    if text.startswith('```'):
        match = re.fullmatch(r'```(?:json)?\s*(.*?)\s*```', text, re.S)
        if not match:
            raise ValueError('Incomplete fenced JSON')
        text = match[1]
    data = json.loads(text)
    fields = {'subject', 'scene', 'subject_invariants', 'scene_invariants', 'uncertain_details'}
    if not isinstance(data, dict) or not fields <= data.keys():
        missing = sorted(fields - data.keys()) if isinstance(data, dict) else sorted(fields)
        raise ValueError('Missing VLM JSON fields: ' + ', '.join(missing))
    # Some otherwise valid answers append a note. Only publish validated facts.
    data = {key: data[key] for key in fields}
    data['subject'] = clean_fact(data['subject'], 'subject', 60)
    data['scene'] = clean_fact(data['scene'], 'scene', 40) if mode == 'motion' else ''
    for key in ['subject_invariants', 'scene_invariants', 'uncertain_details']:
        if not isinstance(data[key], list) or len(data[key]) > 16:
            raise ValueError('Invalid ' + key)
        data[key] = [clean_fact(item, key) for item in data[key]]
    if len(data['subject_invariants']) < 3 or (mode == 'motion' and len(data['scene_invariants']) < 2):
        raise ValueError('Missing visible invariants')
    if mode == 'swap':
        data['scene_invariants'] = []
    # Snapshot pose and expression must not compete with the guide performance.
    sentences = re.split(r'(?<=[.!?])\s+', data['subject'])
    omitted = [s for s in sentences if SNAPSHOT.search(s)]
    data['subject'] = ' '.join(s for s in sentences if not SNAPSHOT.search(s))
    omitted += [s for s in data['subject_invariants'] if SNAPSHOT.search(s)]
    data['subject_invariants'] = [s for s in data['subject_invariants'] if not SNAPSHOT.search(s)]
    if len(data['subject_invariants']) < 3:
        raise ValueError('Too few stable appearance features after excluding snapshot poses')
    if len(data['subject']) < 60:
        data['subject'] = 'The reference character has these visible appearance features: ' + '; '.join(data['subject_invariants']) + '.'
    if mode == 'motion':
        sentences = re.split(r'(?<=[.!?])\s+', data['scene'])
        rejected = lambda s: UNCERTAIN.search(s) or (re.search(r'\bsubject\b', s, re.I) and SNAPSHOT.search(s))
        omitted += [s for s in sentences if rejected(s)]
        data['scene'] = ' '.join(s for s in sentences if not rejected(s))
        data['scene_invariants'] = [s for s in data['scene_invariants'] if not rejected(s)]
        if len(data['scene_invariants']) < 2:
            raise ValueError('Too few certain scene features')
        if len(data['scene']) < 40:
            data['scene'] = 'Visible environment features: ' + '; '.join(data['scene_invariants']) + '.'
    data['uncertain_details'] += [('Not retained as a fixed appearance constraint: ' + s)
                                  for s in omitted[:max(0, 16 - len(data['uncertain_details']))]]
    return data


def settings(comfy: Path, mode: str, cpu: bool, cache_root: Path | None = None) -> dict:
    model_dir = comfy / 'models/LLM/Qwen3.8'
    hash_cache = {}
    cache_file = cache_root / '.vlm-prompts/model_hashes.json' if cache_root else None
    if cache_file and cache_file.is_file():
        try:
            hash_cache = json.loads(cache_file.read_text(encoding='utf-8'))
            if not isinstance(hash_cache, dict):
                hash_cache = {}
        except (ValueError, UnicodeError):
            hash_cache = {}
    stamps = {}
    for name in [MODEL_NAME, MMPROJ_NAME]:
        path = model_dir / name
        stat = path.stat() if path.is_file() else None
        if stat:
            stamp = {'path': str(path), 'bytes': stat.st_size, 'mtime_ns': stat.st_mtime_ns, 'ctime_ns': stat.st_ctime_ns}
            previous = hash_cache.get(name, {})
            valid = isinstance(previous, dict) and all(previous.get(k) == v for k, v in stamp.items())
            checksum = previous.get('sha256', '') if valid else ''
            stamp['sha256'] = checksum if isinstance(checksum, str) and re.fullmatch('[0-9a-f]{64}', checksum) else file_hash(path)
            stamps[name] = stamp
        else:
            stamps[name] = {'missing': str(path)}
    try:
        version = importlib.metadata.version('llama-cpp-python')
    except importlib.metadata.PackageNotFoundError:
        version = 'not-installed'
    return {'schema': 1, 'mode': mode, 'system': SYSTEM, 'task': MOTION_TASK if mode == 'motion' else SWAP_TASK,
            'models': stamps, 'llama_cpp': version, 'seed': 42, 'max_edge': 1536,
            'image_min_tokens': 1024, 'image_max_tokens': 2048, 'n_ctx': 65536, 'reasoning_budget': 1536,
            'max_tokens': 8192, 'sampling': SAMPLING.copy(),
            'handler': 'Qwen35ChatHandler(enable_thinking=True)', 'device': 'cpu' if cpu else 'cuda'}


def plan_image(root: Path, mode: str, image: Path, config: dict, refresh: bool) -> dict:
    key = digest(image.name.encode())[:12]
    cache = root / '.vlm-prompts' / mode / key
    state_path = cache / 'state.json'
    try:
        state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.is_file() else {}
        if not isinstance(state, dict):
            raise ValueError('Cache state is not an object')
    except (ValueError, UnicodeError):
        if not refresh:
            raise ValueError(f'Corrupt cache: {state_path}. Use --refresh; output files are preserved.')
        state = {}
    image_hash = file_hash(image)
    analysis_config = {k: v for k, v in config.items() if k != 'device'}
    analysis_key = digest(json.dumps({'image_sha256': image_hash, 'config': analysis_config}, sort_keys=True).encode())
    paths = output_paths(root, mode, image)
    contents = {key: path.read_text(encoding='utf-8-sig') if path.is_file() else None for key, path in paths.items()}
    before = {key: file_hash(path) for key, path in paths.items()}
    composition_key = digest(json.dumps({'subject': contents['description'], 'scene': contents.get('scene'),
                                       'template': file_hash(Path(__file__).with_name('batch_render.py')),
                                       'composer': file_hash(Path(__file__))}, sort_keys=True).encode())
    if not refresh and state.get('status') in ['publishing', 'analyzed'] and state.get('analysis_key') == analysis_key:
        action = 'recover'
    elif state.get('analysis_key') and state['analysis_key'] != analysis_key and not refresh:
        action = 'stale'
    elif refresh or not contents['description'] or (mode == 'motion' and not contents.get('scene')):
        action = 'analyze'
    elif any(value is None for value in contents.values()):
        action = 'compose'
    elif state.get('composition_key') and state['composition_key'] != composition_key:
        action = 'compose'
    else:
        action = 'skip'
    if action == 'recover' and state['status'] == 'analyzed':
        contents, before, refresh = state['source_contents'], state['source_before'], state['refresh']
    return {'image': image, 'image_sha256': image_hash, 'mode': mode, 'root': root, 'cache': cache,
            'state': state, 'analysis_key': analysis_key, 'paths': paths, 'contents': contents,
            'before': before, 'composition_key': composition_key, 'action': action, 'refresh': refresh}


def image_url(path: Path, expected_hash: str | None = None) -> str:
    from PIL import Image, ImageOps
    data = path.read_bytes()
    if expected_hash is not None and digest(data) != expected_hash:
        raise RuntimeError('Image changed before analysis; retry: ' + str(path))
    with Image.open(io.BytesIO(data)) as image:
        image = ImageOps.exif_transpose(image).convert('RGB')
        image.thumbnail((1536, 1536), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, format='JPEG', quality=95)
    return 'data:image/jpeg;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')


def check_memory(cpu: bool) -> None:
    if cpu:
        import psutil
        if psutil.virtual_memory().available < 28 * 1024**3:
            raise RuntimeError('CPU mode needs about 28 GiB of available RAM. Free memory and retry.')
    else:
        result = subprocess.run(['nvidia-smi', '--id=0', '--query-gpu=name,memory.free,utilization.gpu',
                                 '--format=csv,noheader,nounits'], capture_output=True, text=True, check=True)
        fields = [value.strip() for value in result.stdout.strip().split(',')]
        if len(fields) != 3:
            raise RuntimeError('Could not parse GPU memory status; refusing to load the VLM.')
        name, free, utilization = fields
        if free.strip('[]').upper() == 'N/A':
            if not re.fullmatch(r'(?:NVIDIA\s+)?GB10', name, flags=re.I):
                raise RuntimeError('GPU memory is unavailable on an unrecognized device: ' + name)
            if not utilization.isdigit() or not 0 <= int(utilization) <= 20:
                raise RuntimeError('GB10 GPU is busy or utilization is unavailable. Wait and retry.')
            import psutil
            available = psutil.virtual_memory().available
            if available < 28 * 1024**3:
                raise RuntimeError('GB10 needs about 28 GiB of available shared RAM. Free memory and retry.')
            print(f'GB10 shared memory: {available / 1024**3:.1f} GiB available; GPU utilization {utilization}%.', flush=True)
        elif not free.isdigit():
            raise RuntimeError('GPU memory is not a valid number; refusing to load the VLM.')
        elif int(free) < 26624:
            raise RuntimeError('GPU 0 is busy or has less than 26 GiB free. Wait for rendering to finish, or use --cpu.')


def bounded_tokens(model, tokens, budget):
    """Guard Qwen's pre-opened reasoning block even on wheels ignoring the native cap.

    At most one sample is overridden on this model's private sampling context.
    Returning the delimiter at sampling time makes llama.cpp accept and evaluate
    it normally. Replacing an already yielded token would desynchronize the KV.
    """
    end = model.tokenize(b'</think>', add_bos=False, special=True)
    if len(end) != 1:
        raise ValueError('Qwen reasoning delimiter must be a single token')
    model.answer_tokens = None
    for index, token in enumerate(tokens, 1):
        yield token
        if token == end[0]:
            break
        if index >= budget:
            ctx = model._sampling_ctx
            original = ctx.sample
            try:
                ctx.sample = lambda *args, **kwargs: end[0]
                delimiter = next(tokens, None)
            finally:
                ctx.sample = original
            if delimiter != end[0]:
                raise ValueError('VLM sampler failed to close reasoning block')
            print('VLM reasoning cap enforced by worker', flush=True)
            yield delimiter
            break
    else:
        return
    # Some bindings omit special tokens when converting the reply to text.
    # Keep the fallback in sync with the last boundary even if detokenize
    # hides all special tokens.
    model.answer_tokens = []
    for token in tokens:
        if token == end[0]:
            model.answer_tokens.clear()
        else:
            model.answer_tokens.append(token)
        yield token


class VLMResponseError(ValueError):
    """A malformed completion may be retried without reloading the model."""


THINK_END = re.compile(r'</think\s*>', re.I)
THINK_START = re.compile(r'<think\s*>', re.I)


class VLMTruncated(VLMResponseError):
    """The backend exhausted its output allowance."""


def visible_answer(model, message, reason):
    """Read only the final answer, including after a forced and a natural close."""
    if reason == 'length':
        raise VLMTruncated('VLM stopped before completing the answer (finish=length)')
    if reason != 'stop':
        raise VLMResponseError(f'VLM stopped before completing the answer (finish={reason})')
    raw = message.get('content') or ''
    ends = list(THINK_END.finditer(raw))
    if not ends and not message.get('reasoning_content'):
        # Some wheels hide the special delimiter from the chat message.
        tokens = getattr(model, 'answer_tokens', None)
        if not isinstance(tokens, list) or not tokens:
            raise VLMResponseError('No verified end of VLM thinking')
        raw = model.detokenize(tokens).decode('utf-8')
        ends = list(THINK_END.finditer(raw))
    if ends:
        # Qwen can continue a thought after the worker-injected delimiter.
        # Discard everything through the last closing tag, not just the first.
        used = model.tokenize(raw[:ends[0].start()].encode(), add_bos=False)
        raw = raw[ends[-1].end():]
        if isinstance(used, list):
            print(f'VLM thinking={len(used)} tokens; closing_tags={len(ends)}; answer={len(raw)} chars', flush=True)
    if THINK_START.search(raw):
        raise VLMResponseError('VLM reopened thinking without closing it')
    if not raw.strip():
        raise VLMResponseError('VLM returned no answer after thinking')
    return raw.strip()


class LocalVLM:
    def __init__(self, config: dict):
        from llama_cpp import Llama
        from llama_cpp.llama_chat_format import Qwen35ChatHandler

        class BudgetedQwen(Llama):
            def generate(self, *args, **kwargs):
                budget = kwargs.get('reasoning_budget', -1)
                if budget > 0 and kwargs.get('reasoning_start_in_prompt'):
                    # Do not run two independent forcing samplers. Some builds
                    # emit an invalid token when native logits are forced to inf.
                    kwargs['reasoning_budget'] = -1
                    return bounded_tokens(self, super().generate(*args, **kwargs), budget)
                return super().generate(*args, **kwargs)
        self.config, self.model, self.handler = config, None, None
        cpu = config['device'] == 'cpu'
        try:
            self.handler = Qwen35ChatHandler(mmproj_path=config['models'][MMPROJ_NAME]['path'],
                enable_thinking=True, use_gpu=not cpu, image_min_tokens=config['image_min_tokens'], image_max_tokens=config['image_max_tokens'], verbose=False)
            self.model = BudgetedQwen(model_path=config['models'][MODEL_NAME]['path'], chat_handler=self.handler,
                n_gpu_layers=0 if cpu else -1, n_ctx=config['n_ctx'], load_mtp=False, use_mmap=True,
                offload_kqv=not cpu, op_offload=not cpu, n_threads=4 if cpu else None,
                n_threads_batch=4 if cpu else None, verbose=False)
        except BaseException:
            self.close()
            raise

    def analyze(self, url: str, correction: str = ''):
        return self.complete(SYSTEM, [{'type': 'text', 'text': self.config['task'] + correction},
            {'type': 'image_url', 'image_url': {'url': url}}], self.config['reasoning_budget'])

    def complete(self, system, content, budget):
        compact = False
        for attempt in range(2):
            try:
                return self._complete_once(system, content, budget, seed=self.config['seed'] + attempt, compact=compact)
            except VLMResponseError as exc:
                if attempt:
                    raise VLMResponseError(f'{exc} after one retry; no changes saved') from exc
                compact = isinstance(exc, VLMTruncated)
                if compact:
                    content = [*content, {'type':'text','text':(
                        'Length limit reached. Start fresh. Output only the requested result once. '
                        'Use at most 500 words of prose, one concise paragraph per required section. '
                        'Keep required lines and tags, omit commentary. Stop at the last field.')}]
                    budget = min(budget, 1024)
                print(f'{exc}; retrying this stage once with a different seed, compact={compact}', flush=True)

    def _complete_once(self, system, content, budget, seed, compact=False):
        model = self.model
        # The installed Qwen hybrid backend needs both token and recurrent-state
        # clearing; Llama.reset() alone only changes n_tokens in this version.
        model.reset()
        model.answer_tokens = None
        model._ctx.memory_clear(True)
        if model.is_hybrid and model._hybrid_cache_mgr is not None:
            model._hybrid_cache_mgr.clear()
        # Qwen35 puts the opening reasoning tag in the template. Count immediately.
        started = time.monotonic()
        sampling = dict(self.config['sampling'])
        if compact:
            sampling.update(repeat_penalty=1.08, temperature=0.45)
        result = model.create_chat_completion(messages=[{'role': 'system', 'content': system},
            {'role': 'user', 'content': content}], seed=seed, reasoning_budget=budget,
            reasoning_start_in_prompt=True, max_tokens=self.config['max_tokens'], **sampling)
        choice = result['choices'][0]
        reason = choice.get('finish_reason')
        print(f"VLM {time.monotonic()-started:.1f}s budget={budget} finish={reason} usage={result.get('usage')}", flush=True)
        if reason not in ('stop', 'length'):
            raise ValueError(f'VLM request interrupted (finish={reason}); no changes saved')
        return visible_answer(model, choice['message'], reason), reason

    def close(self):
        try:
            if self.model is not None:
                self.model.close()
                self.model = None
        finally:
            if self.handler is not None:
                self.handler.close()
                self.handler = None


def prepare_publication(plan: dict, analysis: dict | None, config: dict) -> dict:
    contents, state = plan['contents'].copy(), plan['state']
    changed = set()
    def owned(key):
        relative = str(plan['paths'][key].relative_to(plan['root']))
        return relative in state.get('managed', []) and state.get('published', {}).get(relative) == plan['before'][key]
    if analysis:
        if plan['refresh'] or not contents['description'] or owned('description'):
            invariants = '; '.join(analysis['subject_invariants'])
            contents['description'] = analysis['subject'] + ' Reference appearance invariants: ' + invariants + '.' + PRESERVE + '\n'
            changed.add('description')
        if plan['mode'] == 'motion' and (plan['refresh'] or not contents.get('scene') or owned('scene')):
            contents['scene'] = analysis['scene'] + ' Scene features to retain: ' + '; '.join(analysis['scene_invariants']) + '.\n'
            changed.add('scene')
    subject = contents['description'].strip()
    clean_fact(subject, 'description')
    scene = contents['scene'].strip() if plan['mode'] == 'motion' else None
    if scene:
        clean_fact(scene, 'scene')
    for key, audio in [('prompt', True), ('silent', False)]:
        path = plan['paths'][key]
        relative = str(path.relative_to(plan['root']))
        if plan['refresh'] or contents[key] is None or owned(key):
            text = template_prompt(plan['mode'], subject, 'the main performer in <Video 1>', audio, scene)
            assert tuple(re.findall(r'(?m)^([a-z_]+):\s*$', text)) == SECTIONS
            contents[key] = text
            changed.add(key)
    writes = []
    before_by_path = {str(path.relative_to(plan['root'])): plan['before'][key] for key, path in plan['paths'].items()}
    for key, path in plan['paths'].items():
        text = contents[key]
        after = digest(text.encode())
        if key in changed and after != plan['before'][key]:
            writes.append({'path': str(path.relative_to(plan['root'])), 'before': plan['before'][key],
                           'after': after, 'text': text})
    composition_key = digest(json.dumps({'subject': contents['description'], 'scene': contents.get('scene'),
        'template': file_hash(Path(__file__).with_name('batch_render.py')),
        'composer': file_hash(Path(__file__))}, sort_keys=True).encode())
    return {**state, 'schema': 1, 'status': 'publishing', 'image': str(plan['image']),
            'image_sha256': plan['image_sha256'], 'analysis_key': plan['analysis_key'], 'config': config,
            'attempt': str(time.time_ns()), 'writes': writes, 'composition_key': composition_key, 'facts_format': 2,
            'managed': sorted({relative for relative in state.get('managed', [])
                               if relative in before_by_path and state.get('published', {}).get(relative) == before_by_path[relative]} |
                              {item['path'] for item in writes}),
            'guards': {str(path.relative_to(plan['root'])): plan['before'][key] for key, path in plan['paths'].items()}}


def publish(root: Path, cache: Path, state: dict) -> None:
    if file_hash(Path(state['image'])) != state['image_sha256']:
        raise RuntimeError('Image changed before publication; no old-image facts will be published. Use --refresh.')
    writes = {item['path']: item for item in state['writes']}
    expected = {str(path.relative_to(root)) for path in output_paths(root, state['config']['mode'], Path(state['image'])).values()}
    if set(state['guards']) != expected or not set(writes).issubset(expected) or len(writes) != len(state['writes']):
        raise ValueError('Corrupt publication paths')
    if any(not isinstance(item['text'], str) or digest(item['text'].encode()) != item['after'] or
           item['before'] != state['guards'][item['path']] for item in state['writes']):
        raise ValueError('Corrupt publication payload checksum')
    for relative, before in state['guards'].items():
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            raise ValueError('Invalid publication path')
        accepted = {before, writes[relative]['after']} if relative in writes else {before}
        if file_hash(path) not in accepted:
            raise RuntimeError('File changed during VLM work; preserved your edit: ' + str(path))
    for item in state['writes']:
        path = root / item['path']
        if file_hash(path) == item['after']:
            continue
        if file_hash(path) != item['before']:
            raise RuntimeError('File changed before publication: ' + str(path))
        if item['before'] is not None:
            backup = cache / 'backups' / state['attempt'] / item['path']
            if backup.exists() and file_hash(backup) != item['before']:
                raise RuntimeError('Backup conflict; existing backup was preserved')
            if not backup.exists():
                atomic_bytes(backup, path.read_bytes())
        atomic_text(path, item['text'])
    if any(file_hash(root / item['path']) != item['after'] for item in state['writes']):
        raise RuntimeError('Published content checksum mismatch')
    state['published'] = {relative: file_hash(root / relative) for relative in state['guards']}
    state['status'] = 'complete'
    save(cache / 'state.json', state)


@contextmanager
def native_log(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('ab') as log:
        previous = os.dup(2)
        try:
            os.dup2(log.fileno(), 2)
            yield
        finally:
            os.dup2(previous, 2)
            os.close(previous)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['swap', 'motion'])
    default_root = Path(__file__).resolve().parents[1] / 'tela-windows-works' if os.name == 'nt' else Path.home() / 'tela-gb10-works'
    default_comfy = Path('G:/ComfyUI_windows_portable/ComfyUI') if os.name == 'nt' else Path.home() / 'ComfyUI'
    parser.add_argument('--root', type=Path, default=default_root)
    parser.add_argument('--image', default='all', help='Exact image filename, or all.')
    parser.add_argument('--refresh', action='store_true', help='Reanalyze and replace outputs after backing them up.')
    parser.add_argument('--limit', type=int, help='Maximum pending images to process.')
    parser.add_argument('--dry-run', action='store_true', help='List work without loading models or changing files.')
    parser.add_argument('--cpu', action='store_true', help='Use four CPU threads and no GPU; slower, requires 28 GiB free RAM.')
    parser.add_argument('--comfy-root', type=Path, default=default_comfy)
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error('--limit must be at least 1')
    root, comfy = args.root.resolve(strict=True), args.comfy_root.resolve(strict=True)
    config = settings(comfy, args.mode, args.cpu, root)
    images = files(root / ('ref_char' if args.mode == 'swap' else 'ref_pics'), IMAGES, args.image)
    plans = [plan_image(root, args.mode, image, config, args.refresh) for image in images]
    stale = [p for p in plans if p['action'] == 'stale']
    pending = [p for p in plans if p['action'] not in ['stale', 'skip']]
    pending = pending[:args.limit] if args.limit is not None else pending
    for plan in plans:
        print(f"{plan['action'].upper()}: {plan['image'].name}", flush=True)
    print(f"Selected {len(pending)} pending image(s); {len(stale)} stale. {'Dry run.' if args.dry_run else ''}", flush=True)
    if stale:
        print('Changed image/model settings detected. Use --refresh to reanalyze; existing files were preserved.', flush=True)
    if args.dry_run:
        return 2 if stale else 0
    if not pending:
        with lease(root / '.vlm-prompts/writer.lock'):
            save(root / '.vlm-prompts/completed.json',
                 {'images': [p['image'].name for p in plans if p['action'] == 'skip']})
        return 2 if stale else 0
    need_model = any(p['action'] == 'analyze' for p in pending)
    if need_model:
        for model in config['models'].values():
            if 'missing' in model:
                raise FileNotFoundError(model['missing'])
    log_path = root / '.vlm-prompts' / ('run-' + str(time.time_ns()) + '.log')
    failed = []
    with ExitStack() as stack:
        stack.enter_context(lease(root / '.vlm-prompts/writer.lock'))
        completed = [p['image'].name for p in plans if p['action'] == 'skip']
        save(root / '.vlm-prompts/completed.json', {'images': completed})
        save(root / '.vlm-prompts/model_hashes.json', config['models'])
        if need_model:
            if not args.cpu:
                stack.enter_context(lease(Path.home() / '.cache/tela/batch-gpu0.lock'))
            check_memory(args.cpu)
            # Validate/resize every pending input before loading the 27B model.
            urls = {str(p['image']): image_url(p['image'], p['image_sha256']) for p in pending if p['action'] == 'analyze'}
            stack.enter_context(native_log(log_path))
            engine = LocalVLM(config)
            stack.callback(engine.close)
            print('Local Qwen3.8 loaded. Processing images independently.', flush=True)
        for index, plan in enumerate(pending, 1):
            cache, state = plan['cache'], plan['state']
            cache.mkdir(parents=True, exist_ok=True)
            try:
                if plan['action'] == 'recover' and state['status'] == 'publishing':
                    publish(root, cache, state)
                else:
                    analysis = None
                    if plan['action'] == 'analyze':
                        correction = ''
                        for retry in range(2):
                            raw, reason = engine.analyze(urls[str(plan['image'])], correction)
                            attempt = str(time.time_ns())
                            atomic_text(cache / ('raw-' + attempt + '.txt'), raw)
                            try:
                                if reason != 'stop':
                                    raise ValueError('VLM output was incomplete (finish=' + str(reason) + ')')
                                analysis = parse_analysis(raw, args.mode)
                                break
                            except ValueError as error:
                                if retry:
                                    raise
                                print(f"Retrying {plan['image'].name}: {error}", flush=True)
                                correction = ('\nWrite a fresh complete JSON object for this same image. '
                                              'Fix this validation error: ' + str(error) +
                                              '. Use exactly the five requested keys and their required types. No notes outside those keys.')
                        analysis_file = 'analysis-' + attempt + '.json'
                        save(cache / analysis_file, analysis)
                        plan['state'] = {**state, 'status': 'analyzed', 'analysis_key': plan['analysis_key'],
                                         'image_sha256': plan['image_sha256'], 'analysis_file': analysis_file,
                                         'analysis_sha256': file_hash(cache / analysis_file)}
                        plan['state'].update(source_contents=plan['contents'], source_before=plan['before'], refresh=plan['refresh'])
                        save(cache / 'state.json', plan['state'])
                    elif plan['action'] == 'recover' or (plan['action'] == 'compose' and state.get('analysis_file')):
                        analysis_path = (cache / state['analysis_file']).resolve()
                        if not analysis_path.is_relative_to(cache.resolve()) or file_hash(analysis_path) != state['analysis_sha256']:
                            raise ValueError('Corrupt analysis cache; use --refresh')
                        analysis = parse_analysis(analysis_path.read_text(encoding='utf-8'), args.mode)
                    state = prepare_publication(plan, analysis, config)
                    save(cache / 'state.json', state)
                    publish(root, cache, state)
                completed.append(plan['image'].name)
                save(root / '.vlm-prompts/completed.json', {'images': completed})
                (cache / 'last_error.json').unlink(missing_ok=True)
                print(f"[{index}/{len(pending)}] READY: {plan['image'].name}", flush=True)
            except Exception as error:
                save(cache / 'last_error.json', {'image': str(plan['image']), 'error': str(error), 'log': str(log_path)})
                failed.append({'image': plan['image'].name, 'error': str(error)})
                print(f"[{index}/{len(pending)}] FAILED: {plan['image'].name}: {error}", flush=True)
            save(root / '.vlm-prompts/progress.json', dict(done=index, total=len(pending), errors=failed))
    if failed:
        print(f'{len(failed)}/{len(pending)} images failed; {len(completed)} ready. See per-image last_error.json.', flush=True)
        return 1
    print('Done. Prompt files are ready for the rendering BAT.', flush=True)
    return 2 if stale else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (Exception, KeyboardInterrupt) as error:
        print('VLM prompt writer stopped: ' + str(error), file=sys.stderr)
        raise SystemExit(1)
