#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Agregador único de cálculo de assinaturas SHA-256 para áudio puro, arquivos e snapshots rápidos.
"""

import hashlib
import os
import struct
from pathlib import Path
from typing import Union

SNAPSHOT_FULL_HASH_LIMIT = 262144  # 256 KB
SNAPSHOT_SAMPLE_WINDOW = 65536     # 64 KB


def calc_file_sha256(filepath: Union[str, Path], chunk_size: int = 65536) -> str:
    """Calcula SHA-256 integral de um arquivo."""
    try:
        h = hashlib.sha256()
        with open(filepath, "rb") as f:
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return ""


def compute_pure_audio_sha256(
    filepath: Union[str, Path],
    strip_id3v1: bool = True,
    empty_as_sha256: bool = False,
) -> str:
    """
    Calcula SHA-256 do fluxo de áudio ignorando cabeçalho ID3v2 e (opcionalmente) rodapé ID3v1 (TAG).
    """
    try:
        with open(filepath, "rb") as f:
            header = f.read(10)
            start_offset = 0
            if len(header) == 10 and header[:3] == b"ID3":
                tag_size = (
                    ((header[6] & 0x7F) << 21)
                    | ((header[7] & 0x7F) << 14)
                    | ((header[8] & 0x7F) << 7)
                    | (header[9] & 0x7F)
                )
                start_offset = 10 + tag_size
                if header[5] & 0x10:
                    start_offset += 10

            f.seek(0, os.SEEK_END)
            file_size = f.tell()
            end_offset = file_size
            if strip_id3v1 and file_size > 128:
                f.seek(file_size - 128)
                if f.read(3) == b"TAG":
                    end_offset -= 128

            if end_offset <= start_offset:
                return hashlib.sha256(b"").hexdigest() if empty_as_sha256 else ""

            h = hashlib.sha256()
            f.seek(start_offset)
            bytes_left = end_offset - start_offset
            while bytes_left > 0:
                chunk = f.read(min(bytes_left, 65536))
                if not chunk:
                    break
                h.update(chunk)
                bytes_left -= len(chunk)
        return h.hexdigest()
    except Exception:
        return ""


def calc_snapshot_fingerprint(filepath: Union[str, Path]) -> str:
    """
    Calcula assinatura SHA-256 rápida para snapshot (integral <= 256 KB, amostral início/meio/fim > 256 KB).
    """
    try:
        with open(filepath, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            h = hashlib.sha256()
            if size <= SNAPSHOT_FULL_HASH_LIMIT:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    h.update(chunk)
                return h.hexdigest()

            h.update(b"SNAP2:")
            h.update(struct.pack(">Q", size))
            h.update(f.read(SNAPSHOT_SAMPLE_WINDOW))
            mid_offset = max(0, (size // 2) - (SNAPSHOT_SAMPLE_WINDOW // 2))
            f.seek(mid_offset)
            h.update(f.read(SNAPSHOT_SAMPLE_WINDOW))
            tail_offset = max(0, size - SNAPSHOT_SAMPLE_WINDOW)
            f.seek(tail_offset)
            h.update(f.read(SNAPSHOT_SAMPLE_WINDOW))
            return h.hexdigest()
    except Exception:
        return ""
