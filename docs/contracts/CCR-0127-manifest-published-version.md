# CCR-0127 · `Manifest.published_version` (BE-27, producer BE-08)

**Status:** proposed · **Module:** BE-27 · **Affected:** BE-08 (`parse.manifests`), BE-27 (`system.link`)

## Motivation

SYS-002 ("Versionsdrift einer gemeinsamen Abhängigkeit") compares the version a repo *publishes* with the versions
other repos *declare*. `ManifestIndex` only carries `published_name`; in a system analysis there is no checkout, so
BE-27 cannot read the version itself. In `fullstack-*` the backend publishes `@petshop/shared-model` 2.0.0 and the
frontend declares 1.4.0 – undetectable today.

## Change

```diff
 class Manifest(Model):
     path: NonEmptyStr
     ecosystem: Ecosystem
     published_name: str | None = None
+    published_version: str | None = None
+    """Version of the published package (``version`` in package.json/pom.xml/pyproject/Cargo.toml) if literal."""
     declared: tuple[DeclaredDependency, ...] = ()
```

## Migration

Optional field, default `None`: old artifacts stay valid. BE-08 fills it in `parse.manifests`; fixtures may add it.
Until then BE-27 reads it through a local adapter (`getattr(manifest, "published_version", None)` in
`app/steps/system/link.py`) and detects drift only between consumers that declare different versions.
