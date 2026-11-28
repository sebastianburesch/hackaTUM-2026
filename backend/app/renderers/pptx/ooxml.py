"""Low-level OOXML helpers: design-token theme and byte-stable packaging (Abschnitt 2.2).

python-pptx stamps every zip entry with the current time and xlsxwriter (chart workbooks) writes "now" into the
embedded workbook's ``docProps/core.xml``. ``normalize_package`` rewrites both with a fixed timestamp derived
from the report, so the same report renders to byte-identical files.
"""

import io
import re
import zipfile
from collections.abc import Mapping
from datetime import datetime

from app.renderers.pptx.theme import DeckTheme

_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
_CORE_DATES = re.compile(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:(?:created|modified)>)")

# Theme slots of the PowerPoint colour scheme → design-token names (pptx-theme.json ``colors``).
THEME_SLOTS: Mapping[str, str] = {
    "dk1": "text",
    "lt1": "surface",
    "dk2": "brand-900",
    "lt2": "bg",
    "accent1": "chart-1",
    "accent2": "chart-2",
    "accent3": "chart-3",
    "accent4": "chart-4",
    "accent5": "chart-5",
    "accent6": "chart-6",
    "hlink": "link",
    "folHlink": "brand-700",
}


def theme_xml(blob: bytes, theme: DeckTheme) -> bytes:
    """Replace the colour scheme and the latin fonts of a ``theme1.xml`` with the design tokens."""
    text = blob.decode("utf-8")
    for slot, token in THEME_SLOTS.items():
        hex_value = theme.hex(token)
        if hex_value is None:
            continue
        text = re.sub(
            rf"<a:{slot}>.*?</a:{slot}>",
            f'<a:{slot}><a:srgbClr val="{hex_value}"/></a:{slot}>',
            text,
            count=1,
            flags=re.DOTALL,
        )
    font = theme.font_sans
    if font:
        for scheme in ("majorFont", "minorFont"):
            text = re.sub(
                rf'(<a:{scheme}><a:latin typeface=")[^"]*(")',
                lambda m: f"{m.group(1)}{_xml_attr(font)}{m.group(2)}",
                text,
                count=1,
            )
    return text.encode("utf-8")


def _xml_attr(value: str) -> str:
    return value.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")


def normalize_package(data: bytes, stamp: datetime) -> bytes:
    """Re-zip an OOXML package with fixed entry timestamps and fixed core-property dates (recursively for
    embedded workbooks). Entry order is kept (``[Content_Types].xml`` stays first)."""
    iso = stamp.strftime("%Y-%m-%dT%H:%M:%SZ").encode("ascii")
    source = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            content = source.read(info.filename)
            if info.filename.endswith("docProps/core.xml"):
                content = _CORE_DATES.sub(lambda m: m.group(1) + iso + m.group(2), content)
            elif info.filename.endswith(".xlsx"):
                content = normalize_package(content, stamp)
            entry = zipfile.ZipInfo(info.filename, date_time=_ZIP_EPOCH)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            target.writestr(entry, content)
    return out.getvalue()
