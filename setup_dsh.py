"""DeepSeek Harness (DSH) configuration helpers for MultiTool Relay.

The relay already exposes an OpenAI-compatible endpoint. DSH can consume it
through a hand-declared ``llm-pi-ai`` provider. These helpers edit the two
small files that provider needs without requiring PyYAML, while preserving the
rest of the user's configuration.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

PROVIDER_ID = "multitool-relay"
CREDENTIAL_REF = "MULTITOOL_RELAY_KEY"
RELAY_BASE_URL = "http://127.0.0.1:37923/v1"
DEFAULT_PROFILE = "desktop"

# Models exposed by the current MultiTool Desktop catalog.
# The relay API may expose other IDs, but DSH should not offer a model that
# the installed MultiTool build cannot complete (e.g. GigaChat provider 404).
# (id, display name, context window, max output tokens)
MODELS = (
    ("deepseek-v4.1-flash", "MultiTool DeepSeek V4.1 Flash", 512000, 8192),
    ("multitool-fast", "MultiTool Fast", 512000, 32000),
)

_PROFILE_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_LLM_ID_RE = re.compile(r'^-\s+id:\s*["\']?llm-pi-ai["\']?\s*(?:#.*)?$')
_PROVIDER_KEY_RE = re.compile(r'^(\s*)' + re.escape(PROVIDER_ID) + r'\s*:\s*(?:#.*)?$')
_REF_NAME = re.compile(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$')


def dsh_home() -> Path:
    return Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))


def profile_patch_path(profile: str = DEFAULT_PROFILE) -> Path:
    if not isinstance(profile, str) or not _PROFILE_RE.fullmatch(profile):
        raise ValueError(f"Invalid DSH profile name: {profile!r}")
    return dsh_home() / "profiles" / profile / "cordis.patch.yml"


def credentials_path() -> Path:
    return dsh_home() / ".credentials.yaml"


def dsh_installed() -> bool:
    if shutil.which("dsh"):
        return True
    local = os.environ.get("LOCALAPPDATA")
    if local:
        exe = Path(local) / "Programs" / "DeepSeek Harness" / "DeepSeek Harness.exe"
        if exe.is_file():
            return True
    return (dsh_home() / "profiles").is_dir()


def _decode_parts(text: str):
    eol = "\r\n" if "\r\n" in text else "\n"
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    trailing = normalized.endswith("\n")
    lines = normalized.split("\n")
    if trailing:
        lines.pop()
    if normalized == "":
        lines = []
    return lines, eol, trailing


def _render(lines, eol: str, trailing: bool) -> str:
    if not lines:
        return ""
    result = eol.join(lines)
    if trailing:
        result += eol
    return result


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_blank_or_comment(line: str) -> bool:
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


def _find_block(lines, block_id: str):
    pattern = re.compile(r'^-\s+id:\s*["\']?' + re.escape(block_id) + r'["\']?\s*(?:#.*)?$')
    for start, line in enumerate(lines):
        if not pattern.match(line):
            continue
        end = len(lines)
        for index in range(start + 1, len(lines)):
            current = lines[index]
            if not current:
                continue
            if not current[0].isspace():
                end = index
                break
        return start, end
    return None


def _find_child(lines, start: int, end: int, pattern: re.Pattern):
    for index in range(start + 1, end):
        match = pattern.match(lines[index])
        if match:
            return index, match
        current = lines[index]
        if not _is_blank_or_comment(current) and _indent(current) == 0:
            break
    return None


def _block_child_end(lines, start: int, end: int, parent_indent: int) -> int:
    """End of a block whose children are indented deeper than parent_indent."""
    for index in range(start + 1, end):
        current = lines[index]
        if _is_blank_or_comment(current):
            continue
        if _indent(current) <= parent_indent:
            return index
    return end


def _provider_entry(lines, block_start: int, block_end: int):
    """Locate llm-pi-ai -> config -> providers and our provider entry."""
    config_pattern = re.compile(r'^(\s*)config:\s*(.*?)\s*$')
    found = _find_child(lines, block_start, block_end, config_pattern)
    if not found:
        return None
    config_idx, match = found
    config_indent = len(match.group(1))
    config_value = match.group(2)
    if config_value and not config_value.startswith("#") and config_value != "{}":
        raise ValueError("Inline llm-pi-ai config is not supported for automatic editing.")

    providers_pattern = re.compile(r'^(\s*)providers:\s*(.*?)\s*$')
    found = _find_child(lines, config_idx, block_end, providers_pattern)
    if not found:
        return None
    providers_idx, match = found
    providers_indent = len(match.group(1))
    providers_value = match.group(2)
    if providers_value and not providers_value.startswith("#") and providers_value != "{}":
        raise ValueError("Inline providers mapping is not supported for automatic editing.")

    region_end = _block_child_end(lines, providers_idx, block_end, providers_indent)
    key_idx = None
    key_indent = None
    for index in range(providers_idx + 1, region_end):
        key_match = _PROVIDER_KEY_RE.match(lines[index])
        if key_match:
            key_idx = index
            key_indent = len(key_match.group(1))
            break
    return {
        "config_idx": config_idx,
        "config_indent": config_indent,
        "config_value": config_value,
        "providers_idx": providers_idx,
        "providers_indent": providers_indent,
        "providers_value": providers_value,
        "region_end": region_end,
        "key_idx": key_idx,
        "key_indent": key_indent,
    }


def provider_present(text: str) -> bool:
    try:
        lines, _, _ = _decode_parts(text)
        block = _find_block(lines, "llm-pi-ai")
        if not block:
            return False
        info = _provider_entry(lines, *block)
        return bool(info and info["key_idx"] is not None)
    except ValueError:
        return False


def _provider_lines(indent: int, base_url: str):
    p = " " * indent
    field = " " * (indent + 2)
    item = " " * (indent + 4)
    model_field = " " * (indent + 6)
    lines = [
        f"{p}{PROVIDER_ID}:",
        f"{field}displayName: MultiTool Relay",
        f"{field}apiKeyEnv: {CREDENTIAL_REF}",
        f"{field}api: openai-completions",
        f"{field}baseURL: {base_url}",
        f"{field}headers:",
        f"{field}  X-MultiTool-Variant: max",
        f"{field}  X-DSH-Native: '1'",
        f"{field}models:",
    ]
    for model_id, name, context, max_tokens in MODELS:
        lines.extend([
            f"{item}- id: {model_id}",
            f"{model_field}name: {name}",
            f"{model_field}contextWindow: {context}",
            f"{model_field}maxTokens: {max_tokens}",
            f"{model_field}input:",
            f"{model_field}  - text",
            f"{model_field}  - image",
            f"{model_field}reasoningEfforts: false",
        ])
    return lines


def upsert_provider(text: str, base_url: str = RELAY_BASE_URL) -> str:
    lines, eol, trailing = _decode_parts(text)
    original_prefix = text.startswith("\ufeff")
    block = _find_block(lines, "llm-pi-ai")
    created_from_empty = not lines
    if not block:
        if lines and lines[-1] != "":
            # Keep existing content intact; the YAML sequence continues on the next line.
            pass
        block_lines = [
            "- id: llm-pi-ai",
            '  name: "@deepseek-ai/dsh-llm-pi-ai"',
            "  config:",
            "    providers:",
            *_provider_lines(6, base_url),
        ]
        if lines and lines[-1] == "":
            lines.pop()
        lines.extend(block_lines)
        return ("\ufeff" if original_prefix else "") + _render(lines, eol, trailing or created_from_empty or True)

    block_start, block_end = block
    try:
        info = _provider_entry(lines, block_start, block_end)
    except ValueError:
        raise
    if info is None:
        # Add config/providers under the existing llm-pi-ai block.
        fields = []
        name_line = None
        for index in range(block_start + 1, block_end):
            if re.match(r'^\s+name\s*:', lines[index]):
                name_line = lines[index]
                break
        fields_indent = _indent(name_line) if name_line is not None else 2
        insert_at = block_end
        while insert_at > block_start + 1 and lines[insert_at - 1].strip() == "":
            insert_at -= 1
        new_lines = [
            " " * fields_indent + "config:",
            " " * (fields_indent + 2) + "providers:",
            *_provider_lines(fields_indent + 4, base_url),
        ]
        lines[insert_at:insert_at] = new_lines
        return ("\ufeff" if original_prefix else "") + _render(lines, eol, trailing or created_from_empty)

    config_idx = info["config_idx"]
    config_indent = info["config_indent"]
    providers_idx = info["providers_idx"]
    providers_indent = info["providers_indent"]
    region_end = info["region_end"]

    if info["providers_value"] == "{}":
        lines[providers_idx] = " " * providers_indent + "providers:"
    elif info["providers_value"].startswith("#"):
        pass

    # Recompute after a possible providers: {} replacement.
    info = _provider_entry(lines, block_start, block_end)
    providers_idx = info["providers_idx"]
    providers_indent = info["providers_indent"]
    region_end = info["region_end"]
    provider_block = _provider_lines(providers_indent + 2, base_url)

    if info["key_idx"] is not None:
        key_idx = info["key_idx"]
        key_indent = info["key_indent"]
        key_end = key_idx + 1
        while key_end < region_end:
            current = lines[key_end]
            if not _is_blank_or_comment(current) and _indent(current) <= key_indent:
                break
            key_end += 1
        # Remove our old entry, preserving surrounding user formatting.
        del lines[key_idx:key_end]
        lines[key_idx:key_idx] = _provider_lines(key_indent, base_url)
        return ("\ufeff" if original_prefix else "") + _render(lines, eol, trailing or created_from_empty)

    # Determine indentation used by existing provider entries.
    entry_indent = providers_indent + 2
    for index in range(providers_idx + 1, region_end):
        current = lines[index]
        if _is_blank_or_comment(current):
            continue
        entry_indent = _indent(current)
        break
    insert_at = providers_idx + 1
    for index in range(providers_idx + 1, region_end):
        if not _is_blank_or_comment(lines[index]):
            insert_at = index + 1
    lines[insert_at:insert_at] = _provider_lines(entry_indent, base_url)
    return ("\ufeff" if original_prefix else "") + _render(lines, eol, trailing or created_from_empty)


def remove_provider(text: str) -> str:
    lines, eol, trailing = _decode_parts(text)
    block = _find_block(lines, "llm-pi-ai")
    if not block:
        return text
    block_start, block_end = block
    try:
        info = _provider_entry(lines, block_start, block_end)
    except ValueError:
        return text
    if info is None or info["key_idx"] is None:
        return text
    key_idx = info["key_idx"]
    key_indent = info["key_indent"]
    region_end = info["region_end"]
    key_end = key_idx + 1
    while key_end < region_end:
        current = lines[key_end]
        if not _is_blank_or_comment(current) and _indent(current) <= key_indent:
            break
        key_end += 1
    del lines[key_idx:key_end]

    # Recompute. If no provider entries remain, remove the providers map line too.
    info2 = _provider_entry(lines, block_start, block_end - (key_end - key_idx))
    if info2 is not None:
        remaining = False
        for index in range(info2["providers_idx"] + 1, info2["region_end"]):
            current = lines[index]
            if not _is_blank_or_comment(current) and _indent(current) > info2["providers_indent"]:
                remaining = True
                break
        if not remaining:
            p_idx = info2["providers_idx"]
            p_end = info2["region_end"]
            del lines[p_idx:p_end]
            # Recompute block end and see whether config still has children.
            block2 = _find_block(lines, "llm-pi-ai")
            if block2:
                b_start, b_end = block2
                c_idx = info2["config_idx"]
                if c_idx < len(lines):
                    c_indent = info2["config_indent"]
                    c_end = c_idx + 1
                    while c_end < b_end:
                        current = lines[c_end]
                        if not _is_blank_or_comment(current) and _indent(current) <= c_indent:
                            break
                        c_end += 1
                    has_child = any(
                        not _is_blank_or_comment(lines[i]) and _indent(lines[i]) > c_indent
                        for i in range(c_idx + 1, c_end)
                    )
                    if not has_child:
                        # Drop config line and its block.
                        del lines[c_idx:c_end]
                        block3 = _find_block(lines, "llm-pi-ai")
                        if block3:
                            b_start, b_end = block3
                            # A block left with only id/name no longer configures
                            # anything; remove it so uninstall restores a clean file.
                            if not any(re.match(r'^\s*config\s*:', line) for line in lines[b_start + 1:b_end]):
                                del lines[b_start:b_end]
    return _render(lines, eol, trailing)


def upsert_default_model(text: str) -> str:
    """Keep a MultiTool Relay default model on an ID known to this installer."""
    lines, eol, trailing = _decode_parts(text)
    block = _find_block(lines, "agent-default-model")
    if not block:
        return text
    start, end = block
    provider = None
    provider_line = None
    model_line = None
    for index in range(start + 1, end):
        provider_match = re.match(r'^\s*provider:\s*(.*?)\s*$', lines[index])
        if provider_match and provider_line is None:
            provider_line = index
            provider = _unquote(provider_match.group(1))
        model_match = re.match(r'^\s*model:\s*(.*?)\s*$', lines[index])
        if model_match and model_line is None:
            model_line = index
    if provider != PROVIDER_ID or model_line is None:
        return text
    current = _unquote(re.match(r'^\s*model:\s*(.*?)\s*$', lines[model_line]).group(1))
    known = {item[0] for item in MODELS}
    if current in known:
        return text
    indent = " " * _indent(lines[model_line])
    lines[model_line] = f"{indent}model: {MODELS[0][0]}"
    return _render(lines, eol, trailing)


def _find_top_level(lines, name: str):
    pattern = re.compile(r'^' + re.escape(name) + r'\s*:\s*(.*?)\s*$')
    for index, line in enumerate(lines):
        match = pattern.match(line)
        if match:
            return index, match.group(1)
    return None


def _top_level_end(lines, start: int) -> int:
    for index in range(start + 1, len(lines)):
        current = lines[index]
        if not current:
            continue
        if not current[0].isspace():
            return index
    return len(lines)


def _quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _unquote(raw: str) -> str:
    value = raw.strip()
    if not value:
        return ""
    if value[0] == '"':
        try:
            return json.loads(value)
        except ValueError:
            return value.strip('"')
    if value[0] == "'":
        return value[1:-1].replace("''", "'") if value.endswith("'") else value[1:]
    # Strip a trailing YAML comment when present.
    return value.split(" #", 1)[0].strip()


def credential_present(text: str, key: str) -> bool:
    lines, _, _ = _decode_parts(text)
    found = _find_top_level(lines, "refs")
    if not found:
        return False
    refs_idx, _ = found
    end = _top_level_end(lines, refs_idx)
    for index in range(refs_idx + 1, end):
        match = _REF_NAME.match(lines[index])
        if match and match.group(1) == CREDENTIAL_REF:
            return _unquote(match.group(2)) == key
    return False


def upsert_credential(text: str, key: str) -> str:
    lines, eol, trailing = _decode_parts(text)
    original_prefix = text.startswith("\ufeff")
    created_from_empty = not lines
    found = _find_top_level(lines, "refs")
    if not found:
        if not lines:
            lines = ["version: 1", "", "refs:", f"  {CREDENTIAL_REF}: {_quote(key)}"]
            return ("\ufeff" if original_prefix else "") + _render(lines, eol, True)
        if _find_top_level(lines, "version") is None:
            lines[0:0] = ["version: 1", ""]
        if lines and lines[-1].strip() != "":
            lines.append("")
        lines.extend(["refs:", f"  {CREDENTIAL_REF}: {_quote(key)}"])
        return ("\ufeff" if original_prefix else "") + _render(lines, eol, trailing or True)

    refs_idx, value = found
    if value == "{}":
        lines[refs_idx] = "refs:"
    elif value and not value.startswith("#"):
        raise ValueError("Inline refs mapping is not supported for automatic editing.")
    end = _top_level_end(lines, refs_idx)
    entry_indent = 2
    for index in range(refs_idx + 1, end):
        current = lines[index]
        if _is_blank_or_comment(current):
            continue
        entry_indent = _indent(current)
        break
    for index in range(refs_idx + 1, end):
        match = _REF_NAME.match(lines[index])
        if match and match.group(1) == CREDENTIAL_REF:
            indent = " " * _indent(lines[index])
            lines[index] = f"{indent}{CREDENTIAL_REF}: {_quote(key)}"
            return ("\ufeff" if original_prefix else "") + _render(lines, eol, trailing or created_from_empty)
    insert_at = refs_idx + 1
    for index in range(refs_idx + 1, end):
        if lines[index].strip() != "":
            insert_at = index + 1
    lines.insert(insert_at, f"{' ' * entry_indent}{CREDENTIAL_REF}: {_quote(key)}")
    return ("\ufeff" if original_prefix else "") + _render(lines, eol, trailing or created_from_empty)


def remove_credential(text: str) -> str:
    lines, eol, trailing = _decode_parts(text)
    found = _find_top_level(lines, "refs")
    if not found:
        return text
    refs_idx, _ = found
    end = _top_level_end(lines, refs_idx)
    removed = False
    for index in range(refs_idx + 1, end):
        match = _REF_NAME.match(lines[index])
        if match and match.group(1) == CREDENTIAL_REF:
            del lines[index]
            removed = True
            break
    if not removed:
        return text
    end = _top_level_end(lines, refs_idx)
    has_ref = any(
        not _is_blank_or_comment(lines[i]) and _indent(lines[i]) > 0
        for i in range(refs_idx + 1, end)
    )
    if not has_ref:
        # Remove the now-empty refs section and a separating blank line before it.
        start = refs_idx
        if start > 0 and lines[start - 1].strip() == "":
            start -= 1
        del lines[start:end]
    # If only version metadata remains, treat the file as absent so cleanup
    # restores a clean initial state.
    remainder = [line for line in lines if not _is_blank_or_comment(line)]
    if not remainder or all(re.match(r'^version\s*:', line) for line in remainder):
        return ""
    return _render(lines, eol, trailing)
