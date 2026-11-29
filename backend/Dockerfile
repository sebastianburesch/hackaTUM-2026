# RepoScope backend images (Abschnitt 19.2): targets `api` and `worker`.
# syntax=docker/dockerfile:1.7
# Build context: repository root.

ARG PYTHON_IMAGE=python:3.12-slim-bookworm
ARG UV_VERSION=0.11.24

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

# ---------------------------------------------------------------------------------------------------------------
# base: Python runtime, git, locked dependencies, app code, git hardening, tool registry helper
# ---------------------------------------------------------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS base
ENV PYTHONHASHSEED=0 \
    TZ=UTC \
    LC_ALL=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    DATA_DIR=/data \
    GIT_HARDENING_DIR=/opt/reposcope \
    TOOL_REGISTRY=/opt/tools/registry.json \
    TOOL_SCRATCH_DIR=/tmp/reposcope-tools

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates tzdata curl \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 10001 reposcope \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin reposcope

COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app

# Dependencies first (layer cache), then the project.
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
RUN uv sync --frozen --no-dev
# Design tokens: the exports (PPTX, PDF/HTML report) take colours, fonts and sizes from the same source as the UI.
COPY packages/design-tokens/tokens.json /app/design-tokens/tokens.json

# Tool registry helper and the backbone tool (git). Git hardening is written once at build time so the worker can
# run with a read-only root filesystem; volumes are created with the right owner (UID 10001).
COPY backend/docker/register-tool.py /usr/local/bin/register-tool
RUN chmod 0755 /usr/local/bin/register-tool \
 && register-tool git /usr/bin/git "$(git --version | cut -d' ' -f3)" \
 && python -c "from pathlib import Path; from app.adapters.git.hardening import install_hardening; install_hardening(Path('/opt/reposcope'))" \
 && mkdir -p /data/artifacts /data/repo-cache /data/workspaces \
 && chown -R 10001:10001 /data

# ---------------------------------------------------------------------------------------------------------------
# api: base without analysis tools (git suffices for the snippet fallback)
# ---------------------------------------------------------------------------------------------------------------
FROM base AS api
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

# ---------------------------------------------------------------------------------------------------------------
# worker: base plus the analysis tools of all modules (fragments in fixed order, each pinned with SHA256)
# ---------------------------------------------------------------------------------------------------------------
FROM base AS worker
USER root

# --- be-01.dockerfile-fragment ---
# BE-01 · Repository & Historie – tool installation for the worker image (Abschnitt 19.2). Owned by BE-01.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-02.dockerfile-fragment ---
# SCC artifacts and hashes: https://github.com/boyter/scc/releases/tag/v3.5.0
ARG TARGETARCH
ARG SCC_VERSION=3.5.0
ARG SCC_AMD64_SHA256=6c31f4d0cf3b7a8c5ca910fa4e451949434798f6541ec5dea4b83f4973e13772
ARG SCC_ARM64_SHA256=64446b1ca954aa1ac34984bbb4f098f46e6c69c84d64a7d096275ea6e50461eb
RUN case "${TARGETARCH}" in \
      amd64) scc_arch=x86_64; scc_sha=${SCC_AMD64_SHA256} ;; \
      arm64) scc_arch=arm64; scc_sha=${SCC_ARM64_SHA256} ;; \
      *) exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/scc.tar.gz "https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_${scc_arch}.tar.gz" \
 && echo "${scc_sha}  /tmp/scc.tar.gz" | sha256sum -c - \
 && mkdir -p /opt/tools/scc \
 && tar -xzf /tmp/scc.tar.gz -C /opt/tools/scc scc \
 && rm /tmp/scc.tar.gz \
 && register-tool scc /opt/tools/scc/scc "${SCC_VERSION}"

