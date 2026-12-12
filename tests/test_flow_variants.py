"""Hai variants chỉ là hai lựa chọn, không phải hai lệnh chạy tuần tự."""
from pathlib import Path
import copy
import pytest
from contracts.schema import validate_schema
from runtime.resources import ResourceRegistry
from runtime.skills import SkillCompiler, SkillRegistry, validate_variant_call
from runtime.errors import HarnessError

ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def compiled(tmp_path):
    registry=ResourceRegistry(ROOT,tmp_path).load()
    return SkillCompiler(registry).compile_file(ROOT/'skills/system.proc.run_command/SKILL.md')


def test_compile_variant_schema_and_projection(compiled):
    assert compiled.data['schema_version']=='skill-compiled/1.1'
    assert compiled.data['steps']==[]
    assert len(compiled.data['flow_variants'])==2
    assert compiled.status=='draft'
    assert SkillRegistry([compiled.data]).project()==[]
    assert compiled.projection()['flow_variants']==compiled.data['flow_variants']


@pytest.mark.parametrize('args',[
    {'mode':'argv','cwd':'.','executable':'python','argv':['--version']},
    {'mode':'powershell','cwd':'.','script':'Get-Date'}])
def test_exactly_one_variant(compiled,args):
    validate_variant_call(compiled.data,{'name':'proc.run','arguments':args})


@pytest.mark.parametrize('args',[
    {'mode':'cmd','cwd':'.','script':'echo x'},
    {'mode':'argv','cwd':'.','script':'Get-Date'},
    {'mode':'powershell','cwd':'.','script':'Get-Date','argv':[]},
    {'mode':'argv','cwd':'.','executable':'python'}])
def test_invalid_variant_rejected(compiled,args):
    with pytest.raises(HarnessError):validate_variant_call(compiled.data,{'name':'proc.run','arguments':args})


def test_duplicate_variant_rejected(tmp_path):
    text=(ROOT/'skills/system.proc.run_command/SKILL.md').read_text(encoding='utf-8')
    text=text.replace('equals: powershell','equals: argv')
    path=tmp_path/'system.proc.run_command'/'SKILL.md';path.parent.mkdir();path.write_text(text,encoding='utf-8')
    registry=ResourceRegistry(ROOT,tmp_path/'data').load()
    with pytest.raises(HarnessError,match='duplicate'):
        SkillCompiler(registry).compile_file(path)


def test_root_21_accepts_variant_projection(compiled):
    import json
    snap=json.loads((ROOT/'contracts/fixtures/root-step-2.0.json').read_text(encoding='utf-8'))
    projection=compiled.projection();projection['status']='validated' # fixture only
    snap['schema_version']='root-step/2.1';snap['skills']=[projection]
    validate_schema(snap,'root-step-2.1')
    with pytest.raises(ValueError):validate_schema(snap,'root-step-2.0')
