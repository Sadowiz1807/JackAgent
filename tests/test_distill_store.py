import json
import pytest
from distill.store import ReviewStore
from distill.review import export_records


def reviewed(path, records, status='ACCEPTED'):
    export_records(records,path)
    rows=[json.loads(line) for line in path.read_text().splitlines()]
    for row in rows:row['review']['status']=status
    path.write_text(''.join(json.dumps(row)+'\n' for row in rows))


def test_import_resume_idempotent_and_immutable(tmp_path):
    record={'id':'a','kind':'sample','input':{},'target':{'value':1}}
    path=tmp_path/'review.jsonl';reviewed(path,[record])
    store=ReviewStore(tmp_path/'audit.db')
    try:
        store.register([record]);store.register([record])
        with pytest.raises(ValueError):store.register([{**record,'target':{'value':2}}])
        assert store.import_review(path,'user',lambda _:True)==1
        assert store.import_review(path,'user',lambda _:True)==0
    finally:store.close()
    store=ReviewStore(tmp_path/'audit.db')
    try:assert len(store.approved_records())==1
    finally:store.close()


def test_import_without_registered_source_is_rejected(tmp_path):
    record={'id':'missing','kind':'sample','input':{},'target':{}}
    path=tmp_path/'review.jsonl';reviewed(path,[record])
    store=ReviewStore(tmp_path/'audit.db')
    try:
        with pytest.raises(ValueError,match='unknown'):
            store.import_review(path,'user',lambda _:True)
    finally:
        store.close()


def test_invalid_batch_never_partially_approved(tmp_path):
    records=[{'id':i,'kind':'sample','target':{}} for i in ['a','b']]
    path=tmp_path/'review.jsonl';reviewed(path,records)
    store=ReviewStore(tmp_path/'audit.db')
    try:
        store.register(records)
        with pytest.raises(ValueError):store.import_review(path,'user',lambda r:r['id']=='a')
        assert store.approved_records()==[]
    finally:store.close()


def test_rejection_revokes_and_old_import_does_not_reactivate(tmp_path):
    record={'id':'a','kind':'sample','target':{}}
    accept=tmp_path/'accept.jsonl';reject=tmp_path/'reject.jsonl'
    reviewed(accept,[record]);reviewed(reject,[record],'REJECTED')
    store=ReviewStore(tmp_path/'audit.db')
    try:
        store.register([record]);store.import_review(accept,'user',lambda _:True)
        store.import_review(reject,'user',lambda _:True)
        assert store.approved_records()==[]
        assert store.import_review(accept,'user',lambda _:True)==0
        assert store.approved_records()==[]
    finally:store.close()