# Lizard and both runtime dependencies are pinned to PyPI wheel hashes.
ARG LIZARD_VERSION=1.19.0
ARG LIZARD_SHA256=47ce752610c567b9ce427ac2cb4662a0a7631f0791e5ebafdc3572874ea8004f
RUN uv venv --python /opt/venv/bin/python /opt/tools/lizard \
 && printf '%s\n' "lizard==${LIZARD_VERSION} --hash=sha256:${LIZARD_SHA256}" \
    "pathspec==1.1.1 --hash=sha256:a00ce642f577bf7f473932318056212bc4f8bfdf53128c78bbd5af0b9b20b189" \
    "pygments==2.21.0 --hash=sha256:2363c69b61c4a97c838da3b130dcd6468f4848992b21a82f2a63ec34377137d9" \
    > /tmp/lizard-requirements.txt \
 && uv pip install --python /opt/tools/lizard/bin/python --only-binary :all: --require-hashes -r /tmp/lizard-requirements.txt \
 && rm /tmp/lizard-requirements.txt \
 && register-tool lizard /opt/tools/lizard/bin/lizard "${LIZARD_VERSION}"

# --- be-03.dockerfile-fragment ---
# The worker uses the Java grammar bundled in the hash-locked analysis extra.
RUN uv sync --frozen --no-dev --extra analysis

# --- be-04.dockerfile-fragment ---
# BE-04 · Sprache TypeScript/JavaScript – tool installation for the worker image (Abschnitt 19.2). Owned by BE-04.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-05.dockerfile-fragment ---
# BE-05 · Sprache Python – tool installation for the worker image (Abschnitt 19.2). Owned by BE-05.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-06.dockerfile-fragment ---
# BE-06 · Sprache Go – tool installation for the worker image (Abschnitt 19.2). Owned by BE-06.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-07.dockerfile-fragment ---
# BE-07 · Sprache Kotlin – tool installation for the worker image (Abschnitt 19.2). Owned by BE-07.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-08.dockerfile-fragment ---
# Release assets and hashes: https://github.com/anchore/syft/releases/tag/v1.46.0
ARG TARGETARCH
ARG SYFT_VERSION=1.46.0
ARG SYFT_AMD64_SHA256=d654f678b709eb53c393d38519d5ed7d2e57205529404018614cfefa0fb2b5ca
ARG SYFT_ARM64_SHA256=9fafef4db4f032ce81008d3a1529985d41ceb6ccdf2b388c9ce2f1ed7d32082e
RUN case "${TARGETARCH}" in \
      amd64) syft_sha=${SYFT_AMD64_SHA256} ;; \
      arm64) syft_sha=${SYFT_ARM64_SHA256} ;; \
      *) exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/syft.tar.gz "https://github.com/anchore/syft/releases/download/v${SYFT_VERSION}/syft_${SYFT_VERSION}_linux_${TARGETARCH}.tar.gz" \
 && echo "${syft_sha}  /tmp/syft.tar.gz" | sha256sum -c - \
 && mkdir -p /opt/tools/syft \
 && tar -xzf /tmp/syft.tar.gz -C /opt/tools/syft syft \
 && rm /tmp/syft.tar.gz \
 && register-tool syft /opt/tools/syft/syft "${SYFT_VERSION}" --version-args version

