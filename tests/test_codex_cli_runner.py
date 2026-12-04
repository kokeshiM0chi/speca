"""Subprocess contract tests; no model request or authentication is performed."""

import asyncio
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

from orchestrator.codex_cli_runner import CodexCLIRunner
from orchestrator.config import get_phase_config
from orchestrator.runner import CircuitBreakerTripped
from orchestrator.collector import ResultCollector
from orchestrator.base import Phase01Orchestrator
from orchestrator import runtime_registry


@pytest.fixture
def runner_factory(tmp_path, monkeypatch):
    monkeypatch.setenv('SPECA_OUTPUT_DIR', str(tmp_path / 'outputs'))
    executable = tmp_path / 'fake-codex'
    executable.write_text('#!' + sys.executable + '\n' + r'''
import json, os, re, sys, time
from pathlib import Path
prompt = sys.stdin.read()
assert sys.argv[1:6] == ['exec', '--json', '--sandbox', 'workspace-write', '--output-last-message']
assert sys.argv[-1] == '-'
def value(key):
    return re.findall(r'\b' + key + r'=("[^"]*"|\S+)', prompt)[-1].strip('"')
mode = os.environ.get('FAKE_CODEX_MODE', 'success')
if mode == 'timeout': time.sleep(5)
if 'OUTPUT_DIR=' in prompt:
    output = Path(value('OUTPUT_DIR'))
    (output / 'spec').mkdir()
    (output / 'spec' / 'SG-001_rule.mmd').write_text('stateDiagram-v2\n  [*] --> q\n')
    context = json.loads(Path(value('CONTEXT_FILE')).read_text())
    item = next(iter(context.values()))
    assert Path(item['local_path']).is_file()
    assert '<inlined_subgraph_extractor>' in prompt
    result = {'specs': [{'source_url': item['url'], 'title': 'spec',
              'sub_graphs': [{'id': 'SG-001', 'name': 'rule', 'mermaid_file': 'spec/SG-001_rule.mmd'}]}]}
else:
    result = {'properties': [{'property_id': 'PROP-001', 'text': 'Synthetic condition',
              'assertion': 'a => b', 'type': 'invariant', 'covers': 'SG-001'}]}
    Path(value('OUTPUT_FILE')).write_text(json.dumps(result))
Path(sys.argv[6]).write_text('```json\n' + json.dumps(result) + '\n```')
print(json.dumps({'type': 'thread.started', 'thread_id': 'synthetic'}))
if mode == 'failed':
    print(json.dumps({'type': 'turn.failed', 'error': {'message': 'synthetic permission denial'}}))
elif mode != 'incomplete':
    print(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 10, 'output_tokens': 5}}))
sys.exit(2 if mode == 'failed' else 0)
''')
    executable.chmod(0o755)
    monkeypatch.setattr('orchestrator.codex_cli_runner.shutil.which', lambda _: str(executable))

    def make(phase):
        config = get_phase_config(phase).model_copy(deep=True)
        return CodexCLIRunner(config, asyncio.Semaphore(1), max_retries=0)
    return make


@pytest.mark.asyncio
async def test_directory_results_survive_collection_for_01e(runner_factory, tmp_path):
    runner = runner_factory('01b')
    source = tmp_path / 'source.md'
    source.write_text('Synthetic specification')
    results = await runner.run_batch([{'url': 'https://example.invalid/spec', 'local_path': str(source)}], 0, 0)
    assert results[0]['source_url'] == 'https://example.invalid/spec'
    ResultCollector(runner.config).save_partial(results, 0, 0)
    items = Phase01Orchestrator('01e', 1, 1).load_items()
    assert len(items) == 1
    assert Path(items[0]['file_path']).is_file()


@pytest.mark.asyncio
async def test_property_file_and_compatibility_log(runner_factory):
    runner = runner_factory('01e')
    results = await runner.run_batch([{'file_path': 'synthetic'}], 0, 0)
    assert results[0]['property_id'] == 'PROP-001'
    log = next(runner.log_dir.glob('*.log.jsonl'))
    assert runner._parse_results_from_log(log) == results


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['failed', 'incomplete', 'timeout'])
async def test_does_not_accept_partial_output_on_failed_turn(runner_factory, monkeypatch, mode):
    runner = runner_factory('01e')
    monkeypatch.setenv('FAKE_CODEX_MODE', mode)
    if mode == 'timeout':
        runner.config.timeout_seconds = 0.05
    with pytest.raises(CircuitBreakerTripped):
        await runner.run_batch([{'file_path': 'synthetic'}], 0, 0)
    assert len(list(runner.output_dir.glob('*ASYNC_QUEUE*'))) == 1


def test_codex_cli_registry_does_not_probe_credentials(monkeypatch):
    monkeypatch.setattr(runtime_registry, '_which', lambda _: '/synthetic/codex')
    monkeypatch.setattr(runtime_registry, '_run', lambda *a, **k: pytest.fail('must not run auth probes'))
    assert runtime_registry.probe('codex-cli').available
