"""End-to-end DSH check against a mock OpenAI-compatible relay.

This test never calls MultiTool and never spends quota. It starts a local mock
on a free loopback port, writes a temporary DSH patch, and runs the installed
`dsh` headless profile with an isolated DSH_HOME. It verifies that DSH sends
the configured bearer token and model, and that tool definitions fit the
relay limits (<=128 tools, names <=64 chars, ASCII word/hyphen).
"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL_NAME = re.compile(r'^[\w-]{1,64}$', re.ASCII)
MARKER = 'DSH-RELAY-OK'


def main() -> int:
    dsh = shutil.which('dsh')
    if not dsh:
        print('SKIP dsh is not installed')
        return 0
    with tempfile.TemporaryDirectory(prefix='mt-dsh-e2e-') as tmp:
        root = Path(tmp)
        dsh_home = root / 'dsh-home'
        dsh_home.mkdir()
        project = root / 'project'
        project.mkdir()
        (project / '.git').mkdir()
        recorded = root / 'requests.jsonl'

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send_json(self, status, payload):
                data = json.dumps(payload).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path != '/v1/models':
                    return self.send_error(404)
                if self.headers.get('Authorization') != 'Bearer test-relay-key':
                    return self.send_error(401)
                return self._send_json(200, {'object': 'list', 'data': [
                    {'id': 'deepseek-v4.1-flash', 'object': 'model', 'created': 0, 'owned_by': 'test'}]})

            def do_POST(self):
                if self.path != '/v1/chat/completions':
                    return self.send_error(404)
                if self.headers.get('Authorization') != 'Bearer test-relay-key':
                    return self.send_error(401)
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))) or b'{}')
                tools = body.get('tools') or []
                names = []
                for item in tools:
                    if isinstance(item, dict):
                        fn = item.get('function') if isinstance(item.get('function'), dict) else {}
                        names.append(str(fn.get('name', '')))
                info = {
                    'authorized': True,
                    'model': body.get('model'),
                    'stream': body.get('stream'),
                    'tool_count': len(tools),
                    'tool_names': names,
                    'max_tool_name': max([len(n) for n in names], default=0),
                    'invalid_tool_names': [n for n in names if not TOOL_NAME.fullmatch(n)],
                    'parallel_tool_calls': body.get('parallel_tool_calls'),
                    'top_level_fields': sorted(body.keys()),
                }
                with recorded.open('a', encoding='utf-8') as handle:
                    handle.write(json.dumps(info, ensure_ascii=False) + '\n')
                model = body.get('model') or 'deepseek-v4.1-flash'
                if body.get('stream'):
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/event-stream')
                    self.send_header('Cache-Control', 'no-cache')
                    self.end_headers()

                    def emit(obj):
                        self.wfile.write(('data: ' + json.dumps(obj) + '\n\n').encode('utf-8'))
                        self.wfile.flush()

                    base = {'id': 'chatcmpl-test', 'object': 'chat.completion.chunk', 'created': 0, 'model': model}
                    emit({**base, 'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': MARKER}, 'finish_reason': None}]})
                    emit({**base, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}],
                          'usage': {'prompt_tokens': 10, 'completion_tokens': 2, 'total_tokens': 12}})
                    self.wfile.write(b'data: [DONE]\n\n')
                    self.wfile.flush()
                else:
                    self._send_json(200, {
                        'id': 'chatcmpl-test', 'object': 'chat.completion', 'created': 0, 'model': model,
                        'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': MARKER}, 'finish_reason': 'stop'}],
                        'usage': {'prompt_tokens': 10, 'completion_tokens': 2, 'total_tokens': 12},
                    })

        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_port
            patch = root / 'dsh-patch.yml'
            patch.write_text(f"""- id: llm-pi-ai
  name: "@deepseek-ai/dsh-llm-pi-ai"
  config:
    providers:
      relay-test:
        displayName: Relay Test
        apiKeyEnv: TEST_RELAY_KEY
        api: openai-completions
        baseURL: http://127.0.0.1:{port}/v1
        models:
          - id: deepseek-v4.1-flash
            name: Test DeepSeek
            contextWindow: 512000
            maxTokens: 8192
            input:
              - text
            reasoningEfforts: false
- id: agent-default-model
  name: "@deepseek-ai/dsh-agent-default-model"
  config:
    provider: relay-test
    model: deepseek-v4.1-flash
