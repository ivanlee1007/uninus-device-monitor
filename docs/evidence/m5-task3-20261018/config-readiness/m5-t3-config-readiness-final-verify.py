import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

scratch = Path('C:/Users/ivanl/.hermes/cache/scratch')
repo = scratch / 'device-monitor-m4-live'
out = scratch / 'm5-t3-config-readiness-final'
out.mkdir(exist_ok=False)
node = 'C:/Users/ivanl/.hermes/tools/node-26.7.0-win32-x64/node.exe'
env = os.environ.copy()
env.update(TMPDIR=str(out), TEMP=str(out), TMP=str(out), NODE=node, REQUIRE_BROWSER='1',
           M5_CONFIG_READINESS_OUTPUT=str(out / 'matrix-chrome.json'),
           M5_CONFIG_READINESS_NODE_OUTPUT=str(out / 'matrix-node.json'))
for key in ['CHROME_PATH', 'BROWSER_PATH', 'BROWSER_PATH_ONLY', 'GEOMETRY_PROBE_CHILD']:
    env.pop(key, None)

def run(label, args):
    result = subprocess.run(args, cwd=repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
    (out / (label + '.log')).write_bytes(result.stdout)
    assert result.returncode == 0, (label, result.stdout.decode(errors='replace')[-5000:])
    return result.stdout.decode(errors='replace')

reference = json.loads((scratch / 'm5-t3-spec-final/summary.json').read_text())['hashes']
originals = {name: value for name, value in reference.items() if 'device-monitor-m4-live' not in name}
assert all(hashlib.sha256(Path(name).read_bytes()).hexdigest() == value for name, value in originals.items())
text = run('node', [node, '--test', 'tests/card.test.cjs', 'tests/card.geometry.test.cjs'])
counts = {key: int(value) for key, value in re.findall(r'(?:# |\u2139 )(tests|pass|fail|skipped|cancelled) (\d+)', text)}
assert counts == {'tests': 163, 'pass': 163, 'fail': 0, 'cancelled': 0, 'skipped': 0}, counts
for label, args in [
    ('syntax-card', [node, '--check', 'custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js']),
    ('syntax-tests', [node, '--check', 'tests/card.operations.test.cjs']),
    ('syntax-fixture', [node, '--check', 'tests/card.operations.initialization.cjs']),
    ('ruff', ['uv', 'run', '--no-project', '--offline', '--with', 'ruff', 'ruff', 'check', '.']),
    ('compile', ['uv', 'run', '--no-project', '--offline', '--python', '3.14', 'python', '-m', 'compileall', '-q', 'custom_components', 'tests']),
    ('diff-check', ['git', 'diff', '--check']),
]:
    run(label, args)
backend = run('backend-diff', ['git', 'diff', 'aa63a6a', '--', 'custom_components', ':!custom_components/uninus_device_monitor/www'])
assert not backend
geometry = [json.loads((out / f'm5-t3-synthetic-local-{width}.json').read_text()) for width in [1920, 3840, 430]]
rows = [row for measurement in geometry for row in measurement['results']]
actions = [action for row in rows for action in row['actions']]
metrics = {'profiles': len(rows), 'max_overflow': max(row[key] for row in rows for key in ['document', 'card', 'section', 'form', 'controls']),
           'min_action_width': min(action['width'] for action in actions), 'min_action_height': min(action['height'] for action in actions),
           'native': [{'width': measurement['cardWidth'], 'kept': measurement['kept']} for measurement in geometry]}
matrices = {}
for name in ['node', 'chrome']:
    matrix = json.loads((out / f'matrix-{name}.json').read_text())
    assert len(matrix['rows']) == 34 and all(row['status'] == 'PASS' for row in matrix['rows']) and not matrix['unhandled']
    matrices[name] = {'cases': len(matrix['rows']), 'passed': sum(row['status'] == 'PASS' for row in matrix['rows']), 'unhandled': len(matrix['unhandled'])}
core = []
for version in ['2026.9.1', '2026.10.2']:
    text = (scratch / f'm5-t3-config-readiness-core-{version}.log').read_text()
    count = int(re.search(r'Ran (\d+) tests', text)[1])
    assert count == 36 and re.search(r'^OK$', text, re.M)
    capture = scratch / f'm5-t3-config-readiness-bridge-{version}'
    files = list(capture.glob('*.json'))
    assert len(files) == 5
    core.append({'version': version, 'tests': count, 'bridges': len(files)})
pure = (scratch / 'm5-t3-config-readiness-pure.log').read_text()
assert re.search(r'Ran 101 tests', pure) and re.search(r'^OK$', pure, re.M)
paths = ['custom_components/uninus_device_monitor/www/uninus-device-monitor-card.js', 'tests/card.operations.test.cjs',
         'tests/card.operations.initialization.cjs', 'tests/card.operations.initialization.html']
hashes = {name: hashlib.sha256((repo / name).read_bytes()).hexdigest() for name in paths}
assert all(hashlib.sha256(Path(name).read_bytes()).hexdigest() == value for name, value in originals.items())
summary = {'node': counts, 'matrix': matrices, 'geometry': metrics, 'core': core, 'pure': 101,
           'backend_diff_bytes': len(backend), 'original_spec_hashes_unchanged': originals, 'working_tree_sha256': hashes}
(out / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
print(json.dumps(summary, indent=2))
