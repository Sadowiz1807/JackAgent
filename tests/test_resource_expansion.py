"""Resource tests không thực thi OS/network/clipboard thật."""
from pathlib import Path
from types import SimpleNamespace
import importlib.util
import json
import pytest
from jsonschema import Draft202012Validator
from runtime.resources import ResourceRegistry

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture
def registry(tmp_path):
    return ResourceRegistry(ROOT, tmp_path, config={'mode': 'fake'}).load()

@pytest.fixture
def context(tmp_path):
    return SimpleNamespace(project_root=tmp_path, data_dir=tmp_path/'data', config={'mode':'fake','policy':{'external_search_enabled':False}})


def invoke(registry, name, args, context):
    cap=registry.capability(name)
    Draft202012Validator(cap['input_schema']).validate(args)
    result=registry.executor(name)(args,context)
    if result['status']=='succeeded':
        Draft202012Validator(cap['output_schema']).validate(result['data'])
    return result


def test_all_new_resource_bindings_load(registry):
    names=['files.search','files.index','files.open','clipboard.read','clipboard.write','text.summarize','proc.run','proc.status','app.list','app.launch','browser.open_url','web.search','web.read']
    for name in names: assert callable(registry.executor(name))


def test_files_find_index_and_open_unknown(registry,context):
    (context.project_root/'report.txt').write_text('hello',encoding='utf-8')
    found=invoke(registry,'files.search',{'root':str(context.project_root),'query':'report'},context)
    assert found['data']['files'][0]['name']=='report.txt'
    indexed=invoke(registry,'files.index',{'root':str(context.project_root)},context)
    assert indexed['data']['entries']
    opened=invoke(registry,'files.open',{'path':str(context.project_root/'report.txt')},context)
    assert opened['verification']['status']=='unknown'
    (context.project_root/'unsafe.ps1').write_text('exit',encoding='utf-8')
    assert invoke(registry,'files.open',{'path':str(context.project_root/'unsafe.ps1')},context)['status']=='failed'


def test_search_bounded(registry,context):
    for i in range(4):(context.project_root/f'{i}.txt').write_text('x')
    result=invoke(registry,'files.search',{'root':'.','query':'','limit':2},context)
    assert result['data']['truncated'] and len(result['data']['files'])==2


def test_clipboard_fake_readback_and_local_summary(registry,context):
    text='Một câu quan trọng. Một câu quan trọng khác. Nội dung cuối.'
    assert invoke(registry,'clipboard.write',{'text':text},context)['verification']['status']=='verified'
    assert invoke(registry,'clipboard.read',{},context)['data']['text']==text
    result=invoke(registry,'text.summarize',{'text':text,'sentences':1},context)
    assert result['data']['method']=='extractive'
    assert result['data']['summary'] in text


@pytest.mark.parametrize('args',[
 {'mode':'argv','cwd':'.','executable':'python','argv':['--version']},
 {'mode':'powershell','cwd':'.','script':'Get-Date'}])
def test_process_fake_only(registry,context,args):
    result=invoke(registry,'proc.run',args,context)
    assert result['data']['simulated']
    assert registry.capability('proc.run')['execution']['requires_confirmation']


def test_process_schema_rejects_mixed_shell(registry):
    schema=registry.capability('proc.run')['input_schema']
    assert not Draft202012Validator(schema).is_valid({'mode':'argv','cwd':'.','executable':'x','argv':[],'script':'x'})


def test_browser_and_app_do_not_fake_verified(registry,context):
    assert invoke(registry,'browser.open_url',{'url':'https://example.org'},context)['verification']['status']=='unknown'
    assert invoke(registry,'browser.open_url',{'url':'file:///secret'},context)['status']=='failed'
    assert invoke(registry,'app.launch',{'application':'anything.exe'},context)['verification']['status']=='unknown'


def test_registered_catalog_no_discovery_in_fake(registry,context):
    context.data_dir.mkdir()
    (context.data_dir/'app_catalog.json').write_text(json.dumps([{'name':'Browser X','path':'example.exe'}]))
    result=invoke(registry,'app.list',{'query':'browser'},context)
    assert len(result['data']['applications'])==1


def test_web_fake_never_falls_back_to_network(registry,context,monkeypatch):
    import socket
    def fail(*a,**k):raise AssertionError('network called')
    monkeypatch.setattr(socket,'getaddrinfo',fail)
    context.config['policy']['external_search_enabled']=True
    assert invoke(registry,'web.read',{'url':'https://example.org'},context)['status']=='failed'


def test_web_blocks_private_dns(monkeypatch):
    from resources._web import public_url
    import socket
    monkeypatch.setattr(socket,'getaddrinfo',lambda *a,**k:[(2,1,6,'',('127.0.0.1',443))])
    with pytest.raises(ValueError,match='non-public'):
        public_url('https://example.org',{})


def test_resource_schema_clipboard_exception_only():
    from contracts.schema import validate_schema
    manifest=json.loads((ROOT/'resources/clipboard/resource.json').read_text(encoding='utf-8'))
    validate_schema(manifest,'resource-1.1')
    with pytest.raises(ValueError):validate_schema(manifest,'resource-1.0')
    manifest['resource_id']='anything'
    manifest['path']='resources/anything/'
    with pytest.raises(ValueError):validate_schema(manifest,'resource-1.1')


def test_cache_hit_keeps_original_timestamp(context,monkeypatch):
    import hashlib,time
    from resources import _web
    context.config['mode']='real'
    context.config['policy']['external_search_enabled']=True
    url='https://example.org/'
    cache=context.data_dir/'cache'/'web';cache.mkdir(parents=True)
    data={'html':'<p>cached</p>','url':url,'bytes':13,'fetched_at':'2026-01-01T00:00:00Z','stored_at':time.time()}
    (cache/(hashlib.sha256(url.encode()).hexdigest()+'.json')).write_text(json.dumps(data))
    monkeypatch.setattr(_web,'public_url',lambda *a:None)
    monkeypatch.setattr(_web.socket,'create_connection',lambda *a,**k:pytest.fail('cache hit made network connection'))
    result=_web.read_page({'url':url},context)
    assert result['data']['from_cache'] is True
    assert result['data']['fetched_at']==data['fetched_at']


def test_ask_user_tts_is_plain_question_text(rig):
    text='Tác vụ thử: bạn muốn mở tệp nào?'
    rig.root.push({'decision':{'type':'ask_user','question':{
        'text':text,'purpose':'clarification','argument_context':None,
        'missing_fields':[],'choices':[],'allow_free_text':True}}})
    rig.start()
    item=rig.harness.tts.next()
    assert item.text==text
    assert item.kind=='question'
    assert item.question_id


def test_search_parser_fixture():
    spec=importlib.util.spec_from_file_location('search_fixture',ROOT/'resources/web.search/search.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    parser=mod.Results()
    parser.feed('<a class="result__a" href="https://example.org">Ví dụ</a>')
    assert parser.items==[{'url':'https://example.org','title':'Ví dụ'}]