""", encoding='utf-8')
            env = {
                **os.environ,
                'DSH_HOME': str(dsh_home),
                'TEST_RELAY_KEY': 'test-relay-key',
                'DSH_TELEMETRY_MODE': 'DISABLED',
            }
            output = root / 'dsh-output.jsonl'
            command = [
                dsh,
                '--profile', 'headless',
                '--patch', str(patch),
                '--json',
                '--permission-mode', 'read-only',
                f'Reply with only {MARKER} and do not use tools.',
            ]
            if os.name == 'nt':
                command = subprocess.list2cmdline(command)
                shell = True
            else:
                shell = False
            try:
                result = subprocess.run(command, shell=shell, cwd=project, env=env, capture_output=True,
                                        text=True, encoding='utf-8', timeout=90)
                output.write_text(result.stdout + '\n--- STDERR ---\n' + result.stderr, encoding='utf-8')
                if not recorded.exists():
                    raise AssertionError(f'DSH did not send a request to the mock relay.\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}')
                requests = [json.loads(line) for line in recorded.read_text(encoding='utf-8').splitlines() if line.strip()]
                assert requests, 'empty request log'
                for info in requests:
                    assert info['authorized'] and info['model'] == 'deepseek-v4.1-flash', info
                    assert info['tool_count'] <= 128, info
                    assert not info['invalid_tool_names'], info
                    assert info['max_tool_name'] <= 64, info
                main = max(requests, key=lambda item: item['tool_count'])
                assert result.returncode == 0, (result.returncode, result.stderr[-2000:])
                assert MARKER in result.stdout, (result.stdout[-2000:], result.stderr[-2000:])
                print('PASS DSH headless routes a request through a mock Relay provider')
                print(f"     requests={len(requests)} tools={main['tool_count']} max_name={main['max_tool_name']} stream={main['stream']} parallel={main['parallel_tool_calls']}")
            finally:
                server.shutdown()
                thread.join(3)

    # Second pass: use the real bridge implementation with a fake worker.
    from setup_global import ensure_vendor
    with tempfile.TemporaryDirectory(prefix='mt-dsh-bridge-') as tmp:
        root = Path(tmp)
        runtime = root / 'runtime'
        runtime.mkdir()
        ensure_vendor(runtime)
        shutil.copyfile(Path(__file__).parent / 'bridge.py', runtime / 'bridge.py')
        (runtime / 'local.key').write_text('test-relay-key', encoding='ascii')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        headers = {'Authorization': 'Bearer test-relay-key', 'Content-Type': 'application/json'}

        def req(path, body=None, timeout=30):
            request = urllib.request.Request(
                base + path,
                None if body is None else json.dumps(body).encode('utf-8'),
                headers,
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)

        bridge = subprocess.Popen(
            [sys.executable, str(runtime / 'bridge.py'), 'serve'],
            env={**os.environ, 'MT_BRIDGE_PORT': str(port)},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        stop = threading.Event()
        jobs = []

        def worker():
            while not stop.is_set():
                try:
                    job = req('/claim', {})
                    if job.get('status') == 'job':
                        jobs.append(job)
                        req('/finish', {
                            'id': job['id'],
                            'result': MARKER,
                            'usage': {'prompt_tokens': 10, 'completion_tokens': 2, 'total_tokens': 12},
                        })
                except Exception:
                    if stop.is_set():
                        return
                    time.sleep(0.1)
                else:
                    if job.get('status') != 'job':
                        time.sleep(0.05)

        worker_thread = threading.Thread(target=worker, daemon=True)
        worker_thread.start()
        try:
            for _ in range(50):
                try:
                    models = req('/v1/models', timeout=2)
                    if models.get('data'):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise AssertionError('real bridge did not start')
            dsh_home = root / 'dsh-home'
            dsh_home.mkdir()
            project = root / 'project'
            project.mkdir()
            (project / '.git').mkdir()
            patch = root / 'dsh-bridge-patch.yml'
            patch.write_text(f"""- id: llm-pi-ai
  name: "@deepseek-ai/dsh-llm-pi-ai"
  config:
    providers:
      relay-real:
        displayName: Relay Real
        apiKeyEnv: TEST_RELAY_KEY
        api: openai-completions
        baseURL: {base}/v1
        models:
          - id: deepseek-v4.1-flash
            name: Test DeepSeek
            contextWindow: 512000
            maxTokens: 8192
            input:
              - text
            reasoningEfforts: false
- id: agent-default-model
  name: "@deepseek-ai/dsh-agent-default-model"
  config:
    provider: relay-real
    model: deepseek-v4.1-flash
""", encoding='utf-8')
            env = {
                **os.environ,
                'DSH_HOME': str(dsh_home),
                'TEST_RELAY_KEY': 'test-relay-key',
                'DSH_TELEMETRY_MODE': 'DISABLED',
            }
            command = [
                dsh, '--profile', 'headless', '--patch', str(patch), '--json',
                '--permission-mode', 'read-only',
                f'Reply with only {MARKER} and do not use tools.',
            ]
            if os.name == 'nt':
                command = subprocess.list2cmdline(command)
                shell = True
            else:
                shell = False
            result = subprocess.run(command, shell=shell, cwd=project, env=env, capture_output=True,
                                    text=True, encoding='utf-8', timeout=90)
            assert result.returncode == 0, (result.returncode, result.stdout[-2000:], result.stderr[-2000:])
            assert MARKER in result.stdout, (result.stdout[-2000:], result.stderr[-2000:])
            assert jobs, 'DSH did not reach the real bridge worker'
            main_job = max(jobs, key=lambda item: len(item.get('tools') or []))
            assert main_job['model'] == 'deepseek-v4.1-flash', main_job
            tools = main_job.get('tools') or []
            assert len(tools) <= 128, len(tools)
            names = [
                (tool.get('function') if isinstance(tool.get('function'), dict) else tool).get('name', '')
                for tool in tools if isinstance(tool, dict)
            ]
            assert all(TOOL_NAME.fullmatch(name) for name in names), names
            print('PASS DSH headless talks to the real relay bridge with a fake worker')
            print(f"     bridge jobs={len(jobs)} tools={len(tools)} stream={main_job.get('stream')} parallel={main_job.get('parallelToolCalls')}")
        finally:
            stop.set()
            bridge.terminate()
            try:
                bridge.wait(timeout=5)
            except subprocess.TimeoutExpired:
                bridge.kill()
    return 0


if __name__ == '__main__':
    sys.exit(main())
