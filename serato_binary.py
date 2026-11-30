#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Agregador único para parsing e serialização TLV binária do Serato (.crate, database V2 e neworder.pref).
"""

import struct
import unicodedata
from typing import List, Optional, Tuple


def normalizar_nfc(texto: Optional[str]) -> str:
    """Aplica normalização Unicode NFC estrita."""
    if texto is None:
        return ""
    return unicodedata.normalize("NFC", str(texto))


def criar_tag_tlv(tag_str: str, valor_str: str) -> bytes:
    """Gera bloco binário TLV (Tag 4 bytes + Length big-endian + UTF-16 BE sem BOM)."""
    tag_bytes = tag_str.encode("ascii")
    valor_bytes = valor_str.encode("utf-16-be")
    tamanho_bytes = struct.pack(">I", len(valor_bytes))
    return tag_bytes + tamanho_bytes + valor_bytes


def extract_otrk_subtag_text(otrk_payload: bytes, target_tag: bytes = b"pfil") -> str:
    """
    Extrai texto UTF-16-BE de um sub-bloco TLV específico (ex: 'pfil' ou 'ptrk') dentro de um bloco 'otrk'.
    Evita falsos positivos de busca bruta (.find) em payloads arbitrários.
    """
    p_idx = 0
    total = len(otrk_payload)
    while p_idx + 8 <= total:
        p_tag = otrk_payload[p_idx:p_idx + 4]
        p_len = struct.unpack(">I", otrk_payload[p_idx + 4:p_idx + 8])[0]
        p_end = p_idx + 8 + p_len
        if p_end > total:
            break
        if p_tag == target_tag:
            return normalizar_nfc(
                otrk_payload[p_idx + 8:p_end].decode("utf-16-be", errors="ignore").strip()
            )
        p_idx = p_end
    return ""


def parse_database_v2_blocks(data: bytes) -> Tuple[bytes, List[Tuple[str, bytes]]]:
    """
    Analisa estruturalmente o arquivo 'database V2' lendo o cabeçalho vrsn dinâmico
    e iterando todos os blocos de nível superior com verificação de limites.
    Retorna (header_bytes, [(rel_p_para_otrk_ou_vazio, raw_block_bytes), ...]).
    """
    if not data or len(data) < 8:
        return b"", []

    if data[:4] == b"vrsn":
        vrsn_len = struct.unpack(">I", data[4:8])[0]
        header_end = 8 + vrsn_len
        if header_end > len(data):
            return b"", []
    else:
        if len(data) < 72:
            return b"", []
        header_end = 72

    header = data[:header_end]
    blocks: List[Tuple[str, bytes]] = []
    pos = header_end
    total = len(data)

    while pos + 8 <= total:
        tag = data[pos:pos + 4]
        length = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        block_end = pos + 8 + length
        if block_end > total:
            break
        raw_block = data[pos:block_end]
        rel_p = ""
        if tag == b"otrk":
            rel_p = extract_otrk_subtag_text(data[pos + 8:block_end], b"pfil")
        blocks.append((rel_p, raw_block))
        pos = block_end

    return header, blocks
