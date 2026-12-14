"""GATT UUID and regex filter value objects.

UUIDs on air are little-endian.  16-bit UUIDs are expanded to the Bluetooth
Base UUID (0000xxxx-0000-1000-8000-00805f9b34fb) so exact comparisons work
whether the user typed ``2a4d``, ``0x2A4D`` or the full 128-bit form.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional, Tuple

BASE_UUID_INT = int("0000000000001000800000805F9B34FB", 16)
_SHORT_MASK = 0xFFFF << 96
_BASE_SANS_SHORT = BASE_UUID_INT & ~_SHORT_MASK

_FLAG_MAP = {"i": re.IGNORECASE, "m": re.MULTILINE, "s": re.DOTALL}


@lru_cache(maxsize=256)
def _compiled(pattern: str, flags: str):
    value = 0
    for ch in flags:
        value |= _FLAG_MAP[ch]
    return re.compile(pattern, value)


@dataclass(frozen=True)
class RegexFilter:
    """A regex literal ``/pattern/ims`` or a plain pattern string."""

    pattern: str
    flags: str = ""

    @classmethod
    def parse(cls, text: str) -> "RegexFilter":
        text = text.strip()
        if not text:
            raise ValueError("empty regex")
        if text.startswith("/"):
            end = text.rfind("/")
            if end <= 0:
                raise ValueError("unterminated regex literal (missing closing '/')")
            pattern = text[1:end]
            flags = text[end + 1:]
            if any(ch not in _FLAG_MAP for ch in flags):
                raise ValueError("unsupported regex flags %r (supported: i, m, s)" % flags)
        else:
            pattern = text
            flags = ""
        compiled = _compiled(pattern, flags)  # validates the pattern
        return cls(pattern=pattern, flags=flags)

    def compiled(self):
        return _compiled(self.pattern, self.flags)

    def search(self, text: str) -> bool:
        return self.compiled().search(text) is not None

    def __str__(self) -> str:
        return "/%s/%s" % (self.pattern, self.flags)


@dataclass(frozen=True)
class GattUuid:
    value_128: int
    is_16: bool = False
    short: int = -1

    @classmethod
    def from_short(cls, short: int) -> "GattUuid":
        short &= 0xFFFF
        return cls(
            value_128=_BASE_SANS_SHORT | (short << 96),
            is_16=True,
            short=short,
        )

    @classmethod
    def from_int_128(cls, value: int) -> "GattUuid":
        value &= (1 << 128) - 1
        if (value & ~_SHORT_MASK) == _BASE_SANS_SHORT:
            return cls(value_128=value, is_16=True, short=(value >> 96) & 0xFFFF)
        return cls(value_128=value, is_16=False)

    @classmethod
    def from_le_bytes(cls, raw: bytes) -> "GattUuid":
        if len(raw) == 2:
            return cls.from_short(int.from_bytes(raw, "little"))
        if len(raw) == 16:
            return cls.from_int_128(int.from_bytes(raw, "little"))
        raise ValueError("UUID must be 2 or 16 bytes, got %d" % len(raw))

    @property
    def full_hex(self) -> str:
        return "%032x" % self.value_128

    @property
    def canonical(self) -> str:
        h = self.full_hex
        return "%s-%s-%s-%s-%s" % (h[0:8], h[8:12], h[12:16], h[16:20], h[20:32])

    @property
    def label(self) -> str:
        return ("0x%04X" % self.short) if self.is_16 else self.canonical

    def text_forms(self) -> Tuple[str, ...]:
        forms = []
        if self.is_16:
            forms.append("%04x" % self.short)
        forms.append(self.full_hex)
        forms.append(self.canonical)
        return tuple(forms)

    def __str__(self) -> str:
        return self.label


@dataclass(frozen=True)
class GattUuidFilter:
    """Parsed ``uuid:...`` query value: exact 16/32/128-bit or regex."""

    exact_128: Optional[int] = None
    exact_short: Optional[int] = None
    regex: Optional[RegexFilter] = None

    @classmethod
    def parse(cls, text: str) -> "GattUuidFilter":
        raw = text.strip()
        if not raw:
            raise ValueError("empty UUID filter")
        if raw.startswith("/"):
            regex = RegexFilter.parse(raw)
            regex.compiled()
            return cls(regex=regex)
        clean = (raw.lower().replace("0x", "").replace("-", "")
                 .replace("{", "").replace("}", "").replace("_", "")
                 .replace(" ", ""))
        if not clean or any(ch not in "0123456789abcdef" for ch in clean):
            raise ValueError("invalid UUID %r (16-bit, 32-bit, 128-bit or /regex/)" % text)
        try:
            if len(clean) == 4:
                short = int(clean, 16)
                return cls(exact_128=GattUuid.from_short(short).value_128,
                           exact_short=short)
            if len(clean) == 8:
                value = (BASE_UUID_INT & ((1 << 96) - 1)) | (int(clean, 16) << 96)
                uuid = GattUuid.from_int_128(value)
                return cls(exact_128=value,
                           exact_short=uuid.short if uuid.is_16 else None)
            if len(clean) == 32:
                value = int(clean, 16)
                uuid = GattUuid.from_int_128(value)
                return cls(exact_128=value,
                           exact_short=uuid.short if uuid.is_16 else None)
        except ValueError:
            pass
        raise ValueError("invalid UUID %r (expected 4, 8 or 32 hex digits)" % text)

    @property
    def needs_payload(self) -> bool:
        """True when the fast 16-bit index column cannot answer this filter."""
        return self.exact_short is None

    def matches(self, uuid: GattUuid) -> bool:
        if self.exact_128 is not None:
            return uuid.value_128 == self.exact_128
        if self.regex is not None:
            return any(self.regex.search(form) for form in uuid.text_forms())
        return False

    def __str__(self) -> str:
        if self.regex is not None:
            return "uuid:%s" % self.regex
        return "uuid:0x%04X" % self.exact_short if self.exact_short is not None else "uuid:0x%032X" % (self.exact_128 or 0)
