from __future__ import annotations

import difflib
import re


def normalize_for_match(text: str) -> str:
    """Normalize PDF whitespace, soft hyphens, and typographic quotes for faithful substring checks."""
    text = text.replace("\u00ad", "").replace("-\n", "")
    text = text.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2013", "-").replace("\u2014", "-")
    return re.sub(r"\s+", " ", text).strip().lower()


def verify_quote_in_text(quote: str, page_text: str) -> tuple[bool, float]:
    """Programmatically verify whether an LLM-cited verbatim quote exists in the actual source page.

    Uses a 3-tier match:
    1. Exact normalized substring match (ratio 1.0).
    2. Alphanumeric-only substring match to tolerate minor PDF punctuation/wrap artifacts (ratio 0.96).
    3. Best local window fuzzy ratio with a strict >= 0.88 threshold to reject fabricated paraphrases.
    """
    norm_quote = normalize_for_match(quote)
    norm_page = normalize_for_match(page_text)
    if len(norm_quote) < 12 or not norm_page:
        return False, 0.0

    if norm_quote in norm_page:
        return True, 1.0

    alpha_quote = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", "", norm_quote)).strip()
    alpha_page = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", "", norm_page)).strip()
    if len(alpha_quote) >= 12 and alpha_quote in alpha_page:
        return True, 0.96

    matcher = difflib.SequenceMatcher(None, alpha_quote, alpha_page, autojunk=False)
    match = matcher.find_longest_match(0, len(alpha_quote), 0, len(alpha_page))
    if match.size == 0:
        return False, 0.0

    start = max(0, match.b - match.a)
    window = alpha_page[start : start + len(alpha_quote) + 20]
    ratio = difflib.SequenceMatcher(None, alpha_quote, window, autojunk=False).ratio()
    return ratio >= 0.88, round(ratio, 3)
