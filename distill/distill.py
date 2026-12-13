"""CLI preflight only. Real rollout/train deliberately unavailable until adapters exist."""
import argparse
import json
from .config import RunConfig


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=['check-config', 'mock-pilot', 'teacher-pilot', 'advance-teacher',
                                          'collect-teacher', 'import-review', 'export-dataset'])
    parser.add_argument('--config')
    parser.add_argument('--output')
    parser.add_argument('--store')
    parser.add_argument('--review')
    parser.add_argument('--reviewer')
    parser.add_argument('--expected-value', type=int)
    parser.add_argument('--manifest')
    parser.add_argument('--model-version')
    parser.add_argument('--registry-version')
    parser.add_argument('--system-policy-file')
    parser.add_argument('--split-manifest')
    args = parser.parse_args()
    if args.stage == 'mock-pilot':
        if not args.output:
            parser.error('--output required; use a new directory')
        from .runner import run_mock_pilot
        print(json.dumps(run_mock_pilot(args.output)))
        return
    if args.stage == 'teacher-pilot':
        if not args.output:
            parser.error('--output required; use a new directory')
        from .runner import run_teacher_pilot
        print(json.dumps(run_teacher_pilot(args.output), ensure_ascii=False))
        return
    if args.stage == 'advance-teacher':
        if not args.output or args.expected_value is None:
            parser.error('--output and --expected-value required')
        from .runner import advance_teacher_pilot
        print(json.dumps(advance_teacher_pilot(args.output, expected_value=args.expected_value), ensure_ascii=False))
        return
    if args.stage == 'collect-teacher':
        if not args.output or args.expected_value is None or not args.store:
            parser.error('--output --expected-value --store required')
        from .runner import collect_teacher_pilot
        print(json.dumps(collect_teacher_pilot(args.output, expected_value=args.expected_value,
                                               store_path=args.store), ensure_ascii=False))
        return
    if args.stage == 'import-review':
        if not args.store or not args.review or not args.reviewer or args.expected_value is None:
            parser.error('--store --review --reviewer --expected-value required')
        from .oracle import check_read_state
        from .store import ReviewStore
        store = ReviewStore(args.store)
        try:
            count = store.import_review(
                args.review,
                args.reviewer,
                lambda record: check_read_state(record['input'], record['target'], expected_value=args.expected_value),
            )
        finally:
            store.close()
        print(json.dumps({'imported': count}))
        return
    if args.stage == 'export-dataset':
        if not args.store or not args.output or not args.manifest or not args.model_version or not args.registry_version or not args.system_policy_file or args.expected_value is None:
            parser.error('--store --output --manifest --model-version --registry-version --system-policy-file --expected-value required')
        if not args.split_manifest:
            parser.error('--split-manifest required for the export gate')
        from .exporter import export_training_artifact
        from .oracle import check_read_state
        from .store import ReviewStore
        import hashlib
        store = ReviewStore(args.store)
        try:
            records = store.approved_records()
        finally:
            store.close()
        if not records:
            raise SystemExit('no approved records')
        policy = open(args.system_policy_file, encoding='utf-8').read()
        manifest = export_training_artifact(
            records,
            args.output,
            args.manifest,
            lambda record: check_read_state(record['input'], record['target'], expected_value=args.expected_value),
            model_version=args.model_version,
            registry_version=args.registry_version,
            system_policy_sha256=hashlib.sha256(policy.encode('utf-8')).hexdigest(),
            split_manifest=args.split_manifest,
        )
        print(json.dumps({'records': manifest['record_count'], 'output': args.output, 'manifest': args.manifest}))
        return
    if not args.config:
        parser.error('--config required')
    with open(args.config, encoding='utf-8') as stream:
        config = RunConfig(**json.load(stream)).validate()
    print(json.dumps({'configuration_valid': True, 'run_id': config.run_id,
                      'mode': 'mock' if config.mock else 'real',
                      'execution_ready': False,
                      'reason': 'role-isolated rollout adapter and real usage/cost policy not implemented'}))


if __name__ == '__main__':
    main()
