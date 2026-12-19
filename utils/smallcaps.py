import re

_SMALL_CAPS_MAP = str.maketrans({
    "a": "ᴀ", "b": "ʙ", "c": "ᴄ", "d": "ᴅ", "e": "ᴇ", "f": "ꜰ",
    "g": "ɢ", "h": "ʜ", "i": "ɪ", "j": "ᴊ", "k": "ᴋ", "l": "ʟ",
    "m": "ᴍ", "n": "ɴ", "o": "ᴏ", "p": "ᴘ", "q": "ǫ", "r": "ʀ",
    "s": "ꜱ", "t": "ᴛ", "u": "ᴜ", "v": "ᴠ", "w": "ᴡ", "x": "x",
    "y": "ʏ", "z": "ᴢ",
    "A": "ᴀ", "B": "ʙ", "C": "ᴄ", "D": "ᴅ", "E": "ᴇ", "F": "ꜰ",
    "G": "ɢ", "H": "ʜ", "I": "ɪ", "J": "ᴊ", "K": "ᴋ", "L": "ʟ",
    "M": "ᴍ", "N": "ɴ", "O": "ᴏ", "P": "ᴘ", "Q": "ǫ", "R": "ʀ",
    "S": "ꜱ", "T": "ᴛ", "U": "ᴜ", "V": "ᴠ", "W": "ᴡ", "X": "x",
    "Y": "ʏ", "Z": "ᴢ",
})

# Preserve HTML tags, URLs, slash commands, and @usernames while converting regular words.
_PRESERVE_PATTERN = re.compile(r"(<[^>]+>|https?://\S+|@[A-Za-z0-9_]+|/[a-zA-Z0-9_]+)")


def to_small_caps(text: str, preserve_entities: bool = True) -> str:
    """Convert Latin characters to Unicode Small Caps (ʜᴇʟʟᴏ style)."""
    if not text:
        return ""
    if not preserve_entities:
        return text.translate(_SMALL_CAPS_MAP)

    parts = _PRESERVE_PATTERN.split(text)
    converted = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            converted.append(part)
        else:
            converted.append(part.translate(_SMALL_CAPS_MAP))
    return "".join(converted)


def sc(text: str) -> str:
    """Shorthand helper for small-caps conversion."""
    return to_small_caps(text, preserve_entities=True)
