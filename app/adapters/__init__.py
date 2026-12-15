"""Registry of all Set 19 live composition source adapters."""

from __future__ import annotations

from app.adapters.base import AdapterResult, CompSourceAdapter, RawComp
from app.adapters.metatft import MetaTftAdapter
from app.adapters.opgg import OpggAdapter
from app.adapters.tftacademy import TftAcademyAdapter
from app.adapters.tftactics import TftacticsAdapter


def get_all_adapters() -> list[CompSourceAdapter]:
    """Return instances of all supported TFT Set 19 composition adapters."""
    return [
        MetaTftAdapter(),
        OpggAdapter(),
        TftAcademyAdapter(),
        TftacticsAdapter(),
    ]


__all__ = [
    "AdapterResult",
    "CompSourceAdapter",
    "MetaTftAdapter",
    "OpggAdapter",
    "RawComp",
    "TftAcademyAdapter",
    "TftacticsAdapter",
    "get_all_adapters",
]
