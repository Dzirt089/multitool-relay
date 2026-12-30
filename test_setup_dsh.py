import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

src = Path(__file__).parent
sys.path.insert(0, str(src))

import setup_dsh  # noqa: E402

EXISTING_PATCH = """# user patch layer
- id: agent-default-model
  name: "@deepseek-ai/dsh-agent-default-model"
  config:
    provider: provod
    model: deepseek-v4.1-flash-1214
    reasoningEffort: max
- id: llm-pi-ai
  name: "@deepseek-ai/dsh-llm-pi-ai"
  config:
    providers:
      provod:
        displayName: ProvodAI
        apiKeyEnv: PROVOD_API_KEY
        api: openai-completions
        baseURL: https://api.provod.ai/v1
        models:
          - id: deepseek-v4.1-flash-1214
            name: DeepSeek V4.1 Flash 1214
            contextWindow: 1000000
            input:
              - text
              - image
            reasoningEfforts:
              max: max
- id: subagent
  name: "@deepseek-ai/dsh-subagent"
  config:
    maxActiveSubagents: 18
"""

ONLY_OTHER_BLOCK = """# user patch layer
- id: agent-default-model
  name: "@deepseek-ai/dsh-agent-default-model"
  config:
    provider: provod
    model: deepseek-v4.1-flash-1214
"""

CREDENTIALS = """version: 1

refs:
  PROVOD_API_KEY: sk-test-secret

records:
  client-connection/browser-session:
    kind: grant
    payload:
      version: 1
      secret: abc
"""


def test_patch_upsert_preserves_existing_provider():
    once = setup_dsh.upsert_provider(EXISTING_PATCH)
    assert '      provod:' in once
    assert 'displayName: ProvodAI' in once
    assert 'baseURL: https://api.provod.ai/v1' in once
    assert '# user patch layer' in once
    assert once.count('multitool-relay:') == 1
    assert '- id: deepseek-v4.1-flash' in once
    assert '- id: multitool-fast' in once and 'name: MultiTool Fast' in once
    assert 'maxTokens: 8192' in once and 'maxTokens: 32000' in once
    assert '- id: deepseek-v4-flash' not in once
    assert 'gigachat-4' not in once
    assert 'baseURL: http://127.0.0.1:37923/v1' in once
    assert 'X-MultiTool-Variant: max' in once
    assert "X-DSH-Native: '1'" in once
    assert 'apiKeyEnv: MULTITOOL_RELAY_KEY' in once
    assert 'reasoningEfforts: false' in once
    assert 'contextWindow: 512000' in once
    assert 'maxTokens: 8192' in once
    assert setup_dsh.provider_present(once)
    twice = setup_dsh.upsert_provider(once)
    assert twice == once, 'second upsert must be byte-identical'
    print('PASS patch upsert keeps existing providers and is idempotent')


def test_patch_creates_block_and_removes_cleanly():
    once = setup_dsh.upsert_provider(ONLY_OTHER_BLOCK)
    assert '- id: llm-pi-ai' in once
    assert 'multitool-relay:' in once
    assert 'provider: provod' in once
    assert setup_dsh.provider_present(once)
    removed = setup_dsh.remove_provider(once)
    assert 'multitool-relay:' not in removed
    assert 'llm-pi-ai' not in removed
    assert 'provider: provod' in removed
    assert removed == ONLY_OTHER_BLOCK, (removed, ONLY_OTHER_BLOCK)
    assert setup_dsh.remove_provider(ONLY_OTHER_BLOCK) == ONLY_OTHER_BLOCK
    print('PASS patch creation and clean removal')