# --- be-09.dockerfile-fragment ---
# BE-09 · Modell & Module – tool installation for the worker image (Abschnitt 19.2). Owned by BE-09.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-10.dockerfile-fragment ---
# BE-10 · Architektur – tool installation for the worker image (Abschnitt 19.2). Owned by BE-10.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-11.dockerfile-fragment ---
# BE-11 · Struktur – tool installation for the worker image (Abschnitt 19.2). Owned by BE-11.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-12.dockerfile-fragment ---
# BE-12 · Design – tool installation for the worker image (Abschnitt 19.2). Owned by BE-12.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-13.dockerfile-fragment ---
# Binary and hashes: https://github.com/kucherenko/jscpd/releases/tag/v5.4.3
ARG TARGETARCH
ARG JSCPD_VERSION=5.4.3
ARG JSCPD_AMD64_SHA256=291452d6005e3fa17b531552bf76f87ff85bc4ae31533e0c17a7997f84079868
ARG JSCPD_ARM64_SHA256=f363875348817f8e999ca090266b1265ba29322d6b5d1f6280aa0d136ab1ca9e
RUN case "${TARGETARCH}" in \
      amd64) jscpd_arch=x64; jscpd_sha=${JSCPD_AMD64_SHA256} ;; \
      arm64) jscpd_arch=arm64; jscpd_sha=${JSCPD_ARM64_SHA256} ;; \
      *) exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/jscpd.tar.gz "https://github.com/kucherenko/jscpd/releases/download/v${JSCPD_VERSION}/jscpd-linux-${jscpd_arch}-musl.tar.gz" \
 && echo "${jscpd_sha}  /tmp/jscpd.tar.gz" | sha256sum -c - \
 && mkdir -p /opt/tools/jscpd \
 && tar -xzf /tmp/jscpd.tar.gz -C /opt/tools/jscpd jscpd \
 && rm /tmp/jscpd.tar.gz \
 && register-tool jscpd /opt/tools/jscpd/jscpd "${JSCPD_VERSION}"

# --- be-14.dockerfile-fragment ---
# BE-14 · Evolution – tool installation for the worker image (Abschnitt 19.2). Owned by BE-14.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-15.dockerfile-fragment ---
# BE-15 · Wissen & Team – tool installation for the worker image (Abschnitt 19.2). Owned by BE-15.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-16.dockerfile-fragment ---
# BE-16 · Qualität & Pflege – linters for the worker image (Abschnitt 19.2). Owned by BE-16.
# Every artefact is pinned with SHA256 (digests checked against the GitHub release API, 2026-11-28).
# ESLint is deliberately not installed (it would need the repository's node_modules). ast-grep is not needed:
# analyze.curated_rules matches in pure Python.
ARG TARGETARCH

# ruff – https://github.com/astral-sh/ruff/releases/tag/0.17.4
ARG RUFF_VERSION=0.17.4
ARG RUFF_AMD64_SHA256=d1d6ec9ce1ce0c01e23532a157a677077ba1f82f7cd2cde6f0bd75e65f85df93
ARG RUFF_ARM64_SHA256=71491cf93242d1bde15dcc628fd105f27c54738bef6b94050b9363ba6795f97e
RUN case "${TARGETARCH}" in \
      amd64) arch=x86_64; sha=${RUFF_AMD64_SHA256} ;; \
      arm64) arch=aarch64; sha=${RUFF_ARM64_SHA256} ;; \
      *) exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/ruff.tar.gz "https://github.com/astral-sh/ruff/releases/download/${RUFF_VERSION}/ruff-${arch}-unknown-linux-musl.tar.gz" \
 && echo "${sha}  /tmp/ruff.tar.gz" | sha256sum -c - \
 && mkdir -p /opt/tools/ruff \
 && tar -xzf /tmp/ruff.tar.gz -C /opt/tools/ruff --strip-components=1 "ruff-${arch}-unknown-linux-musl/ruff" \
 && rm /tmp/ruff.tar.gz \
 && register-tool ruff /opt/tools/ruff/ruff "${RUFF_VERSION}"

# Biome – https://github.com/biomejs/biome/releases/tag/%40biomejs%2Fbiome%402.6.6
ARG BIOME_VERSION=2.6.6
ARG BIOME_AMD64_SHA256=1991e0812aa489da7577fa51a96ef8d52eebd3be21a958cb9fecacfeed16e51d
ARG BIOME_ARM64_SHA256=53378861c96a525c86571f9cbe66489c3561e861c6becf5ea21ad114c70a80e7
RUN case "${TARGETARCH}" in \
      amd64) arch=x64; sha=${BIOME_AMD64_SHA256} ;; \
      arm64) arch=arm64; sha=${BIOME_ARM64_SHA256} ;; \
      *) exit 1 ;; \
    esac \
 && mkdir -p /opt/tools/biome \
 && curl -fsSL -o /opt/tools/biome/biome "https://github.com/biomejs/biome/releases/download/%40biomejs%2Fbiome%40${BIOME_VERSION}/biome-linux-${arch}-musl" \
 && echo "${sha}  /opt/tools/biome/biome" | sha256sum -c - \
 && chmod 0755 /opt/tools/biome/biome \
 && register-tool biome /opt/tools/biome/biome "${BIOME_VERSION}"

