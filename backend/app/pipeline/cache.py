"""Cache keys for the step cache and the blob cache (Abschnitt 12.5, 10)."""

import hashlib
from collections.abc import Mapping

from app.contracts.plugins import LanguagePlugin
from app.domain.canonical import canonical_json


def step_cache_key(
    *,
    step_id: str,
    step_version: str,
    params: Mapping[str, object],
    input_hashes: Mapping[str, str],
    tool_versions: Mapping[str, str],
    commit_sha: str,
    rules_version: str,
    plugin_fingerprint: str,
) -> str:
    """``sha256(step.id, step.version, params, input hashes, tool versions)`` plus the commit the step can read
    directly (workdir/git) and the rule/plugin versions it may depend on."""
    payload = {
        "step": step_id,
        "version": step_version,
        "params": dict(params),
        "inputs": dict(sorted(input_hashes.items())),
        "tools": dict(sorted(tool_versions.items())),
        "commit": commit_sha,
        "rules": rules_version,
        "plugins": plugin_fingerprint,
    }
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def blob_cache_key(plugin: LanguagePlugin, blob_id: str, variant: str) -> str:
    """``sha256(plugin_id|plugin_version|grammar_version|blob_id|params)`` (Abschnitt 10)."""
    text = f"{plugin.id}|{plugin.version}|{plugin.grammar_version}|{blob_id}|{variant}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
