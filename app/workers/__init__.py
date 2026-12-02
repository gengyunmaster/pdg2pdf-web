"""Worker backends: native, Wine wrapper, automatic fallback and echo."""
import logging

from ..workers_support import FallbackToWine
from .base import Converter
from .echo import EchoConverter
from .native_engine import NativeEngineConverter
from .wine_pdg2pic import WinePdg2PicConverter

logger = logging.getLogger(__name__)
USER_BACKENDS = ("auto", "native", "wine_pdg2pic")


class AutoConverter:
    """Native engine first; books it cannot handle go to the Wine wrapper."""
    name = "auto"

    async def convert(self, extracted, out_dir, ocr: bool = False):
        try:
            return await NativeEngineConverter().convert(
                extracted, out_dir, ocr=ocr)
        except FallbackToWine as exc:
            logger.info("Using Wine fallback for %s: %s",
                        extracted.source.name, exc)
            return await WinePdg2PicConverter().convert(
                extracted, out_dir, ocr=ocr)


_BACKENDS = {c.name: c for c in (
    EchoConverter, WinePdg2PicConverter, NativeEngineConverter,
    AutoConverter,
)}


def get_converter(name: str) -> Converter:
    if name not in _BACKENDS:
        raise ValueError(f"unknown converter backend: {name}")
    return _BACKENDS[name]()


__all__ = [
    "Converter", "EchoConverter", "WinePdg2PicConverter",
    "NativeEngineConverter", "get_converter",
]
