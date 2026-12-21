"""Coletor: junta spooler, registro de impressões e SNMP num estado único para a tela."""

from __future__ import annotations

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import snmp, spooler_events, windows_printers
from .store import Store

INTERVALO = 30  # segundos entre leituras do spooler/eventos
INTERVALO_REDE = 120  # segundos entre leituras SNMP


def porta_aberta(host: str, portas=(9100, 631, 80, 443), timeout: float = 1.0) -> bool:
    for p in portas:
        try:
            with socket.create_connection((host, p), timeout=timeout):
                return True
        except OSError:
            continue
    return False


class Coletor:
    def __init__(self, store: Store, fonte=None):
        """`fonte` permite trocar as leituras do Windows (modo demonstração e testes)."""
        self.store = store
        self.fonte = fonte or FonteWindows()
        self._lock = threading.Lock()
        self._impressoras: list[dict] = []
        self._rede: dict[str, dict] = {}  # nome -> {online, snmp, lido_em}
        self._ultima_leitura: str = ""
        self._log_ativo: bool | None = None
        self._parar = threading.Event()
        self._acordar = threading.Event()
        self._thread: threading.Thread | None = None
        self._ultima_rede = 0.0

    # ------------------------------------------------------------ ciclo
    def iniciar(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="coletor", daemon=True)
        self._thread.start()

    def parar(self) -> None:
        self._parar.set()
        self._acordar.set()

    def atualizar_agora(self) -> None:
        self._ultima_rede = 0.0
        self._acordar.set()

    def _loop(self) -> None:
        while not self._parar.is_set():
            try:
                self.ler_uma_vez()
            except Exception as e:  # nunca deixa o coletor morrer
                self.store.set_meta("ultimo_erro", f"{datetime.now():%d/%m %H:%M} {e!r}")
            self._acordar.wait(INTERVALO)
            self._acordar.clear()

    def ler_uma_vez(self, forcar_rede: bool = False) -> None:
        impressoras = self.fonte.impressoras()
        nomes = [p["nome"] for p in impressoras]
        novos = self.fonte.eventos(self.store.ultimo_record_id(), nomes)
        self.store.gravar_eventos(novos)
        log = self.fonte.log_ativo()

        agora = time.monotonic()
        if forcar_rede or agora - self._ultima_rede >= INTERVALO_REDE:
            self._ultima_rede = agora
            self._ler_rede(impressoras)

        with self._lock:
            self._impressoras = impressoras
            self._log_ativo = log
            self._ultima_leitura = datetime.now().strftime("%H:%M:%S")

    def _ler_rede(self, impressoras: list[dict]) -> None:
        cfg = self.store.configs()
        alvos = []
        for p in impressoras:
            c = cfg.get(p["nome"], {})
            ip = (c.get("ip") or p.get("ip") or "").strip()
            if p["conexao"] == "rede" and ip:
                alvos.append((p["nome"], ip, c.get("comunidade") or "public"))

        def ler(alvo):
            nome, ip, com = alvo
            try:
                info = self.fonte.snmp(ip, com)
                return nome, {"online": True, "snmp": info, "ip": ip}
            except Exception:
                return nome, {"online": self.fonte.alcancavel(ip), "snmp": None, "ip": ip}

        resultados = {}
        if alvos:
            with ThreadPoolExecutor(max_workers=min(8, len(alvos))) as ex:
                for nome, r in ex.map(ler, alvos):
                    resultados[nome] = r
        with self._lock:
            self._rede = resultados

    # ----------------------------------------------------------- estado
    def estado(self) -> dict:
        with self._lock:
            impressoras = [dict(p) for p in self._impressoras]
            rede = dict(self._rede)
            log = self._log_ativo
            ultima = self._ultima_leitura
        cfg = self.store.configs()
        contagens = self.store.contagens()
        vazio = {"paginas": 0, "trabalhos": 0, "erros": 0, "cancelados": 0}
        alertas = []
        for p in impressoras:
            c = cfg.get(p["nome"], {})
            p["apelido"] = c.get("apelido") or ""
            p["tipo_tinta"] = c.get("tipo_tinta") or ""
            p["alerta_min"] = int(c.get("alerta_min") if c.get("alerta_min") is not None else 20)
            if c.get("ip"):
                p["ip"] = c["ip"]
            r = rede.get(p["nome"])
            p["tintas"] = []
            p["contador_interno"] = None
            p["modelo_rede"] = ""
            if r is not None:
                p["online"] = bool(r["online"])
                if r.get("snmp"):
                    s = r["snmp"]
                    p["tintas"] = [t for t in s.get("suprimentos", []) if t.get("tipo") == "tinta"]
                    p["descarte"] = [t for t in s.get("suprimentos", []) if t.get("tipo") == "descarte"]
                    p["contador_interno"] = s.get("contador_paginas")
                    p["modelo_rede"] = s.get("descricao") or ""
            else:
                p["online"] = not p.get("offline")
            p["contagens"] = contagens.get(p["nome"]) or {k: dict(vazio) for k in ("dia", "semana", "mes")}
            p["fila"] = self.fonte.fila(p["nome"]) if p.get("trabalhos_na_fila") else []
            nome_exib = p["apelido"] or p["nome"]
            baixas = [t for t in p["tintas"] if t.get("percentual") is not None and t["percentual"] <= p["alerta_min"]]
            p["precisa_recarga"] = bool(baixas)
            for t in baixas:
                alertas.append(
                    {
                        "nivel": "recarga",
                        "impressora": p["nome"],
                        "texto": f"{nome_exib}: {t['descricao'] or t['cor']} em {t['percentual']}%",
                        "tinta": p["tipo_tinta"],
                    }
                )
            if not p["online"]:
                alertas.append({"nivel": "offline", "impressora": p["nome"], "texto": f"{nome_exib} está offline"})
            elif p.get("erro"):
                alertas.append(
                    {"nivel": "erro", "impressora": p["nome"], "texto": f"{nome_exib}: {', '.join(p['textos'])}"}
                )
            for j in p["fila"]:
                if j.get("erro"):
                    alertas.append(
                        {"nivel": "erro", "impressora": p["nome"], "texto": f"{nome_exib}: trabalho “{j['documento']}” com {j['status'].lower()}"}
                    )

        tot = {k: sum(p["contagens"][k]["paginas"] for p in impressoras) for k in ("dia", "semana", "mes")}
        erros_dia = sum(p["contagens"]["dia"]["erros"] + p["contagens"]["dia"]["cancelados"] for p in impressoras)
        return {
            "impressoras": impressoras,
            "alertas": alertas,
            "resumo": {
                "total": len(impressoras),
                "online": sum(1 for p in impressoras if p["online"]),
                "paginas": tot,
                "erros_dia": erros_dia,
                "recarga": sum(1 for p in impressoras if p["precisa_recarga"]),
            },
            "log_ativo": log,
            "ultima_leitura": ultima,
            "computador": socket.gethostname(),
            "ultimo_erro": self.store.meta("ultimo_erro"),
        }


class FonteWindows:
    """Leituras reais do Windows e da rede."""

    def impressoras(self):
        return windows_printers.listar_impressoras()

    def eventos(self, depois_de, nomes):
        return spooler_events.ler_eventos(depois_de, nomes)

    def log_ativo(self):
        return spooler_events.log_ativo()

    def fila(self, nome):
        return windows_printers.fila(nome)

    def snmp(self, ip, comunidade):
        return snmp.ler_impressora(ip, comunidade)

    def alcancavel(self, ip):
        return porta_aberta(ip)

    def pagina_teste(self, nome):
        windows_printers.imprimir_pagina_teste(nome)

    def ativar_log(self):
        spooler_events.ativar_log()
