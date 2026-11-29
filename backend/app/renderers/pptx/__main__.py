"""``make pptx-template``: ``uv run python -m app.renderers.pptx [path/to/pptx-theme.json]``."""

import sys

from app.renderers.pptx.template import main

raise SystemExit(main(sys.argv[1:]))