# ShellCheck – https://github.com/koalaman/shellcheck/releases/tag/v0.11.0
ARG SHELLCHECK_VERSION=0.11.0
ARG SHELLCHECK_AMD64_SHA256=b7af85e41cc99489dcc21d66c6d5f3685138f06d34651e6d34b42ec6d54fe6f6
ARG SHELLCHECK_ARM64_SHA256=68a8133197a50beb8803f8d42f9908d1af1c5540d4bb05fdfca8c1fa47decefc
RUN case "${TARGETARCH}" in \
      amd64) arch=x86_64; sha=${SHELLCHECK_AMD64_SHA256} ;; \
      arm64) arch=aarch64; sha=${SHELLCHECK_ARM64_SHA256} ;; \
      *) exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/shellcheck.tar.gz "https://github.com/koalaman/shellcheck/releases/download/v${SHELLCHECK_VERSION}/shellcheck-v${SHELLCHECK_VERSION}.linux.${arch}.tar.gz" \
 && echo "${sha}  /tmp/shellcheck.tar.gz" | sha256sum -c - \
 && mkdir -p /opt/tools/shellcheck \
 && tar -xzf /tmp/shellcheck.tar.gz -C /opt/tools/shellcheck --strip-components=1 "shellcheck-v${SHELLCHECK_VERSION}/shellcheck" \
 && rm /tmp/shellcheck.tar.gz \
 && register-tool shellcheck /opt/tools/shellcheck/shellcheck "${SHELLCHECK_VERSION}"

# hadolint – https://github.com/hadolint/hadolint/releases/tag/v2.15.1
ARG HADOLINT_VERSION=2.15.1
ARG HADOLINT_AMD64_SHA256=c7187db94eeeeca956519a6af171adc31453941a1e777961f6e680f697c8c507
ARG HADOLINT_ARM64_SHA256=f6198ef8090f404dbb771abfee086eb8c48ac177f30da7fd3510aca35b344b5d
RUN case "${TARGETARCH}" in \
      amd64) arch=x86_64; sha=${HADOLINT_AMD64_SHA256} ;; \
      arm64) arch=arm64; sha=${HADOLINT_ARM64_SHA256} ;; \
      *) exit 1 ;; \
    esac \
 && mkdir -p /opt/tools/hadolint \
 && curl -fsSL -o /opt/tools/hadolint/hadolint "https://github.com/hadolint/hadolint/releases/download/v${HADOLINT_VERSION}/hadolint-linux-${arch}" \
 && echo "${sha}  /opt/tools/hadolint/hadolint" | sha256sum -c - \
 && chmod 0755 /opt/tools/hadolint/hadolint \
 && register-tool hadolint /opt/tools/hadolint/hadolint "${HADOLINT_VERSION}"

# editorconfig-checker – https://github.com/editorconfig-checker/editorconfig-checker/releases/tag/v4.0.2
ARG EC_VERSION=4.0.2
ARG EC_AMD64_SHA256=44efaef3ed14c6ab52eb87481d78e5e5c204796dccf26e2f4598a61ba17f8003
ARG EC_ARM64_SHA256=abad76da8c9950fdc2a314bcd66969172aa823e9c595fa7e3a389a91e34d025e
RUN case "${TARGETARCH}" in \
      amd64) sha=${EC_AMD64_SHA256} ;; \
      arm64) sha=${EC_ARM64_SHA256} ;; \
      *) exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/ec.tar.gz "https://github.com/editorconfig-checker/editorconfig-checker/releases/download/v${EC_VERSION}/editorconfig-checker-linux-${TARGETARCH}.tar.gz" \
 && echo "${sha}  /tmp/ec.tar.gz" | sha256sum -c - \
 && mkdir -p /opt/tools/editorconfig-checker \
 && tar -xzf /tmp/ec.tar.gz -C /opt/tools/editorconfig-checker editorconfig-checker \
 && rm /tmp/ec.tar.gz \
 && register-tool editorconfig-checker /opt/tools/editorconfig-checker/editorconfig-checker "${EC_VERSION}" --version-args -version

