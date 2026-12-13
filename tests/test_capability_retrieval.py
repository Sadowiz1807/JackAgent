from pathlib import Path

from runtime.resources import ResourceRegistry
from runtime.retrieval import Bm25Index, capability_text, rank_capabilities, recall_at_k


def _registry():
    root = Path('tests/fixtures/project')
    return ResourceRegistry(root, root / 'data').load()


def test_bm25_ranks_vietnamese_capability_names():
    registry = _registry()
    names = [item['name'] for item in registry.project_capabilities('đặt âm lượng loa', top_k=3)]
    assert names[0] == 'audio.set_volume'
    names = [item['name'] for item in registry.project_capabilities('tìm thông tin web', top_k=2)]
    assert names[0] == 'test.web_search'


def test_top_k_and_required_capabilities_are_unioned():
    registry = _registry()
    names = [item['name'] for item in registry.project_capabilities(
        'echo nội dung', top_k=1, required=['test.read_state'])]
    assert names[:2] == ['test.read_state', 'test.echo']
    assert len(names) == 2


def test_bm25_index_is_deterministic():
    docs = {'b': capability_text({'name': 'audio.set_volume', 'description': 'đặt âm lượng'}),
            'a': capability_text({'name': 'test.echo', 'description': 'trả lời'})}
    assert Bm25Index(docs).search('âm lượng', top_k=2)[0][0] == 'b'
    assert rank_capabilities({'a': {'name': 'a', 'description': 'x'},
                              'b': {'name': 'b', 'description': 'y'}}, 'y', top_k=1) == ['b']


def test_search_describe_and_recall_regression():
    registry = _registry()
    assert registry.search_capabilities('đặt âm lượng loa', top_k=2)[0]['name'] == 'audio.set_volume'
    described = registry.describe_capability('audio.set_volume', '1.0.0')
    assert described['name'] == 'audio.set_volume' and 'input_schema' in described
    report = recall_at_k(registry.capabilities, [
        {'query': 'đặt âm lượng loa', 'expected': ['audio.set_volume']},
        {'query': 'tìm thông tin web', 'expected': ['test.web_search']},
    ], top_k=3)
    assert report['recall'] == 1.0 and report['failures'] == []


def test_embedding_injection_is_used_instead_of_bm25():
    registry = _registry()
    def embedding(text):
        value = text.lower()
        return [float('đặt' in value), float('echo' in value)]
    names = [item['name'] for item in registry.project_capabilities(
        'đặt âm lượng', top_k=1, embedding=embedding)]
    assert names == ['audio.set_volume']


def test_batch_embedder_object_is_supported():
    class BatchEmbedder:
        def embed(self, texts, *, query=False):
            return [[1.0 if 'đặt' in text.lower() else 0.0] for text in texts]
    registry = _registry()
    names = [item['name'] for item in registry.project_capabilities(
        'đặt âm lượng', top_k=1, embedding=BatchEmbedder())]
    assert names == ['audio.set_volume']


def test_snapshot_uses_top_k_capability_projection(rig):
    rig.harness.snapshot_builder.config['skills_top_k'] = 1
    rig.harness.snapshot_builder.config['capabilities_top_k'] = 2
    rig.root.push({'decision': {'type': 'report_blocked', 'reason_code': 'x', 'message': 'x',
                                'missing_capabilities': [], 'missing_resources': []}})
    rig.start(text='đặt âm lượng loa')
    snapshot = rig.root.prompts[0]
    names = [item['name'] for item in snapshot['capabilities']]
    assert 'audio.set_volume' in names
    assert len(names) == 2
    assert len(snapshot['skills']) == 1
