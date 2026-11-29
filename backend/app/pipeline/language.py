"""Registry of language plugins (Abschnitt 13.2). The plugin with the highest tier wins; ties are broken by
plugin ID (determinism)."""

import hashlib
from collections.abc import Iterable

from app.contracts.plugins import BaseLanguagePlugin, LanguagePlugin
from app.domain.models.common import Tier


class LanguageRegistry:
    def __init__(self, plugins: Iterable[LanguagePlugin]) -> None:
        ordered = sorted(plugins, key=lambda p: (-p.tier.rank, p.id))
        ids = [p.id for p in ordered]
        if len(set(ids)) != len(ids):
            raise ValueError(f"duplicate language plugin ids: {sorted(ids)}")
        for plugin in ordered:
            if not isinstance(plugin, LanguagePlugin):
                raise TypeError(f"{plugin!r} does not implement the LanguagePlugin protocol")
            if plugin.tier is Tier.UNIVERSAL:
                raise ValueError(f"plugin {plugin.id}: tier universal needs no plugin")
        self._plugins = tuple(ordered)

    @property
    def plugins(self) -> tuple[LanguagePlugin, ...]:
        return self._plugins

    def best_for(self, path: str) -> LanguagePlugin | None:
        for plugin in self._plugins:
            if plugin.handles(path):
                return plugin
        return None

    def tier_for(self, path: str) -> Tier:
        plugin = self.best_for(path)
        return plugin.tier if plugin is not None else Tier.UNIVERSAL

    def get(self, plugin_id: str) -> LanguagePlugin:
        for plugin in self._plugins:
            if plugin.id == plugin_id:
                return plugin
        raise KeyError(plugin_id)

    def fingerprint(self) -> str:
        """Hash over (id, version, grammar_version) of all plugins – part of the config hash."""
        text = "|".join(f"{p.id}:{p.version}:{p.grammar_version}" for p in self._plugins)
        return hashlib.sha256(text.encode()).hexdigest()

    def versions(self) -> dict[str, str]:
        return {
            p.id: f"{p.version}+{p.grammar_version}" if p.grammar_version else p.version
            for p in self._plugins
        }

    @staticmethod
    def has_resolver(plugin: LanguagePlugin) -> bool:
        """``False`` if the plugin keeps the default no-op resolver of ``BaseLanguagePlugin``."""
        return type(plugin).resolver is not BaseLanguagePlugin.resolver
