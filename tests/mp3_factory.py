"""Fábrica offline de arquivos MP3 válidos com tags ID3 reais para testes."""

from __future__ import annotations

import math
from pathlib import Path

from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1

# Cabeçalho MPEG-1 Layer III, 128 kbps, 44100 Hz, Stereo, sem CRC, sem padding.
# Tamanho exato do frame: floor(144 * 128000 / 44100) = 417 bytes.
# Duração de cada frame: 1152 / 44100 s (~0.026122 s).
_MP3_FRAME_HEADER = bytes((0xFF, 0xFB, 0x90, 0x00))
_MP3_FRAME_SIZE = 417
_MP3_SILENT_FRAME = _MP3_FRAME_HEADER + (b"\x00" * (_MP3_FRAME_SIZE - len(_MP3_FRAME_HEADER)))
_SAMPLES_PER_FRAME = 1152
_SAMPLE_RATE = 44100


def write_valid_mp3(
    filepath: Path,
    *,
    duration_seconds: float = 2.0,
    title: str | None = None,
    artist: str | None = None,
    album: str | None = None,
    cover_bytes: bytes | None = None,
) -> Path:
    """Cria um arquivo MP3 válido (128 kbps, 44.1 kHz) e grava tags ID3 reais se informadas."""
    filepath.parent.mkdir(parents=True, exist_ok=True)
    frame_count = max(1, math.ceil(duration_seconds * _SAMPLE_RATE / _SAMPLES_PER_FRAME))
    filepath.write_bytes(_MP3_SILENT_FRAME * frame_count)

    if any(value is not None for value in (title, artist, album, cover_bytes)):
        tags = ID3()
        if title is not None:
            tags.add(TIT2(encoding=3, text=title))
        if artist is not None:
            tags.add(TPE1(encoding=3, text=artist))
        if album is not None:
            tags.add(TALB(encoding=3, text=album))
        if cover_bytes is not None:
            tags.add(
                APIC(
                    encoding=3,
                    mime="image/jpeg",
                    type=3,
                    desc="Cover",
                    data=cover_bytes,
                )
            )
        tags.save(filepath)

    return filepath
