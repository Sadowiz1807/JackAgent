"""Read-only offline readiness check. Never loads weights or launches training."""
import argparse
import hashlib
import json
from pathlib import Path
from model.root.train import load_training_artifact, validate_training_records
from contracts.split_integrity import validate_inventory


def check(train_data, train_manifest, dev_data, dev_manifest, policy_file):
    blockers = []
    result = {'ready_for_dataset_stage': False, 'ready_to_train': False, 'blockers': blockers}
    try:
        policy = Path(policy_file).read_text(encoding='utf-8')
        expected = hashlib.sha256(policy.encode()).hexdigest()
        train, tm = load_training_artifact(train_data, train_manifest)
        dev, dm = load_training_artifact(dev_data, dev_manifest, required_split='dev')
        validate_training_records(train, policy)
        validate_training_records(dev, policy, required_split='dev')
        validate_inventory(train + dev)
        for manifest in (tm, dm):
            if manifest['system_policy_sha256'] != expected:
                raise ValueError('system policy hash mismatch')
        if (tm['model_version'],tm['registry_version']) != (dm['model_version'],dm['registry_version']):
            raise ValueError('train/dev model-registry mismatch')
        result.update(ready_for_dataset_stage=True, train_records=len(train), dev_records=len(dev))
        blockers.append('Dataset gate passed only: tokenizer/profile memory probe and run approval still required before training.')
    except (ValueError, KeyError, TypeError, OSError) as exc:
        blockers.append(f'{type(exc).__name__}: {exc}')
    return result


def main():
    parser = argparse.ArgumentParser()
    for name in ('train-data','train-manifest','dev-data','dev-manifest','policy-file'):
        parser.add_argument('--'+name, required=True)
    args = parser.parse_args()
    report = check(args.train_data,args.train_manifest,args.dev_data,args.dev_manifest,args.policy_file)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['ready_for_dataset_stage']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