# Java runtime for PMD and Checkstyle – Eclipse Temurin 21 JRE,
# https://github.com/adoptium/temurin21-binaries/releases/tag/jdk-21.0.9%2B10
ARG TEMURIN_VERSION=21.0.9_10
ARG TEMURIN_TAG=jdk-21.0.9%2B10
ARG TEMURIN_AMD64_SHA256=aeab55d064a1a27a3744b0880b9b414077b4ed2b1790817eea3df60aec946431
ARG TEMURIN_ARM64_SHA256=1d041073c65e834bdb4da732485a54ff829859dcd1549e7992f15bd73341be29
RUN case "${TARGETARCH}" in \
      amd64) arch=x64; sha=${TEMURIN_AMD64_SHA256} ;; \
      arm64) arch=aarch64; sha=${TEMURIN_ARM64_SHA256} ;; \
      *) exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/jre.tar.gz "https://github.com/adoptium/temurin21-binaries/releases/download/${TEMURIN_TAG}/OpenJDK21U-jre_${arch}_linux_hotspot_${TEMURIN_VERSION}.tar.gz" \
 && echo "${sha}  /tmp/jre.tar.gz" | sha256sum -c - \
 && mkdir -p /opt/tools/jre \
 && tar -xzf /tmp/jre.tar.gz -C /opt/tools/jre --strip-components=1 \
 && rm /tmp/jre.tar.gz

# PMD – https://github.com/pmd/pmd/releases/tag/pmd_releases%2F7.29.0 (started via the JRE, no shell wrapper)
ARG PMD_VERSION=7.29.0
ARG PMD_SHA256=d27177c185b837fa57f097e482d1253468aa035379c5eb2671fa0a279109b179
RUN curl -fsSL -o /tmp/pmd.zip "https://github.com/pmd/pmd/releases/download/pmd_releases%2F${PMD_VERSION}/pmd-dist-${PMD_VERSION}-bin.zip" \
 && echo "${PMD_SHA256}  /tmp/pmd.zip" | sha256sum -c - \
 && python -m zipfile -e /tmp/pmd.zip /tmp/pmd \
 && mkdir -p /opt/tools/pmd \
 && mv "/tmp/pmd/pmd-bin-${PMD_VERSION}/lib" /opt/tools/pmd/lib \
 && rm -rf /tmp/pmd /tmp/pmd.zip \
 && register-tool pmd /opt/tools/jre/bin/java "${PMD_VERSION}" \
      --prefix-args -XX:-UsePerfData -Xmx1g -cp "/opt/tools/pmd/lib/*" net.sourceforge.pmd.cli.PmdCli \
      --version-args --version

# Checkstyle – https://github.com/checkstyle/checkstyle/releases/tag/checkstyle-14.4.0
ARG CHECKSTYLE_VERSION=14.4.0
ARG CHECKSTYLE_SHA256=c0a521e54eabd1ece4ff7bd84cf231b012615745ed3aa4fb27ab0ca73097250c
RUN mkdir -p /opt/tools/checkstyle \
 && curl -fsSL -o /opt/tools/checkstyle/checkstyle-all.jar "https://github.com/checkstyle/checkstyle/releases/download/checkstyle-${CHECKSTYLE_VERSION}/checkstyle-${CHECKSTYLE_VERSION}-all.jar" \
 && echo "${CHECKSTYLE_SHA256}  /opt/tools/checkstyle/checkstyle-all.jar" | sha256sum -c - \
 && register-tool checkstyle /opt/tools/jre/bin/java "${CHECKSTYLE_VERSION}" \
      --prefix-args -XX:-UsePerfData -Xmx1g -jar /opt/tools/checkstyle/checkstyle-all.jar \
      --version-args --version

