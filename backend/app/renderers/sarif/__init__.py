"""EX-02 · SARIF (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 27). Owned by EX-02.

``SarifRenderer`` writes one SARIF 2.1.0 run per analysis: rules from the catalogue (methodology view), results
with relative locations (``uriBaseId`` per repo in system analyses), stable ``partialFingerprints`` and the
ranking properties. Renderers never access the database; findings and rules come via ``SarifContext``."""

from app.contracts.plugins import Renderer
from app.renderers.sarif.renderer import SarifContext, SarifRenderer

RENDERERS: tuple[Renderer, ...] = (SarifRenderer(),)

__all__ = ["RENDERERS", "SarifContext", "SarifRenderer"]
