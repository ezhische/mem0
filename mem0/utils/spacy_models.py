"""
Shared spaCy model loader supporting English and Russian pipelines.

Consolidates spaCy model loading into a single module so that
entity_extraction and lemmatization share cached instances instead of
each loading their own copy from disk.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Dict, Optional, Set, Tuple

logger = logging.getLogger(__name__)

_MODEL_BY_LANG: Dict[str, str] = {
    "en": "en_core_web_sm",
    "ru": "ru_core_news_sm",
}
_CYRILLIC_RE = re.compile(r"[а-яА-ЯёЁ]")

_models: Dict[Tuple[str, Tuple[str, ...]], object] = {}
_failed: Set[Tuple[str, Tuple[str, ...]]] = set()
_lock = threading.Lock()


def detect_spacy_lang(text: Optional[str] = None) -> str:
    """Pick spaCy language code for `text` (Russian if Cyrillic is present, else English)."""
    if text and _CYRILLIC_RE.search(text):
        return "ru"
    return "en"


def _ensure_model_available(model_name: str) -> None:
    """Download `model_name` if spaCy is installed but the package is missing."""
    try:
        import spacy
    except ImportError:
        raise ImportError(
            "spaCy is not installed. Install it with: pip install mem0ai[nlp]"
        )

    if not spacy.util.is_package(model_name):
        logger.info("Downloading spaCy model %s...", model_name)
        try:
            from spacy.cli import download

            download(model_name)
            logger.info("spaCy model %s downloaded successfully", model_name)
        except Exception as e:
            raise RuntimeError(
                f"Failed to download spaCy model {model_name}: {e}. "
                f"Please install manually: python -m spacy download {model_name}"
            ) from e


def _get_model(lang: str, disable: Tuple[str, ...]):
    """Load and cache a spaCy pipeline for `(lang, disable)` thread-safely."""
    key = (lang, disable)
    if key in _failed:
        return None
    if key in _models:
        return _models[key]

    with _lock:
        if key in _models:
            return _models[key]
        if key in _failed:
            return None

        model_name = _MODEL_BY_LANG.get(lang, _MODEL_BY_LANG["en"])
        try:
            _ensure_model_available(model_name)
            import spacy

            nlp = spacy.load(model_name, disable=list(disable))
            _models[key] = nlp
            logger.info("spaCy model loaded: %s (disable=%s)", model_name, disable)
            return nlp
        except Exception as e:
            logger.warning("Failed to load spaCy model %s: %s", model_name, e)
            _failed.add(key)

    if lang != "en":
        return _get_model("en", disable)
    return None


def get_nlp_full(text: Optional[str] = None):
    """Return spaCy model with all pipelines (NER, tagger, etc.) for entity extraction."""
    return _get_model(detect_spacy_lang(text), ())


def get_nlp_lemma(text: Optional[str] = None):
    """Return spaCy model with only lemmatizer components for BM25 processing."""
    return _get_model(detect_spacy_lang(text), ("ner", "parser"))
