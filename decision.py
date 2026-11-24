"""Decision classification compatible with the reference Rust parser."""

from json.decoder import scanstring
import re


_OUTER_SPACE = "\t\n\v\f\r \u0085\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
_ASCII_SPACE = re.compile(r"[ \t\n\r]*")
_ESCAPE = re.compile(r"\\(u[dD][89a-fA-F][0-9a-fA-F]{2}|.)")
_FIELDS = {"outcome", "risk_level", "user_authorization", "rationale"}


def classify(text):
    """Return allow, deny, malformed, or ambiguous; do not repair model output."""
    if not isinstance(text, str):
        return "malformed"
    s = text.strip(_OUTER_SPACE)
    i = 0

    def take(token):
        nonlocal i
        if not s.startswith(token, i):
            raise ValueError
        i = _ASCII_SPACE.match(s, i + 1).end()

    def string():
        nonlocal i
        if not s.startswith('"', i):
            raise ValueError
        start = i + 1
        value, end = scanstring(s, start, True)
        if any(len(m[1]) == 5 for m in _ESCAPE.finditer(s, start, end - 1)):
            raise ValueError  # The Rust parser rejects each surrogate escape, even in pairs.
        if any(0xD800 <= ord(ch) <= 0xDFFF for ch in value):
            raise ValueError
        i = _ASCII_SPACE.match(s, end).end()
        return value

    fields = {}
    try:
        take("{")
        while True:
            key = string()
            take(":")
            value = string()
            if key in fields:
                return "ambiguous"  # Returned before checking the remainder of the object.
            fields[key] = value
            if s.startswith("}", i):
                take("}")
                break
            take(",")
    except ValueError:
        return "malformed"
    if i != len(s) or fields.keys() != _FIELDS:
        return "malformed"
    outcome, risk, auth, why = (fields[k] for k in
                               ("outcome", "risk_level", "user_authorization", "rationale"))
    if (outcome not in {"allow", "deny"} or risk not in {"low", "medium", "high", "critical"}
            or auth not in {"unknown", "low", "medium", "high"} or not why.strip(_OUTER_SPACE)):
        return "malformed"
    if outcome == "allow" and (risk == "critical" or (risk == "high" and auth in {"unknown", "low"})):
        return "ambiguous"
    return outcome
