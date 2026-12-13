"""CLI preflight only. Real rollout/train deliberately unavailable until adapters exist."""
import argparse
import json
from .config import RunConfig


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=['check-config', 'mock-pilot'])
    parser.add_argument('--config')
    parser.add_argument('--output')
    args = parser.parse_args()
    if args.stage == 'mock-pilot':
        if not args.output:
            parser.error('--output required; use a new directory')
        from .runner import run_mock_pilot
        print(json.dumps(run_mock_pilot(args.output)))
        return
    if not args.config:
        parser.error('--config required')
    with open(args.config, encoding='utf-8') as stream:
        config = RunConfig(**json.load(stream)).validate()
    print(json.dumps({'configuration_valid': True, 'run_id': config.run_id,
                      'mode': 'mock' if config.mock else 'real',
                      'execution_ready': False, 'reason': 'rollout adapters and trainer not implemented'}))


if __name__ == '__main__':
    main()