def test_patch_handles_empty_providers_and_removal_keeps_other_provider():
    text = """- id: llm-pi-ai
  name: "@deepseek-ai/dsh-llm-pi-ai"
  config:
    providers: {}
"""
    once = setup_dsh.upsert_provider(text)
    assert 'providers: {}' not in once
    assert 'multitool-relay:' in once
    assert setup_dsh.provider_present(once)
    removed = setup_dsh.remove_provider(once)
    assert 'multitool-relay:' not in removed
    # The block existed only to hold our provider, so cleanup drops it entirely.
    assert 'llm-pi-ai' not in removed

    with_other = setup_dsh.upsert_provider(EXISTING_PATCH)
    removed = setup_dsh.remove_provider(with_other)
    assert 'multitool-relay:' not in removed
    assert '      provod:' in removed
    assert 'API_KEY: PROVOD_API_KEY' not in removed  # sanity: field is apiKeyEnv
    assert 'apiKeyEnv: PROVOD_API_KEY' in removed
    assert '- id: subagent' in removed
    assert removed.count('- id: llm-pi-ai') == 1
    print('PASS empty providers and partial removal')


def test_default_model_is_repaired_for_broken_relay_model():
    text = EXISTING_PATCH.replace(
        '    provider: provod\n    model: deepseek-v4.1-flash-1214\n    reasoningEffort: max\n',
        '    provider: multitool-relay\n    model: gigachat-4-moa\n',
    ) if 'agent-default-model' in EXISTING_PATCH else ''
    # EXISTING_PATCH has agent-default-model; construct a focused fixture.
    text = """- id: agent-default-model
  name: "@deepseek-ai/dsh-agent-default-model"
  config:
    provider: multitool-relay
    model: gigachat-4-moa
- id: llm-pi-ai
  name: "@deepseek-ai/dsh-llm-pi-ai"
  config:
    providers: {}
"""
    fixed = setup_dsh.upsert_default_model(setup_dsh.upsert_provider(text))
    assert 'model: deepseek-v4.1-flash' in fixed
    assert 'gigachat-4-moa' not in fixed
    assert setup_dsh.provider_present(fixed)
    fast_text = text.replace('gigachat-4-moa', 'multitool-fast')
    assert setup_dsh.upsert_default_model(setup_dsh.upsert_provider(fast_text)) == setup_dsh.upsert_provider(fast_text)
    # A different provider's default must not be touched.
    other = text.replace('provider: multitool-relay', 'provider: provod')
    assert setup_dsh.upsert_default_model(other) == other
    print('PASS default model is repaired when it pointed at an unavailable relay model')


def test_credentials_upsert_and_remove():
    key = 'relay_test_key-123'
    once = setup_dsh.upsert_credential(CREDENTIALS, key)
    assert 'PROVOD_API_KEY: sk-test-secret' in once
    assert 'records:' in once
    assert setup_dsh.credential_present(once, key)
    assert once.count('MULTITOOL_RELAY_KEY:') == 1
    assert key in once
    twice = setup_dsh.upsert_credential(once, key)
    assert twice == once
    changed = setup_dsh.upsert_credential(once, 'other_key')
    assert 'other_key' in changed and 'relay_test_key-123' not in changed
    removed = setup_dsh.remove_credential(changed)
    assert 'MULTITOOL_RELAY_KEY' not in removed
    assert 'PROVOD_API_KEY: sk-test-secret' in removed
    assert 'records:' in removed
    # A file that only contains our ref should disappear cleanly.
    empty = setup_dsh.upsert_credential('', key)
    assert 'version: 1' in empty and setup_dsh.credential_present(empty, key)
    assert setup_dsh.remove_credential(empty) == ''
    print('PASS credentials upsert, replace and removal')


