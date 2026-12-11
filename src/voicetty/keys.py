"""Hotkey parsing: turn "ctrl-]" into the byte sequences a terminal can send for it."""

from __future__ import annotations

_SPECIAL = {
    "space": 0x00, "@": 0x00, "2": 0x00,
    "[": 0x1B, "\\": 0x1C, "]": 0x1D, "^": 0x1E, "6": 0x1E, "_": 0x1F, "-": 0x1F,
}
# Codepoint used by the kitty / "CSI u" keyboard protocol for each key.
_CSI_U_CODE = {"space": 32, "@": 64, "[": 91, "\\": 92, "]": 93, "^": 94, "_": 95}


def parse_hotkey(spec: str) -> list[bytes]:
    """Return every byte sequence that means this hotkey (legacy + CSI u encodings)."""
    s = spec.strip().lower().replace("+", "-")
    if s.startswith("ctrl-"):
        key = s[5:]
    elif s.startswith("c-"):
        key = s[2:]
    elif len(s) == 2 and s[0] == "^":
        key = s[1]
    else:
        raise ValueError(f"unsupported hotkey {spec!r}: use ctrl-<key>, e.g. ctrl-] or ctrl-space")

    if len(key) == 1 and key.isalpha():
        code = ord(key) - ord("a") + 1
        if key in ("c", "d", "z", "m", "j", "i", "h", "s", "q"):
            raise ValueError(f"ctrl-{key} is used by the terminal itself; pick another key")
        seqs = [bytes([code]), f"\x1b[{ord(key)};5u".encode()]
    elif key in _SPECIAL:
        if key == "[":
            raise ValueError("ctrl-[ is Escape; pick another key")
        seqs = [bytes([_SPECIAL[key]])]
        if key in _CSI_U_CODE:
            seqs.append(f"\x1b[{_CSI_U_CODE[key]};5u".encode())
    else:
        raise ValueError(f"unsupported hotkey {spec!r}")
    return seqs
