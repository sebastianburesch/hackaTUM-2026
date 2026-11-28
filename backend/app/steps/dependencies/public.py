"""Registry lookup policy for package names already known to be public."""

from app.domain.models.dependencies import Ecosystem

SOURCES = {
    "npm": "registry-npm",
    "pypi": "registry-pypi",
    "maven": "registry-maven",
    "gradle": "registry-maven",
    "go": "registry-go",
}
PUBLIC_NAMES = {
    "npm": frozenset(
        {
            "angular",
            "axios",
            "express",
            "fastify",
            "lodash",
            "minimist",
            "next",
            "react",
            "react-dom",
            "rxjs",
            "svelte",
            "typescript",
            "vite",
            "vitest",
            "vue",
            "webpack",
            "zod",
        }
    ),
    "pypi": frozenset(
        {
            "alembic",
            "django",
            "fastapi",
            "flask",
            "httpx",
            "networkx",
            "numpy",
            "pandas",
            "pydantic",
            "pytest",
            "pyyaml",
            "requests",
            "ruff",
            "scipy",
            "sqlalchemy",
            "starlette",
            "uvicorn",
        }
    ),
    "maven": frozenset(
        {
            "com.fasterxml.jackson.core:jackson-core",
            "com.fasterxml.jackson.core:jackson-databind",
            "com.google.guava:guava",
            "junit:junit",
            "org.slf4j:slf4j-api",
        }
    ),
    "go": frozenset(
        {
            "github.com/gin-gonic/gin",
            "github.com/go-chi/chi",
            "github.com/go-chi/chi/v5",
            "github.com/gorilla/mux",
            "github.com/labstack/echo/v4",
            "github.com/nats-io/nats.go",
            "github.com/stretchr/testify",
        }
    ),
}
PUBLIC_PREFIXES: dict[str, tuple[str, ...]] = {
    "npm": ("@angular/", "@nestjs/", "@types/"),
    "maven": ("org.springframework:", "org.springframework.boot:", "org.junit.jupiter:", "org.apache."),
    "go": ("golang.org/x/",),
}


def is_public(ecosystem: Ecosystem, name: str, configured: frozenset[str]) -> bool:
    channel = "maven" if ecosystem == "gradle" else ecosystem
    return (
        f"{channel}:{name}" in configured
        or name in PUBLIC_NAMES.get(channel, ())
        or name.startswith(PUBLIC_PREFIXES.get(channel, ()))
    )
