"""Dados de demonstração (rode com --demo). Nada aqui toca impressora de verdade."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from .snmp import cor_do_suprimento

_IMPRESSORAS = [
    {"nome": "EPSON L3250 Series", "porta": "USB001", "driver": "EPSON L3250 Series", "conexao": "usb", "ip": None},
    {"nome": "EPSON WF-C5710 Series", "porta": "IP_192.168.0.25", "driver": "EPSON WF-C5710 Series", "conexao": "rede", "ip": "192.168.0.25"},
    {"nome": "Canon G3110 series", "porta": "USB002", "driver": "Canon G3010 series", "conexao": "usb", "ip": None},
    {"nome": "KONICA MINOLTA bizhub C258", "porta": "192.168.0.40", "driver": "KONICA MINOLTA C368SeriesPCL", "conexao": "rede", "ip": "192.168.0.40"},
    {"nome": "Canon TM-200", "porta": "WSD-6f1c", "driver": "Canon TM-200", "conexao": "rede", "ip": "192.168.0.51"},
]

_TINTAS = {
    "192.168.0.25": [("Black Ink", 64), ("Cyan Ink", 41), ("Magenta Ink", 17), ("Yellow Ink", 72)],
    "192.168.0.40": [("Black Toner", 55), ("Cyan Toner", 80), ("Magenta Toner", 33), ("Yellow Toner", 12)],
}

_DOCS = ["Orçamento.pdf", "Foto 10x15.jpg", "Adesivo logo.png", "Cardápio.pdf", "Boleto.pdf", "Convite.pdf", "Banner A3.pdf"]


class FonteDemo:
    def __init__(self):
        self._eventos = self._gerar()

    def _gerar(self) -> list[dict]:
        rnd = random.Random(42)
        agora = datetime.now(timezone.utc)
        out, rid = [], 1000
        for d in range(45, -1, -1):
            dia = agora - timedelta(days=d)
            for p in _IMPRESSORAS:
                for _ in range(rnd.randint(2, 14)):
                    rid += 1
                    quando = dia.replace(hour=rnd.randint(11, 21), minute=rnd.randint(0, 59), second=rnd.randint(0, 59))
                    if quando > agora:
                        quando = agora - timedelta(minutes=rnd.randint(1, 300))
                    r = rnd.random()
                    tipo, ev = ("impresso", 307) if r < 0.92 else (("erro", 372) if r < 0.96 else ("cancelado", 310))
                    out.append(
                        {
                            "record_id": rid,
                            "evento": ev,
                            "tipo": tipo,
                            "quando": quando.strftime("%Y-%m-%dT%H:%M:%S"),
                            "impressora": p["nome"],
                            "documento": rnd.choice(_DOCS),
                            "usuario": "caixa",
                            "computador": "PC-CAIXA-01",
                            "paginas": rnd.choice([1, 1, 1, 2, 2, 3, 5, 10]) if tipo == "impresso" else 0,
                            "bytes": rnd.randint(20_000, 4_000_000),
                        }
                    )
        return out

    def impressoras(self):
        out = []
        for p in _IMPRESSORAS:
            offline = p["nome"] == "Canon TM-200"
            out.append(
                {
                    **p,
                    "local": "Loja",
                    "comentario": "",
                    "trabalhos_na_fila": 1 if p["nome"].startswith("Canon G3110") else 0,
                    "offline": offline,
                    "erro": False,
                    "textos": ["Offline"] if offline else ["Pronta"],
                }
            )
        return out

    def eventos(self, depois_de, nomes):
        return [e for e in self._eventos if e["record_id"] > depois_de]

    def log_ativo(self):
        return True

    def fila(self, nome):
        if nome.startswith("Canon G3110"):
            return [{"id": 12, "documento": "Adesivo logo.png", "usuario": "caixa", "paginas": 2, "status": "Sem papel", "erro": True}]
        return []

    def snmp(self, ip, comunidade):
        if ip not in _TINTAS:
            raise OSError("sem resposta")
        return {
            "descricao": "Equipamento de demonstração",
            "contador_paginas": 48213 if ip.endswith(".25") else 120554,
            "suprimentos": [
                {"descricao": d, "cor": cor_do_suprimento(d), "percentual": v, "tipo": "tinta"}
                for d, v in _TINTAS[ip]
            ],
        }

    def alcancavel(self, ip):
        return ip in _TINTAS

    def pagina_teste(self, nome):
        pass

    def ativar_log(self):
        pass
