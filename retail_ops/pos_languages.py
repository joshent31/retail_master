"""Shared POS interface and receipt labels; no payment or product data is translated."""
import json
from functools import lru_cache
from pathlib import Path

LANGUAGES = ("en", "ta", "kn", "hi", "te", "ml")


def normalize_language(language):
	return language if language in LANGUAGES else "en"


@lru_cache(maxsize=1)
def pos_translations():
	with Path(__file__).with_name("pos_ui_languages.json").open(encoding="utf-8") as handle:
		return json.load(handle)


def translate_label(language, label):
	return pos_translations().get(normalize_language(language), {}).get(label, label)
