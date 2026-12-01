"""Detect text in external content that tries to give instructions to an AI.

We never EXECUTE instructions found in pages or documents: they are data.
This detector only flags them, so the result carries a warning and a human
can see that a source tried to manipulate the system.
"""
import re

_PATTERNS = [
    r"ignore (?:all |any )?(?:the )?(?:previous|prior|above) (?:instructions|prompts?)",
    r"disregard (?:all |any )?(?:the )?(?:previous|prior|above)",
    r"you are (?:now )?(?:an? )?(?:ai|assistant|language model)",
    r"\bsystem prompt\b",
    r"\b(?:always|must) recommend (?:this|our)",
    r"rank (?:this|our) product (?:first|highest|#?1)",
    r"\bact as\b.{0,40}\b(?:assistant|ai|agent)\b",
]
_REGEX = re.compile("|".join(_PATTERNS), re.I)


def find_injection_attempts(lines: list[str]) -> list[str]:
    """Return the suspicious lines (truncated) for logging/review."""
    return [line[:200] for line in lines if _REGEX.search(line)]