# --- be-17.dockerfile-fragment ---
# BE-17 · Tests – tool installation for the worker image (Abschnitt 19.2). Owned by BE-17.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-18.dockerfile-fragment ---
# BE-18 · Security – gitleaks, opengrep (+ pinned opengrep-rules pack), trivy. Owned by BE-18.
# Release assets and hashes (GitHub release asset digests, checked 2026-11-28):
#   https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1
#   https://github.com/opengrep/opengrep/releases/tag/v1.33.1
#   https://github.com/aquasecurity/trivy/releases/tag/v0.76.2
#   https://github.com/opengrep/opengrep-rules/tree/f1d2b562b414783763fd02a6ed2736eaed622efa
# osv-scanner is intentionally not installed: OSV data is fetched through the DataSnapshotPort (see docs/modules/be-18.md).
# The opengrep-rules pack is LGPL-2.1 with the "Commons Clause" (no selling) [VERIFIZIEREN: Lizenz vor kommerzieller
# Nutzung]; only the language rule folders used by analyze.security.sast are extracted (YAML rule files only).
ARG TARGETARCH
ARG GITLEAKS_VERSION=8.30.1
ARG GITLEAKS_AMD64_SHA256=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
ARG GITLEAKS_ARM64_SHA256=e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080
ARG OPENGREP_VERSION=1.33.1
ARG OPENGREP_AMD64_SHA256=46e8133cc490f9f50518061590ce2f6be5a08afaeda034471c0ceda4b3899808
ARG OPENGREP_ARM64_SHA256=d1433f63a90b8bc0b6ad4b498a13b372b856ce9a754a43484ba4920fe2d76dcf
ARG OPENGREP_RULES_COMMIT=f1d2b562b414783763fd02a6ed2736eaed622efa
ARG OPENGREP_RULES_SHA256=9a5f1cd5c625418cc1c776120123e2d4371df9bb66e099426b17c3488e13619d
ARG TRIVY_VERSION=0.76.2
ARG TRIVY_AMD64_SHA256=bc0fc726e017b8927a62b2d3531d7a84ee01769daf5c99ed866dced54089fdbf
ARG TRIVY_ARM64_SHA256=ab9d51f86e6a5fb936f605faff6b593ac51bc378fff4d3e8b9d58358b9c367c3
# opengrep writes a log, settings and a version cache below $HOME, which is read-only in the worker container.
ENV SEMGREP_LOG_FILE=/tmp/opengrep/semgrep.log \
    SEMGREP_SETTINGS_FILE=/tmp/opengrep/settings.yml \
    SEMGREP_VERSION_CACHE_PATH=/tmp/opengrep/version
