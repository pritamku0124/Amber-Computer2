"""Are two records the same company / the same product?

Products match only when the MODEL NUMBER matches exactly after normalisation
("KX 600" == "KX-600" == "kx600") AND the manufacturers match. We never match
on product names alone: "500 mm industrial fan" describes many different products.

Company names match when, after removing legal suffixes and labels
("Industries", "Pvt Ltd", "(sample)"), one name's words are contained in the
other's: "Ventrix" ~ "Ventrix Demo Industries (sample)".
"""
from __future__ import annotations

import re

from agents.shared.schemas import normalize_model_number, normalize_name

LEGAL_WORDS = {
    "industries", "industry", "ltd", "limited", "pvt", "private", "inc", "incorporated", "co", "company",
    "corp", "corporation", "llp", "plc", "gmbh", "the", "and", "enterprises", "india", "intl", "international",
}


def company_tokens(name: str) -> frozenset[str]:
    without_brackets = re.sub(r"\([^)]*\)", " ", name)
    return frozenset(t for t in normalize_name(without_brackets).split() if t not in LEGAL_WORDS)


def company_key(name: str) -> str:
    """Stable key used for de-duplication and the `normalized_name` DB column."""
    tokens = company_tokens(name)
    return " ".join(sorted(tokens)) if tokens else normalize_name(name)


def companies_match(a: str, b: str) -> bool:
    ta, tb = company_tokens(a), company_tokens(b)
    if not ta or not tb:
        return normalize_name(a) == normalize_name(b)
    return ta <= tb or tb <= ta


def models_match(a: str, b: str) -> bool:
    return bool(a) and normalize_model_number(a) == normalize_model_number(b)


def same_product(mfr_a: str, model_a: str, mfr_b: str, model_b: str) -> bool:
    return models_match(model_a, model_b) and companies_match(mfr_a, mfr_b)


def models_are_variants(a: str, b: str) -> bool:
    """FAN-450 vs FAN-450E, KX600 vs KX600-HD: same base model with a short suffix.

    Variants are DIFFERENT products (they may differ in specs or price), but
    worth flagging so a reviewer doesn't confuse them.
    """
    na, nb = normalize_model_number(a), normalize_model_number(b)
    if na == nb or not na or not nb:
        return False
    short, long_ = sorted((na, nb), key=len)
    return len(short) >= 3 and long_.startswith(short) and len(long_) - len(short) <= 3 and any(c.isdigit() for c in short)


def domain_matches_company(hostname: str, company: str) -> bool:
    """Does a website's domain look like it belongs to the company? ventrix.com ~ "Ventrix Industries"."""
    host = re.sub(r"[^a-z0-9]", "", hostname.lower())
    return any(len(t) >= 3 and t in host for t in company_tokens(company))
