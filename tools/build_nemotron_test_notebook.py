"""Create a notebook without executing GPU inference."""
import json
from pathlib import Path

cells=[]
def md(s):cells.append({'cell_type':'markdown','metadata':{},'source':s.splitlines(True)})
def code(s):cells.append({'cell_type':'code','metadata':{},'execution_count':None,'outputs':[],'source':s.splitlines(True)})
md('''# Kiểm JSON Qwen sau mỗi lần distill
Mặc định nạp Nemotron-Mini-4B-Instruct với adapter sau distill `v6-nemotron4b-qlora-002`. Mặc định kiểm trên tập dev V6 bằng snapshot đã có đầy đủ tool public; root Nemotron trực tiếp chọn decision, executor chỉ nạp khi Harness dispatch call. Đây là kiểm offline trên snapshot, không phải chạy task end-to-end. Không train, không gọi tool/OS/network.
''')
code('''from pathlib import Path
import sys, json, random, time, hashlib
ROOT = Path.cwd()
if not (ROOT / 'contracts').exists():
    ROOT = ROOT.parent
assert (ROOT / 'contracts').exists(), 'Mở notebook tại project hoặc notebooks/'
sys.path.insert(0, str(ROOT))
DATA_SPLIT = 'dev'  # Đổi thành 'train' để kiểm trên dữ liệu đã học
DATA_PATH = ROOT / f'data/datasets/decision_v6_nemotron_fit/{DATA_SPLIT}.jsonl'
MANIFEST_PATH = DATA_PATH.with_suffix('.manifest.json')
CONFIG_PATH = ROOT / 'configs/root-nemotron-mini-4b.json'
POLICY_PATH = ROOT / 'configs/root-system-policy.txt'
ADAPTER_PATH = ROOT / 'model/checkpoints/v6-nemotron4b-qlora-002/adapter'
# Đặt None để so sánh với base; đổi đường dẫn khi có checkpoint mới.
CONTEXT_LIMIT = 2048
MAX_NEW_TOKENS = 384  # Mỗi mẫu được giới hạn theo phần context còn lại
SAMPLE_SIZE = 20
SEED = 42  # Đổi seed để lấy mẫu khác; None để lấy mẫu mới mỗi lần
RUN_INFERENCE = True  # Run All chạy inference trên CUDA; False để chỉ đọc dữ liệu
REPORT_DIR = ROOT / 'data/datasets/nemotron-json-eval'
''')
code('''from contracts.serialize import serialize_prompt
from contracts.schema import validate_schema
from runtime.validate import validate_input, validate_output
from model.root.config import ModelConfig
from model.root.model import LocalPredictor
from model.root.train import load_training_artifact
rows, manifest = load_training_artifact(DATA_PATH, MANIFEST_PATH, required_split=DATA_SPLIT)
assert manifest['system_policy_sha256'] == hashlib.sha256(POLICY_PATH.read_text(encoding='utf-8').encode()).hexdigest(), 'Policy khác bản train'
assert rows and SAMPLE_SIZE > 0
selected = random.Random(SEED).sample(rows, min(SAMPLE_SIZE, len(rows)))
for row in selected:
    validate_input(row['input'])
print('Rows:', len(rows), 'Selected:', len(selected))
''')
code('''from copy import deepcopy

def calls(decision):
    proposal = decision.get('question', {}).get('proposal')
    return [proposal['call']] if proposal else decision.get('calls', [])

def prepare(row):
    snapshot = deepcopy(row['input'])
    validate_input(snapshot)
    target = row['target']['decision']
    ctx = target.get('question', {}).get('argument_context') or {}
    expected = list(dict.fromkeys([(c['name'], c['version']) for c in calls(target)] +
                                  ([(ctx['name'], ctx['version'])] if ctx else [])))
    retrieved = [(c['name'], c['version']) for c in snapshot['capabilities']]
    return snapshot, expected, retrieved

prepared = [(row, *prepare(row)) for row in selected]
retrievable = [set(expected) <= set(retrieved) for _, _, expected, retrieved in prepared if expected]
print('Full public tool catalog; tool tham chiếu có trong context:', sum(retrievable), '/', len(retrievable))
''')
code('''# Chạy lại từ cell này sau khi restart kernel để đổi adapter, tránh giữ hai model trong VRAM.
import torch
if not RUN_INFERENCE:
    raise RuntimeError('Inference đã tắt. Đặt RUN_INFERENCE=True để chạy GPU.')
if not torch.cuda.is_available():
    raise RuntimeError('Kernel không có CUDA. Chọn Python global có PyTorch CUDA; không fallback CPU.')
DEVICE = torch.device('cuda:0')
if 'predictor' in globals():
    raise RuntimeError('Kernel đã có model. Restart Kernel trước khi nạp lại để tránh giữ hai model.')
MIN_FREE_VRAM_GIB = 4.0  # Ngưỡng dự phòng, không phải cam kết không OOM
MIN_FREE_RAM_GIB = 6.0
import psutil
free_vram, total_vram = torch.cuda.mem_get_info(DEVICE)
free_ram = psutil.virtual_memory().available
GiB = 1024**3
print(f'GPU: {torch.cuda.get_device_name(DEVICE)} | VRAM trống: {free_vram/GiB:.2f}/{total_vram/GiB:.2f} GiB | RAM trống: {free_ram/GiB:.2f} GiB')
if free_vram < MIN_FREE_VRAM_GIB * GiB or free_ram < MIN_FREE_RAM_GIB * GiB:
    raise RuntimeError('Không đủ bộ nhớ để nạp Nemotron. Restart Kernel và chờ training hoặc ứng dụng GPU khác kết thúc; không fallback CPU.')
if ADAPTER_PATH is not None:
    assert (Path(ADAPTER_PATH) / 'adapter_config.json').exists(), 'Sai thư mục adapter'
predictor = LocalPredictor(ModelConfig.load(CONFIG_PATH), ROOT,
    system_policy=POLICY_PATH.read_text(encoding='utf-8'),
    context_limit=CONTEXT_LIMIT, max_new_tokens=MAX_NEW_TOKENS, adapter_path=ADAPTER_PATH)
if any(p.device != DEVICE for p in predictor.model.parameters()):
    raise RuntimeError('Model hoặc adapter không nằm hoàn toàn trên cuda:0; dừng trước inference.')
''')
code('''import torch
results = []
for row, snapshot, expected_tools, retrieved_tools in prepared:
    prompt = serialize_prompt(snapshot)
    result = {'sample_id':row['sample_id'], 'raw_output':'', 'json_valid':False,
              'schema_valid':False, 'echo_valid':False, 'validator_pass':False,
              'semantic_quality':'NOT_EVALUATED', 'error':None,
              'user_text':snapshot['task']['goal'], 'expected':row['target'],
              'actual':None, 'decision_type_match':None, 'exact_match':None,
              'validator_status':'not_run', 'expected_tools':expected_tools,
              'retrieved_tools':retrieved_tools, 'retrieval_hit':set(expected_tools) <= set(retrieved_tools) if expected_tools else None,
              'tool_match':None, 'arguments_match':None}
    started = time.monotonic()
    try:
        rendered = predictor.render(prompt)
        inputs = predictor.tokenizer(rendered, return_tensors='pt', add_special_tokens=False).to(DEVICE)
        result['input_tokens'] = inputs['input_ids'].shape[1]
        budget = min(MAX_NEW_TOKENS, CONTEXT_LIMIT - result['input_tokens'])
        result['generation_budget'] = budget
        if budget <= 0:
            raise ValueError('context_overflow: không truncate snapshot')
        if torch.cuda.mem_get_info(DEVICE)[0] < 512 * 1024**2:
            raise RuntimeError('VRAM trống dưới 512 MiB; dừng batch để tránh tranh chấp bộ nhớ.')
        with torch.inference_mode():
            generated = predictor.model.generate(**inputs, max_new_tokens=budget,
                do_sample=False, pad_token_id=predictor.tokenizer.eos_token_id)
        result['raw_output'] = predictor.tokenizer.decode(generated[0, result['input_tokens']:], skip_special_tokens=True)
        result['generated_tokens'] = generated.shape[1] - result['input_tokens']
        parsed = json.loads(result['raw_output'])  # Không strip markdown hoặc think block
        result['json_valid'] = True
        validate_schema(parsed, 'root-decision-2.0')
        result['schema_valid'] = True
        result['echo_valid'] = all(parsed[k] == snapshot[k] for k in ('request_id','task_id','task_revision'))
        result['actual'] = parsed
        result['decision_type_match'] = parsed['decision']['type'] == row['target']['decision']['type']
        result['exact_match'] = parsed == row['target']
        expected_calls = calls(row['target']['decision'])
        if expected_calls:
            actual_calls = calls(parsed['decision'])
            signature = lambda cs: [(c['name'], c['version']) for c in cs]
            result['tool_match'] = signature(actual_calls) == signature(expected_calls)
            result['arguments_match'] = result['tool_match'] and [c['arguments'] for c in actual_calls] == [c['arguments'] for c in expected_calls]
        if parsed['decision']['type'] == 'finish' and parsed['decision']['outcome'] == 'success' and result['echo_valid']:
            # Exported train rows do not carry internal verifier or journal.
            result['validator_pass'] = None
            result['validator_status'] = 'not_verified_without_journal_and_verifier'
        else:
            result['validator_status'] = 'failed'
            validate_output(parsed, snapshot)
            result['validator_pass'] = True
            result['validator_status'] = 'pass_snapshot_only'
    except Exception as exc:
        result['error'] = type(exc).__name__ + ': ' + str(exc)
        if isinstance(exc, torch.cuda.OutOfMemoryError) or str(exc).startswith('VRAM trống dưới'):
            results.append(result)
            raise  # Không tiếp tục benchmark sau OOM
    finally:
        result['seconds'] = time.monotonic() - started
    results.append(result)
print({key:sum(r[key] is True for r in results) for key in ('json_valid','schema_valid','echo_valid','validator_pass','decision_type_match','exact_match')})
found = [r for r in results if r['retrieval_hit'] is True and calls(r['expected']['decision'])]
print('Nemotron chọn đúng tool khi có đủ trong context:', sum(r['tool_match'] is True for r in found), '/', len(found))
print('Arguments khớp nhãn trong nhóm này:', sum(r['arguments_match'] is True for r in found), '/', len(found))
print('Finish chưa kiểm evidence:', sum(r['validator_pass'] is None for r in results))
for r in results:
    print('\\n' + r['sample_id'] + ': ' + r['user_text'])
    print('Tool tham chiếu:', r['expected_tools'], '| Candidates:', r['retrieved_tools'], '| Đủ tool:', r['retrieval_hit'])
    print('Nhãn tham chiếu:', json.dumps(r['expected'], ensure_ascii=False))
    print('Nemotron:', r['raw_output'])
    if r['error']: print('Lỗi:', r['error'])
''')
code('''REPORT_DIR.mkdir(parents=True, exist_ok=True)
run_id = str(time.time_ns())
report = {'base_revision':predictor.model.config._name_or_path,
          'adapter_path':str(ADAPTER_PATH) if ADAPTER_PATH else None,
          'config_sha256':hashlib.sha256(CONFIG_PATH.read_bytes()).hexdigest(),
          'policy_sha256':hashlib.sha256(POLICY_PATH.read_bytes()).hexdigest(),
          'dataset_sha256':manifest['dataset_sha256'], 'split':DATA_SPLIT,
          'retrieval_mode':RETRIEVAL_MODE, 'top_k':TOP_K if registry else None,
          'retrieval_registry_version':registry.version if registry else None,
          'device':str(DEVICE), 'gpu':torch.cuda.get_device_name(DEVICE),
          'seed':SEED,'context_limit':CONTEXT_LIMIT,'max_new_tokens':MAX_NEW_TOKENS,
          'results':results,'semantic_quality_verified':False}
path = REPORT_DIR / (run_id + '.json')
with path.open('x', encoding='utf-8') as stream:
    json.dump(report, stream, ensure_ascii=False, indent=2)
print(path)
''')
md('''## Cách so sánh checkpoints
Notebook Nemotron mặc định test snapshot cố định sau distill. Giữ nguyên split, seed, sample size, policy và generation config khi so sánh. Không truncate snapshot; mẫu quá dài bị báo context overflow. Restart kernel rồi đổi ADAPTER_PATH và CONFIG_PATH tương ứng nếu đổi base model. Exact match chỉ là đối chiếu với nhãn train, không phải thước đo ngữ nghĩa. Finish success cần verifier nội bộ và journal để xác minh; notebook không coi thiếu chúng là model sai. Chạy eval dev riêng để đo tổng quát hóa.
''')
notebook={'cells':cells,'metadata':{'kernelspec':{'display_name':'Python 3 (global)','language':'python','name':'python3'},'language_info':{'name':'python','version':'3'}},'nbformat':4,'nbformat_minor':5}
path=Path('notebooks/test_nemotron_json.ipynb');path.parent.mkdir(exist_ok=True)
import sys
with path.open('w' if '--overwrite' in sys.argv else 'x',encoding='utf-8') as f:json.dump(notebook,f,ensure_ascii=False,indent=2)
print(path)