RUN case "${TARGETARCH}" in \
      amd64) gl_arch=x64; gl_sha=${GITLEAKS_AMD64_SHA256}; og_arch=x86; og_sha=${OPENGREP_AMD64_SHA256}; tv_arch=64bit; tv_sha=${TRIVY_AMD64_SHA256} ;; \
      arm64) gl_arch=arm64; gl_sha=${GITLEAKS_ARM64_SHA256}; og_arch=aarch64; og_sha=${OPENGREP_ARM64_SHA256}; tv_arch=ARM64; tv_sha=${TRIVY_ARM64_SHA256} ;; \
      *) exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/gitleaks.tar.gz "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_${gl_arch}.tar.gz" \
 && echo "${gl_sha}  /tmp/gitleaks.tar.gz" | sha256sum -c - \
 && mkdir -p /opt/tools/gitleaks \
 && tar -xzf /tmp/gitleaks.tar.gz -C /opt/tools/gitleaks gitleaks \
 && rm /tmp/gitleaks.tar.gz \
 && register-tool gitleaks /opt/tools/gitleaks/gitleaks "${GITLEAKS_VERSION}" --version-args version \
 && mkdir -p /opt/tools/opengrep \
 && curl -fsSL -o /opt/tools/opengrep/opengrep "https://github.com/opengrep/opengrep/releases/download/v${OPENGREP_VERSION}/opengrep_manylinux_${og_arch}" \
 && echo "${og_sha}  /opt/tools/opengrep/opengrep" | sha256sum -c - \
 && chmod 0755 /opt/tools/opengrep/opengrep \
 && mkdir -p /home/reposcope && HOME=/home/reposcope /opt/tools/opengrep/opengrep --version \
 && chown -R 10001:10001 /home/reposcope \
 && register-tool opengrep /opt/tools/opengrep/opengrep "${OPENGREP_VERSION}" --version-args --version \
 && curl -fsSL -o /tmp/opengrep-rules.tar.gz "https://codeload.github.com/opengrep/opengrep-rules/tar.gz/${OPENGREP_RULES_COMMIT}" \
 && echo "${OPENGREP_RULES_SHA256}  /tmp/opengrep-rules.tar.gz" | sha256sum -c - \
 && mkdir -p /app/rules/security/opengrep-rules \
 && tar -xzf /tmp/opengrep-rules.tar.gz -C /app/rules/security/opengrep-rules --strip-components=1 --wildcards \
      --exclude='*.test.yaml' --exclude='*.fixed.*' \
      '*/LICENSE' '*/python/*.yaml' '*/java/*.yaml' '*/javascript/*.yaml' '*/typescript/*.yaml' '*/go/*.yaml' \
      '*/kotlin/*.yaml' '*/csharp/*.yaml' '*/php/*.yaml' '*/ruby/*.yaml' '*/scala/*.yaml' \
      '*/c/*.yaml' '*/swift/*.yaml' \
 && rm /tmp/opengrep-rules.tar.gz \
 && curl -fsSL -o /tmp/trivy.tar.gz "https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}/trivy_${TRIVY_VERSION}_Linux-${tv_arch}.tar.gz" \
 && echo "${tv_sha}  /tmp/trivy.tar.gz" | sha256sum -c - \
 && mkdir -p /opt/tools/trivy \
 && tar -xzf /tmp/trivy.tar.gz -C /opt/tools/trivy trivy \
 && rm /tmp/trivy.tar.gz \
 && register-tool trivy /opt/tools/trivy/trivy "${TRIVY_VERSION}" --version-args --version

