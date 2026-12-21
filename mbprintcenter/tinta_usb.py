"""Nível de tinta das Epson ligadas na USB (só leitura).

Pergunta o bloco de status "@BDC ST2" à própria impressora, pelo mesmo canal
USB (IEEE 1284.4 / D4, canal EPSON-CTRL) que o software da Epson usa.
O transporte é a biblioteca aberta `epson-usb` (MIT); aqui só se usa o
comando de status. Nada é gravado na impressora.
"""

from __future__ import annotations

import re
import struct
import sys

IS_WINDOWS = sys.platform == "win32"
CABECALHO = b"@BDC ST2\r\n"

# Cor da tinta (2º byte de cada entrada do elemento 0x0f) -> sigla usada na tela
COR_TINTA = {0x00: "K", 0x01: "C", 0x02: "M", 0x03: "Y", 0x04: "LC", 0x05: "LM", 0x06: "Y", 0x07: "GY", 0x08: "GY", 0x09: "R", 0x0A: "B", 0x0C: "GY", 0x0D: "OR"}
NOME_COR = {"K": "Preto", "C": "Ciano", "M": "Magenta", "Y": "Amarelo", "LC": "Ciano claro", "LM": "Magenta claro", "GY": "Cinza", "R": "Vermelho", "B": "Azul", "OR": "Laranja", "MK": "Preto fosco", "PB": "Preto foto"}
# Código do cartucho/tanque (1º byte) quando ele diz mais que a cor
COR_CARTUCHO = {0x0B: "MK", 0x0A: "GY", 0x0F: "GY"}

STATUS = {0x00: "Erro", 0x01: "Imprimindo sozinha", 0x02: "Ocupada", 0x03: "Aguardando", 0x04: "Pronta", 0x05: "Pausada", 0x07: "Limpando", 0x0A: "Desligando", 0x0F: "Teste de bicos", 0x11: "Carregando tinta"}


def parse_st2(dados: bytes) -> dict:
    """Decodifica status e níveis de tinta de um bloco ST2. Nunca lança exceção."""
    out: dict = {"tintas": [], "status": None, "erro": None}
    if not dados:
        out["erro"] = "sem resposta"
        return out
    i = dados.find(CABECALHO)
    if i < 0:
        out["erro"] = "resposta não é um bloco de status"
        return out
    corpo = dados[i + len(CABECALHO):]
    if len(corpo) < 2:
        out["erro"] = "bloco de status curto"
        return out
    tamanho = struct.unpack("<H", corpo[:2])[0]
    corpo = corpo[2 : 2 + tamanho]
    pos = 0
    while pos + 2 <= len(corpo):
        tipo, n = corpo[pos], corpo[pos + 1]
        item = corpo[pos + 2 : pos + 2 + n]
        pos += 2 + n
        if len(item) != n:
            break
        if tipo == 0x01 and n >= 1:
            out["status"] = STATUS.get(item[0], f"código {item[0]}")
        elif tipo == 0x0F and n >= 1:
            passo = item[0] or 3
            j = 1
            while j + 2 < len(item):
                cartucho, cor, nivel = item[j], item[j + 1], item[j + 2]
                j += passo
                sigla = COR_CARTUCHO.get(cartucho) or COR_TINTA.get(cor, "?")
                out["tintas"].append(
                    {
                        "cor": sigla,
                        "descricao": NOME_COR.get(sigla, f"Tinta {cor:#x}"),
                        "percentual": nivel if 0 <= nivel <= 100 else None,
                        "tipo": "tinta",
                    }
                )
    return out


def caminhos_candidatos(caminho: str) -> list[str]:
    """O próprio caminho e as variações de interface (MI_00/01/02) do mesmo aparelho."""
    vistos, out = set(), []
    for c in [caminho] + [re.sub(r"mi_0\d", mi, caminho, flags=re.I) for mi in ("mi_01", "mi_00", "mi_02")]:
        if c.lower() not in vistos:
            vistos.add(c.lower())
            out.append(c)
    return out


def ler_status_epson(caminho: str, transporte=None) -> dict:
    """Abre o canal de controle, pede o status e fecha. `transporte` serve para testes."""
    from epson_usb.d4 import Timeouts
    from epson_usb.epson_ctrl import status_frame
    from epson_usb.printer import EpsonUsbPrinter

    erros = []
    alvos = [transporte] if transporte is not None else caminhos_candidatos(caminho)
    for alvo in alvos:
        impressora = None
        try:
            if transporte is None:
                if not IS_WINDOWS:
                    raise RuntimeError("Disponível só no Windows")
                from epson_usb.backends.usbprint_win import WindowsUsbPrintTransport

                t = WindowsUsbPrintTransport(alvo)
                t.open()
            else:
                t = alvo
            impressora = EpsonUsbPrinter(transport=t, timeouts=Timeouts())
            bruto = impressora.request(status_frame()) or b""
            r = parse_st2(bruto)
            r["bruto"] = bruto.hex()
            if r["erro"] is None:
                return r
            erros.append(r["erro"])
        except Exception as e:  # porta ocupada, impressora não fala D4, etc.
            erros.append(f"{type(e).__name__}: {e}")
        finally:
            if impressora is not None:
                try:
                    impressora.close()
                except Exception:
                    pass
    return {"tintas": [], "status": None, "erro": "; ".join(erros) or "sem resposta", "bruto": ""}
