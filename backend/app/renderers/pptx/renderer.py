"""``PptxRenderer``: Report → repo/system deck, Comparison → comparison deck (Steckbrief EX-01)."""

import io
from datetime import UTC, datetime
from pathlib import Path

from app.contracts.plugins import RenderAssets, RenderResult, RenderType
from app.domain.models.common import PRODUCT_NAME
from app.domain.models.comparison import Comparison
from app.domain.models.report import Report
from app.renderers.pptx.compare_deck import ComparisonDeck
from app.renderers.pptx.context import DeckContext
from app.renderers.pptx.deck import RepoDeck, repo_label
from app.renderers.pptx.kit import Deck
from app.renderers.pptx.ooxml import normalize_package
from app.renderers.pptx.template import load_template
from app.renderers.pptx.texts import Texts
from app.renderers.pptx.theme import DeckTheme

MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
_FALLBACK_STAMP = datetime(2025, 1, 1, tzinfo=UTC)


class PptxRenderer:
    """Renders natively editable decks. Never touches the database; extra view models come via ``DeckContext``."""

    type: RenderType = "pptx"

    def __init__(self, context: DeckContext | None = None) -> None:
        self.context = context or DeckContext()

    def render(self, model: Report | Comparison, assets: RenderAssets, out: Path) -> RenderResult:
        theme = DeckTheme.from_mapping(assets.theme)
        locale = model.meta.locale if isinstance(model, Report) else assets.locale
        deck = Deck(load_template(theme), theme, Texts(locale))
        if isinstance(model, Report):
            RepoDeck(deck, model, self.context, assets.images).build()
            stamp = model.meta.head_date
            title = f"{model.meta.product_name} – {repo_label(model)}"
            name = "report.pptx"
        else:
            ComparisonDeck(deck, model, self.context).build()
            stamp = model.head.commit_date or _FALLBACK_STAMP
            title = f"{PRODUCT_NAME} – {deck.t('deck.compare_title')}"
            name = "comparison.pptx"
        stamp = stamp.astimezone(UTC)
        core = deck.prs.core_properties
        core.title = title
        core.author = PRODUCT_NAME
        core.last_modified_by = PRODUCT_NAME
        core.comments = "Generated deterministically; all charts are native and editable."
        core.revision = 1
        core.created = stamp.replace(tzinfo=None)
        core.modified = stamp.replace(tzinfo=None)
        buffer = io.BytesIO()
        deck.prs.save(buffer)
        data = normalize_package(buffer.getvalue(), stamp)
        out.mkdir(parents=True, exist_ok=True)
        path = out / name
        path.write_bytes(data)
        return RenderResult(path=path, media_type=MEDIA_TYPE, size_bytes=len(data))
