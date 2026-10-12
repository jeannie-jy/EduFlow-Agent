"""Narrow integer-loop bound equivalence, never a general entailment judge."""

from __future__ import annotations

import hashlib
import re

BASE = r"[A-Za-z_]\w*(?:\.length)?"
EXPR = rf"(?P<base>{BASE})(?:\s*(?P<sign>[+-])\s*(?P<offset>\d{{1,3}}))?"
CLAUSE = re.compile(rf"(?P<var>[A-Za-z_]\w*)\s*从\s*(?P<start>-?\d{{1,3}})\s*到\s*{EXPR}(?![\w.+-])")
HEADER = re.compile(rf"for\s*\(\s*int\s+(?P<var>[A-Za-z_]\w*)\s*=\s*(?P<start>-?\d{{1,3}})\s*;"
                    rf"\s*(?P=var)\s*<\s*{EXPR}\s*;\s*(?P=var)\s*\+\+\s*\)")


def _mask(text: str) -> str:
    """Blank Java comments and literals; do not parse fake loops inside them."""
    chars = list(text)
    i = 0
    while i < len(text):
        start = i
        if text.startswith("//", i):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = len(text) if end < 0 else end + 2
        elif text[i] in "\"'":
            delimiter = text[i]
            i += 1
            while i < len(text):
                if text[i] == "\\":
                    i += 2
                elif text[i] == delimiter:
                    i += 1
                    break
                else:
                    i += 1
        else:
            i += 1
            continue
        chars[start:i] = ["\n" if char == "\n" else " " for char in text[start:i]]
    return "".join(chars)


def _offset(match):
    value = int(match["offset"] or 0)
    return -value if match["sign"] == "-" else value


def normalize_loop_ranges(claim: str, cited: list[dict], evidence: str) -> tuple[str, list[dict]]:
    """Rewrite only proven inclusive bounds for existing numeric guard checks.

    This lemma says an integer i < b is equivalent to i <= b-1. It does not
    verify the rest of the claim, count loop operations or certify semantics.
    """
    notes = []

    def replace(clause):
        var = clause["var"]
        for source in cited:
            if source.get("content_kind") != "code":
                continue
            code = _mask(source["content"])
            quoted = _mask(source.get("selected_quote", evidence))
            headers = [header for header in HEADER.finditer(code) if header["var"] == var]
            # Incomplete bodies, early exits, counter mutation or multiple
            # scopes are deliberately unproved rather than guessed.
            if (len(headers) != 1 or not code.count("{") or code.count("{") != code.count("}")
                    or re.search(r"\b(?:break|return|throw|while|do|goto|ref|out)\b", code)):
                continue
            header = headers[0]
            # This implementation proves an integral bound only for a declared
            # Java-style int[] array length. A floating variable must never be
            # rounded by the i<b -> i<=b-1 rule.
            if (not header["base"].endswith(".length")
                    or not re.search(rf"\bint\s*\[\]\s+{re.escape(header['base'][:-7])}\b", code)
                    or not re.search(rf"\bint\s*\[\]\s+{re.escape(header['base'][:-7])}\b", quoted)):
                continue
            if re.search(rf"\b{re.escape(header['base'][:-7])}\s*=(?!=)", code):
                continue
            remainder = code[:header.start()] + " " * (header.end() - header.start()) + code[header.end():]
            if re.search(rf"\b{re.escape(var)}\s*(?:\+\+|--|[+*/%\-]?=)|(?:\+\+|--)\s*\b{re.escape(var)}\b", remainder):
                continue
            quoted_headers = [h for h in HEADER.finditer(quoted) if h.groupdict() == header.groupdict()]
            if (not quoted_headers or clause["base"] != header["base"] or clause["start"] != header["start"]
                    or _offset(clause) != _offset(header) - 1):
                continue
            boundary = header["base"]
            offset = _offset(header)
            if offset:
                boundary += f"{offset:+d}"
            replacement = f"{var} 从 {header['start']} 且 {var} < {boundary}"
            notes.append({"rule": "integer_loop_inclusive_bound_v1", "original": clause[0],
                          "numeric_guard_equivalent": replacement,
                          "source_id": source.get("source_id"), "chunk_id": source.get("chunk_id"),
                          "version": source.get("version"), "locator": source.get("locator"),
                          "content_sha256": hashlib.sha256(source["content"].encode()).hexdigest(),
                          "quote_sha256": hashlib.sha256(source.get("selected_quote", evidence).encode()).hexdigest(),
                          "semantic_entailment_verified": False})
            return replacement
        return clause[0]

    return CLAUSE.sub(replace, claim), notes
