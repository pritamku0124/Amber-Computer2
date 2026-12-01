"""Indian GSTIN (GST Identification Number) structural validation. Offline, deterministic.

    27  AAPFU0939F  1  Z  V
    │   │           │  │  └─ check character (computed from the first 14)
    │   │           │  └──── always 'Z' (reserved)
    │   │           └─────── registration number for this PAN in this state (1-9, A-Z)
    │   └─────────────────── PAN of the business (10 chars; 4th char = entity type)
    └─────────────────────── state code

What this CAN tell you: the number is well-formed, its check character is right (catches
typos and most made-up numbers), and which state it was issued in.
What it CANNOT tell you: whether the registration is active today. That needs the official
GST portal / GSP API, which is not integrated, so callers must report it as "unavailable".
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
PATTERN = re.compile(r"^(\d{2})([A-Z]{5}\d{4}[A-Z])([1-9A-Z])Z([0-9A-Z])$")

STATE_CODES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
}
# Cities commonly written instead of the state name.
CITY_STATE = {
    "bengaluru": "Karnataka", "bangalore": "Karnataka", "mumbai": "Maharashtra", "pune": "Maharashtra",
    "nagpur": "Maharashtra", "chennai": "Tamil Nadu", "coimbatore": "Tamil Nadu", "hyderabad": "Telangana",
    "kolkata": "West Bengal", "ahmedabad": "Gujarat", "surat": "Gujarat", "jaipur": "Rajasthan", "lucknow": "Uttar Pradesh",
    "noida": "Uttar Pradesh", "gurugram": "Haryana", "gurgaon": "Haryana", "new delhi": "Delhi", "kochi": "Kerala",
    "bhubaneswar": "Odisha", "patna": "Bihar", "indore": "Madhya Pradesh", "bhopal": "Madhya Pradesh",
    "visakhapatnam": "Andhra Pradesh", "chandigarh": "Chandigarh", "panaji": "Goa",
}
PAN_ENTITY = {"C": "company", "P": "individual", "H": "Hindu undivided family", "F": "firm / LLP", "A": "association of persons",
              "T": "trust", "B": "body of individuals", "L": "local authority", "J": "artificial juridical person", "G": "government"}


def check_character(first14: str) -> str:
    """Official GSTIN algorithm: weights alternate 1,2; each product is folded base-36; result is mod 36."""
    total = 0
    for i, ch in enumerate(first14):
        product = CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return CHARS[(36 - total % 36) % 36]


@dataclass
class GstinCheck:
    gstin: str
    well_formed: bool
    checksum_ok: bool
    state_code: str | None = None
    state: str | None = None
    pan: str | None = None
    entity_type: str | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def structurally_valid(self) -> bool:
        return self.well_formed and self.checksum_ok and self.state is not None


def validate_gstin(raw: str) -> GstinCheck:
    gstin = (raw or "").strip().upper()
    m = PATTERN.match(gstin)
    if not m:
        return GstinCheck(gstin, False, False, problems=["not in GSTIN format (15 characters: 2 digits, PAN, entity no., 'Z', check)"])
    state_code, pan = m.group(1), m.group(2)
    result = GstinCheck(gstin, True, check_character(gstin[:14]) == gstin[14], state_code=state_code,
                        state=STATE_CODES.get(state_code), pan=pan, entity_type=PAN_ENTITY.get(pan[3]))
    if not result.checksum_ok:
        result.problems.append(f"check character should be {check_character(gstin[:14])!r}, not {gstin[14]!r} (typo or invalid number)")
    if result.state is None:
        result.problems.append(f"unknown state code {state_code}")
    return result


def state_from_location(location: str | None) -> str | None:
    if not location:
        return None
    text = location.lower()
    for state in STATE_CODES.values():
        if state.lower() in text:
            return state
    for city, state in CITY_STATE.items():
        if re.search(rf"\b{city}\b", text):
            return state
    return None