def test_installer_dsh_target_and_uninstall():
    with tempfile.TemporaryDirectory(prefix='mt-dsh-install-') as d:
        home = Path(d)
        local = home / 'local'
        apps = local / 'Programs'
        multi_app = apps / 'MultiTool' / 'MultiTool.exe'
        dsh_app = apps / 'DeepSeek Harness' / 'DeepSeek Harness.exe'
        multi_app.parent.mkdir(parents=True)
        dsh_app.parent.mkdir(parents=True)
        multi_app.touch()
        dsh_app.touch()
        profile_dir = home / '.dsh' / 'profiles' / 'desktop'
        profile_dir.mkdir(parents=True)
        patch = profile_dir / 'cordis.patch.yml'
        patch.write_text(EXISTING_PATCH, encoding='utf-8')
        creds = home / '.dsh' / '.credentials.yaml'
        creds.write_text(CREDENTIALS, encoding='utf-8')
        multi_cfg = home / '.config' / 'gigatool' / 'opencode.json'
        multi_cfg.parent.mkdir(parents=True)
        multi_cfg.write_text(json.dumps({'plugin': ['existing-plugin']}), encoding='utf-8')
        opencode_cfg = home / '.config' / 'opencode' / 'opencode.json'
        env = {
            **os.environ,
            'USERPROFILE': d,
            'HOME': d,
            'LOCALAPPDATA': str(local),
            'XDG_CONFIG_HOME': str(home / '.config'),
        }
        # Keep a real dsh on PATH from bypassing the fake app; this test checks
        # filesystem-based detection for the installer prerequisites.
        def run(*args, ok=True):
            result = subprocess.run(
                [sys.executable, str(src / 'setup_global.py'), *args],
                env=env, capture_output=True, text=True, timeout=120,
            )
            assert (result.returncode == 0) == ok, (args, result.returncode, result.stdout, result.stderr)
            return result.stdout + result.stderr

        out = run('--target', 'dsh')
        assert 'Restart MultiTool' in out
        plugins = json.loads(multi_cfg.read_text(encoding='utf-8'))['plugin']
        assert 'existing-plugin' in plugins and len(plugins) == 2
        assert not opencode_cfg.exists(), 'DSH target must not touch OpenCode config'
        patch_text = patch.read_text(encoding='utf-8')
        assert setup_dsh.provider_present(patch_text)
        assert 'apiKeyEnv: PROVOD_API_KEY' in patch_text
        creds_text = creds.read_text(encoding='utf-8')
        local_key = (local / 'MultiToolOpenCodeBridgeGlobal' / 'local.key').read_text(encoding='ascii').strip()
        assert setup_dsh.credential_present(creds_text, local_key)
        assert 'PROVOD_API_KEY: sk-test-secret' in creds_text
        runtime = local / 'MultiToolOpenCodeBridgeGlobal'
        assert (runtime / 'enabled').is_file()
        # Repeat install is idempotent.
        patch_after = patch.read_bytes()
        creds_after = creds.read_bytes()
        run('--target', 'dsh')
        assert patch.read_bytes() == patch_after and creds.read_bytes() == creds_after
        # Rollback restores both user files and the MultiTool config.
        run('--rollback')
        assert patch.read_text(encoding='utf-8') == EXISTING_PATCH
        assert creds.read_text(encoding='utf-8') == CREDENTIALS
        assert json.loads(multi_cfg.read_text(encoding='utf-8')) == {'plugin': ['existing-plugin']}
        # Reinstall then uninstall removes only relay records and plugin.
        run('--target', 'dsh')
        run('--dsh', '--uninstall')
        assert not setup_dsh.provider_present(patch.read_text(encoding='utf-8'))
        assert 'apiKeyEnv: PROVOD_API_KEY' in patch.read_text(encoding='utf-8')
        assert 'MULTITOOL_RELAY_KEY' not in creds.read_text(encoding='utf-8')
        assert 'PROVOD_API_KEY: sk-test-secret' in creds.read_text(encoding='utf-8')
        assert json.loads(multi_cfg.read_text(encoding='utf-8')) == {'plugin': ['existing-plugin']}
        print('PASS installer DSH target, idempotency, rollback and uninstall')


if __name__ == '__main__':
    test_patch_upsert_preserves_existing_provider()
    test_patch_creates_block_and_removes_cleanly()
    test_patch_handles_empty_providers_and_removal_keeps_other_provider()
    test_default_model_is_repaired_for_broken_relay_model()
    test_credentials_upsert_and_remove()
    test_installer_dsh_target_and_uninstall()
