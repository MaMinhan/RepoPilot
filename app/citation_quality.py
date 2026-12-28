"""Structural checks before the verifier evaluates semantic support."""
import re


def substantive_quote(quote: str) -> bool:
    line = quote.strip()
    if not line or re.match(r"^(?:#{1,6}\s|[:.]{2}|\|\s*-|\x60{3}|~{3})", line):
        return False
    # Strip Markdown bullet markers. A symbol or signature alone lacks a statement.
    line = re.sub(r"^(?:[-*+]\s+|\d+\.\s+)", "", line)
    words = re.findall(r"[^\W_]+", line)
    return len(words) >= 5 or len(re.findall(r"[\u3400-\u9fff]", line)) >= 8
