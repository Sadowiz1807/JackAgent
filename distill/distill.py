"""CLI preflight only. Real rollout/train deliberately unavailable until adapters exist."""
import argparse
import json
from .config import RunConfig


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=['check-config', 'mock-pilot', 'teacher-pilot', 'advance-teacher',
                                          'collect-teacher', 'import-review', 'export-dataset', 'eval',
                                          'sandbox-pilot'])
    parser.add_argument('--config')
    parser.add_argument('--output')
    parser.add_argument('--store')
    parser.add_argument('--review')
    parser.add_argument('--reviewer')
    parser.add_argument('--expected-value', type=int)
    parser.add_argument('--manifest')
    parser.add_argument('--dataset')
    parser.add_argument('--model-version')
    parser.add_argument('--registry-version')
    parser.add_argument('--system-policy-file')
    parser.add_argument('--split-manifest')
    parser.add_argument('--adapter')
    parser.add_argument('--project-root', default='.')
    parser.add_argument('--context-limit', type=int, default=2048)
    parser.add_argument('--max-new-tokens', type=int, default=256)
    parser.add_argument('--split', default='train')
    parser.add_argument('--scenario-id', default='fixture_read')
    parser.add_argument('--value', type=int, default=7)
    parser.add_argument('--request-id', default='req_001')
    parser.add_argument('--read-request-id', default='req_002')
    parser.add_argument('--task-id', default='task_1')
    parser.add_argument('--source-project', default='tests/fixtures/project')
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
        print(json.dumps(run_teacher_pilot(args.output, scenario_id=args.scenario_id, value=args.value,
                                           request_id=args.request_id, read_request_id=args.read_request_id,
                                           task_id=args.task_id), ensure_ascii=False))
        return
    if args.stage == 'advance-teacher':
        if not args.output or args.expected_value is None:
            parser.error('--output and --expected-value required')
        from .runner import advance_teacher_pilot
        print(json.dumps(advance_teacher_pilot(args.output, expected_value=args.expected_value,
                                               read_request_id=args.read_request_id,
                                               task_id=args.task_id), ensure_ascii=False))
        return
    if args.stage == 'collect-teacher':
        if not args.output or args.expected_value is None or not args.store:
            parser.error('--output --expected-value --store required')
        from .runner import collect_teacher_pilot
        print(json.dumps(collect_teacher_pilot(args.output, expected_value=args.expected_value,
                                               store_path=args.store, split=args.split), ensure_ascii=False))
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
            required_split=args.split,
        )
        print(json.dumps({'records': manifest['record_count'], 'output': args.output, 'manifest': args.manifest}))
        return
    if args.stage == 'sandbox-pilot':
        if not args.output:
            parser.error('--output required; use a new directory')
        from .harness_runner import run_sandbox_pilot
        print(json.dumps(run_sandbox_pilot(args.output, source_project=args.source_project,
                                           scenario_id=args.scenario_id, store_path=args.store,
                                           split=args.split), ensure_ascii=False))
        return
    if args.stage == 'eval':
        if not args.dataset or not args.manifest or not args.config or not args.adapter or not args.system_policy_file:
            parser.error('--dataset --manifest --config --adapter --system-policy-file required')
        from .eval import evaluate_artifact, write_report
        from model.root.config import ModelConfig
        from model.root.model import LocalPredictor
        config = ModelConfig.load(args.config)
        policy = open(args.system_policy_file, encoding='utf-8').read()
        predictor = LocalPredictor(config, args.project_root, system_policy=policy,
                                   context_limit=args.context_limit,
                                   max_new_tokens=args.max_new_tokens,
                                   adapter_path=args.adapter)
        report = evaluate_artifact(args.dataset, args.manifest, predictor, required_split=args.split)
        if args.output:
            write_report(report, args.output)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    if not args.config:
        parser.error('--config required')
    with open(args.config, encoding='utf-8') as stream:
        config = RunConfig(**json.load(stream)).validate()
    print(json.dumps({'configuration_valid': True, 'run_id': config.run_id,
                      'mode': 'mock' if config.mock else 'real',
                      'sandbox': {'mode': config.sandbox_mode, 'roots': list(config.sandbox_roots),
                                  'enforcement': 'context_only_not_os_sandbox'},
                      'execution_ready': False,
                      'reason': 'role-isolated rollout adapter and real usage/cost policy not implemented'}))


if __name__ == '__main__':
    main()