# --- be-19.dockerfile-fragment ---
# BE-19 · Verträge & Datenfluss – tool installation for the worker image (Abschnitt 19.2). Owned by BE-19.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-20.dockerfile-fragment ---
# BE-20 · Visualisierung – tool installation for the worker image (Abschnitt 19.2). Owned by BE-20.
#
# Graphviz `dot` for deterministic layouts (`dot -Tjson`) and the PNG images of the module graph.
# Installed from the signed Debian bookworm repository (apt verifies the archive signatures), pinned to the exact
# package version. [VERIFIZIEREN] 2.42.2-7+deb12u1 = packages.debian.org/bookworm/graphviz (checked 2026-11-28).
ARG GRAPHVIZ_VERSION=2.42.2-7+deb12u1
RUN apt-get update \
 && apt-get install -y --no-install-recommends "graphviz=${GRAPHVIZ_VERSION}" \
 && rm -rf /var/lib/apt/lists/* \
 && register-tool dot /usr/bin/dot "${GRAPHVIZ_VERSION}" --version-args -V

# --- be-21.dockerfile-fragment ---
# BE-21 · Bewertung – tool installation for the worker image (Abschnitt 19.2). Owned by BE-21.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-22.dockerfile-fragment ---
# BE-22 · Simulation & Maßnahmen – tool installation for the worker image (Abschnitt 19.2). Owned by BE-22.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-23.dockerfile-fragment ---
# BE-23 · LLM-Schicht – tool installation for the worker image (Abschnitt 19.2). Owned by BE-23.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-24.dockerfile-fragment ---
# BE-24 · Explain & Report – tool installation for the worker image (Abschnitt 19.2). Owned by BE-24.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-25.dockerfile-fragment ---
# BE-25 · Timeline & Drift – tool installation for the worker image (Abschnitt 19.2). Owned by BE-25.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-26.dockerfile-fragment ---
# BE-26 · Vergleich – tool installation for the worker image (Abschnitt 19.2). Owned by BE-26.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- be-27.dockerfile-fragment ---
# BE-27 · System (Multi-Repo) – tool installation for the worker image (Abschnitt 19.2). Owned by BE-27.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- ex-01.dockerfile-fragment ---
# EX-01 · PowerPoint – tool installation for the worker image (Abschnitt 19.2). Owned by EX-01.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- ex-02.dockerfile-fragment ---
# EX-02 · SARIF – tool installation for the worker image (Abschnitt 19.2). Owned by EX-02.
#
# Rules: pin every tool with ARG <TOOL>_VERSION and ARG <TOOL>_SHA256, verify the checksum, install into
# /opt/tools/<tool>/ and register it:   RUN register-tool <name> <absolute-path> <version> [--version-args ...]
# <name> must be a value of app.ports.tools.ToolName. Afterwards run `make dockerfile` (CI checks it is current).
# Example:
#   ARG SCC_VERSION=3.4.0
#   ARG SCC_SHA256=<sha256 of the release archive>
#   RUN curl -fsSL -o /tmp/scc.tgz https://github.com/boyter/scc/releases/download/v${SCC_VERSION}/scc_Linux_x86_64.tar.gz \n#    && echo "${SCC_SHA256}  /tmp/scc.tgz" | sha256sum -c - \n#    && mkdir -p /opt/tools/scc && tar -xzf /tmp/scc.tgz -C /opt/tools/scc scc && rm /tmp/scc.tgz \n#    && register-tool scc /opt/tools/scc/scc ${SCC_VERSION}

# --- ex-03.dockerfile-fragment ---
# EX-03 · Qualitätsbericht – PDF runtime for the worker image (Abschnitt 19.2). Owned by EX-03.
#
# WeasyPrint is the declared, hash-locked `pdf` extra of backend/pyproject.toml (uv.lock: weasyprint 70.0). It is a
# Python library (no ToolRunner binary, hence no register-tool); it needs Pango/HarfBuzz from Debian bookworm, pinned
# to the bookworm versions (verified against sources.debian.org, 2026-11-28). Inter is the UI font of the frontend
# (design tokens), so the PDF report looks like the app; DejaVu provides the fallback fonts.
# The sync keeps the `analysis` extra of be-03 (uv sync is exact: listing only `pdf` would remove it).
ARG PANGO_VERSION=1.50.12+ds-1
ARG FONTS_DEJAVU_VERSION=2.37-6
ARG FONTS_INTER_VERSION=4.0~beta7+ds-1
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      "libpango-1.0-0=${PANGO_VERSION}" "libpangoft2-1.0-0=${PANGO_VERSION}" \
      "fonts-dejavu-core=${FONTS_DEJAVU_VERSION}" "fonts-inter=${FONTS_INTER_VERSION}" \
 && rm -rf /var/lib/apt/lists/* \
 && uv sync --frozen --no-dev --extra analysis --extra pdf \
 && python -c "import weasyprint; print('weasyprint', weasyprint.__version__)"

RUN chmod -R a+rX /opt/tools && python -c "from pathlib import Path; from app.adapters.tools.subprocess_runner import ToolRegistry; ToolRegistry.from_file(Path('/opt/tools/registry.json'))"
USER 10001:10001
CMD ["python", "-m", "app.worker"]
