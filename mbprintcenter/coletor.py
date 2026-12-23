"""Coletor: junta spooler, registro de impressões e SNMP num estado único para a tela."""

from __future__ import annotations

import logging
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import manutencao, snmp, spooler_events, tinta_usb, usb_devices, windows_printers
from .store import Store

INTERVALO = 30  # segundos entre leituras do spooler/eventos
INTERVALO_REDE = 120  # segundos entre leituras SNMP
INTERVALO_TINTA_USB = 300  # segundos entre perguntas de tinta às Epson USB
EPSON_VID = 0x04B8
log = logging.getLogger("mbprintcenter.coletor")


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
        self._usb: list[dict] | None = None  # None = não deu para ler a USB
        self._todas: list[dict] = []  # inclui as virtuais (PDF, XPS...), para o diagnóstico
        self._erros: dict[str, str] = {}
        self._usb_tinta: dict[str, dict] = {}  # nome da impressora -> última leitura
        self._ultima_tinta_usb: dict[str, float] = {}

    # ------------------------------------------------------------ ciclo
    def iniciar(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="coletor", daemon=True)
        self._thread.start()

    def parar(self) -> None:
        self._parar.set()
        self._acordar.set()

    def atualizar_agora(self) -> None:
        self._ultima_rede = 0.0
        self._ultima_tinta_usb.clear()
        self._acordar.set()

    def _loop(self) -> None:
        while not self._parar.is_set():
            try:
                self.ler_uma_vez()
            except Exception as e:  # nunca deixa o coletor morrer
                log.exception("erro no coletor")
                self._erro("coletor", e)
            self._acordar.wait(INTERVALO)
            self._acordar.clear()

    def _erro(self, etapa: str, e: Exception) -> None:
        texto = f"{datetime.now():%d/%m %H:%M:%S} {etapa}: {type(e).__name__}: {e}"
        with self._lock:
            self._erros[etapa] = texto
        self.store.set_meta("ultimo_erro", texto)

    def _ok(self, etapa: str) -> None:
        with self._lock:
            self._erros.pop(etapa, None)

    def ler_uma_vez(self, forcar_rede: bool = False) -> None:
        """Cada etapa é independente: se uma falha, as outras continuam e o erro aparece na tela."""
        try:
            todas = self.fonte.impressoras_todas()
            impressoras = [p for p in todas if p["conexao"] != "virtual"]
            self._ok("impressoras")
            with self._lock:
                self._impressoras = impressoras
                self._todas = todas
        except Exception as e:
            log.exception("erro ao listar impressoras")
            self._erro("impressoras", e)
            with self._lock:
                impressoras = list(self._impressoras)

        try:
            nomes = [p["nome"] for p in impressoras]
            self.store.gravar_eventos(self.fonte.eventos(self.store.ultimo_record_id(), nomes))
            self._ok("registro")
        except Exception as e:
            log.exception("erro ao ler o registro de impressões")
            self._erro("registro", e)
        try:
            log_ativo = self.fonte.log_ativo()
        except Exception:
            log_ativo = None

        try:
            usb = self.fonte.usb()
            self._ok("usb")
        except Exception as e:
            log.exception("erro ao ler a USB")
            self._erro("usb", e)
            usb = None

        with self._lock:
            self._usb = usb
            self._log_ativo = log_ativo
            self._ultima_leitura = datetime.now().strftime("%H:%M:%S")

        agora = time.monotonic()
        if forcar_rede or agora - self._ultima_rede >= INTERVALO_REDE:
            self._ultima_rede = agora
            try:
                self._ler_rede(impressoras)
                self._ok("rede")
            except Exception as e:
                log.exception("erro na leitura de rede")
                self._erro("rede", e)
        if usb is not None:
            try:
                self._ler_tinta_usb(impressoras, usb, forcar_rede)
                self._ok("tinta_usb")
            except Exception as e:
                log.exception("erro na leitura de tinta USB")
                self._erro("tinta_usb", e)

    def _ler_tinta_usb(self, impressoras: list[dict], usb: list[dict], forcar: bool, so: str | None = None) -> None:
        """Pergunta a tinta às Epson USB paradas (sem trabalho na fila)."""
        cfg = self.store.configs()
        por_porta = {(d.get("porta") or "").upper(): d for d in usb}
        agora = time.monotonic()
        for p in impressoras:
            if p["conexao"] != "usb" or (so and p["nome"] != so):
                continue
            if not cfg.get(p["nome"], {}).get("tinta_usb", 1):
                continue
            d = por_porta.get((p.get("porta") or "").upper())
            if not d or d.get("vid") != EPSON_VID or p.get("trabalhos_na_fila"):
                continue
            if not forcar and agora - self._ultima_tinta_usb.get(p["nome"], -1e9) < INTERVALO_TINTA_USB:
                continue
            if not manutencao.LOCK_USB.acquire(timeout=1):
                continue  # a tela Manutenção está usando o canal USB
            try:
                self._ultima_tinta_usb[p["nome"]] = agora
                r = self.fonte.tinta_usb(d["caminho"])
            finally:
                manutencao.LOCK_USB.release()
            r["lido_em"] = datetime.now().strftime("%d/%m %H:%M")
            with self._lock:
                antigo = self._usb_tinta.get(p["nome"])
                # Se a leitura falhou, mantém os últimos níveis bons e mostra o erro.
                if r.get("erro") and antigo and antigo.get("tintas"):
                    r = {**antigo, "erro": r["erro"], "bruto": r.get("bruto", "")}
                self._usb_tinta[p["nome"]] = r

    def ler_tinta_agora(self, nome: str) -> dict:
        with self._lock:
            impressoras = list(self._impressoras)
            usb = self._usb
        if usb is None:
            return {"erro": "não foi possível ler os dispositivos USB"}
        self._ler_tinta_usb(impressoras, usb, True, so=nome)
        with self._lock:
            return dict(self._usb_tinta.get(nome) or {"erro": "esta impressora não é uma Epson USB livre agora (ou tem trabalho na fila)"})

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

    # ------------------------------------------------------- manutenção
    def manutencao_lista(self) -> list[dict]:
        with self._lock:
            impressoras = [dict(p) for p in self._impressoras]
            usb = list(self._usb or [])
        cfg = self.store.configs()
        out = []
        for p in impressoras:
            d = next((x for x in usb if (x.get("porta") or "").upper() == (p.get("porta") or "").upper()), None)
            modelo_usb = " ".join(x for x in ((d or {}).get("fabricante"), (d or {}).get("modelo")) if x)
            textos = (p.get("driver") or "", p.get("nome") or "", modelo_usb)
            modelo = manutencao.achar_modelo(*textos)
            epson = any("EPSON" in (t or "").upper() for t in textos) or (d or {}).get("vid") == 0x04B8
            ip = (cfg.get(p["nome"], {}).get("ip") or p.get("ip") or "").strip()
            canal = "usb" if (p.get("conexao") == "usb" and d) else ("rede" if p.get("conexao") == "rede" and ip else "")
            out.append({
                "nome": p["nome"],
                "apelido": cfg.get(p["nome"], {}).get("apelido") or "",
                "driver": p.get("driver") or "",
                "conexao": p.get("conexao"),
                "codigo": manutencao.codigo_do_modelo(*textos),
                "modelo": modelo,
                "epson": epson,
                "suportado": bool(modelo),
                "canal": canal,
                "fila": int(p.get("trabalhos_na_fila") or 0),
                "backups": manutencao.listar_backups(p["nome"])[:5],
            })
        return out

    def _abrir_manutencao(self, nome: str):
        item = next((x for x in self.manutencao_lista() if x["nome"] == nome), None)
        if item is None:
            raise ValueError("impressora desconhecida")
        if not item["suportado"]:
            raise ValueError("este modelo não está na base aberta de reset; use a ferramenta da marca")
        if not item["canal"]:
            raise ValueError("impressora sem caminho de comunicação (USB desligado ou sem IP)")
        if item["fila"]:
            raise ValueError("há trabalhos na fila desta impressora; espere terminar")
        cfg = manutencao.modelos()[item["modelo"]]
        with self._lock:
            p = next((dict(x) for x in self._impressoras if x["nome"] == nome), {})
            d = next((x for x in (self._usb or []) if (x.get("porta") or "").upper() == (p.get("porta") or "").upper()), None)
        c = self.store.configs().get(nome, {})
        ip = (c.get("ip") or p.get("ip") or "").strip()
        con = self.fonte.conexao_manutencao(p, d if item["canal"] == "usb" else None, cfg, ip if item["canal"] == "rede" else "", c.get("comunidade") or "public")
        return item, cfg, con

    def _com_manutencao(self, nome: str, acao):
        item, cfg, con = None, None, None
        if not manutencao.LOCK_USB.acquire(timeout=20):
            raise RuntimeError("o canal da impressora está ocupado; tente de novo")
        try:
            item, cfg, con = self._abrir_manutencao(nome)
            r = acao(item, cfg, con)
            r.setdefault("modelo", item["modelo"])
            return r
        finally:
            if con is not None:
                con.fechar()
            manutencao.LOCK_USB.release()

    def manutencao_ler(self, nome: str) -> dict:
        return self._com_manutencao(nome, lambda item, cfg, con: {"ok": True, **manutencao.ler_tudo(con, cfg)})

    def manutencao_resetar(self, nome: str) -> dict:
        def acao(item, cfg, con):
            r = manutencao.resetar(con, cfg, item["modelo"], nome)
            log.warning("reset de almofada em %s (%s): %s", nome, item["modelo"], {k: r.get(k) for k in ("ok", "erro", "backup", "gravadas")})
            if r.get("ok"):
                self.store.marcar(nome, "almofada_em")
            return r

        return self._com_manutencao(nome, acao)

    def manutencao_restaurar(self, nome: str, arquivo: str) -> dict:
        validos = {b["arquivo"] for b in manutencao.listar_backups(nome)}
        if arquivo not in validos:
            raise ValueError("backup não encontrado para esta impressora")

        def acao(item, cfg, con):
            r = manutencao.restaurar(con, cfg, arquivo)
            log.warning("restauração de backup em %s: %s", nome, r)
            return r

        return self._com_manutencao(nome, acao)

    # ----------------------------------------------------------- estado
    def estado(self) -> dict:
        """Nunca falha: se algo quebrar, devolve ao menos a lista do Windows e o erro."""
        try:
            return self._estado()
        except Exception as e:
            log.exception("erro ao montar o estado")
            with self._lock:
                todas = [{k: x.get(k) for k in ("nome", "porta", "driver", "conexao")} for x in self._todas]
                ultima = self._ultima_leitura
                erros = list(self._erros.values())
            vazio = {k: {"paginas": 0, "trabalhos": 0, "erros": 0, "cancelados": 0} for k in ("dia", "semana", "mes")}
            impressoras = []
            for x in self._todas:
                if x.get("conexao") == "virtual":
                    continue
                impressoras.append({**x, "online": not x.get("offline"), "tintas": [], "fila": [], "contagens": vazio,
                                    "precisa_recarga": False, "almofada": None, "alerta_min": 20,
                                    "apelido": "", "tipo_tinta": "", "ml_tanque": "", "textos": x.get("textos") or []})
            return {
                "impressoras": impressoras,
                "alertas": [],
                "resumo": {"total": len(impressoras), "online": sum(1 for p in impressoras if p["online"]),
                           "paginas": {"dia": 0, "semana": 0, "mes": 0}, "erros_dia": 0, "recarga": 0},
                "sem_driver": [],
                "todas_impressoras": todas,
                "erros": erros + [f"montar a tela: {type(e).__name__}: {e}"],
                "usb_ok": False,
                "log_ativo": None,
                "ultima_leitura": ultima,
                "computador": socket.gethostname(),
                "ultimo_erro": "",
            }

    def _estado(self) -> dict:
        with self._lock:
            impressoras = [dict(p) for p in self._impressoras]
            rede = dict(self._rede)
            usb = list(self._usb) if self._usb is not None else None
            usb_tinta = dict(self._usb_tinta)
            log = self._log_ativo
            ultima = self._ultima_leitura
            todas = [{k: x.get(k) for k in ("nome", "porta", "driver", "conexao")} for x in self._todas]
            erros_coletor = list(self._erros.values())
        cfg = self.store.configs()
        contagens = self.store.contagens()
        vazio = {"paginas": 0, "trabalhos": 0, "erros": 0, "cancelados": 0}
        alertas = []
        erros_tela = []
        for p in impressoras:
            try:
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
                elif p["conexao"] == "usb" and usb is not None:
                    # Igual ao Painel de Controle: só está online se o aparelho estiver presente na USB.
                    d = next((x for x in usb if (x.get("porta") or "").upper() == (p.get("porta") or "").upper()), None)
                    p["online"] = d is not None
                    p["usb_presente"] = d is not None
                    if d:
                        p["modelo_usb"] = " ".join(x for x in (d.get("fabricante"), d.get("modelo")) if x)
                    if d is None and "Offline" not in p["textos"]:
                        p["textos"] = ["Desligada ou cabo USB desconectado"]
                    t = usb_tinta.get(p["nome"])
                    if t:
                        if t.get("tintas"):
                            p["tintas"] = t["tintas"]
                        p["leitura_usb"] = {k: t.get(k) for k in ("status", "erro", "lido_em")}
                        if d and t.get("status") and t["status"] not in ("Pronta",):
                            p["textos"] = [t["status"]] + [x for x in p["textos"] if x != "Pronta"]
                else:
                    p["online"] = not p.get("offline")
                p["ml_tanque"] = c.get("ml_tanque") or ""
                p["tinta_usb"] = int(c.get("tinta_usb") if c.get("tinta_usb") is not None else 1)
                p["rendimento_preto"] = int(c.get("rendimento_preto") or 0)
                p["rendimento_cor"] = int(c.get("rendimento_cor") or 0)
                p["limite_almofada"] = int(c.get("limite_almofada") or 0)
                p["recarga_em"] = c.get("recarga_em") or ""
                p["almofada_em"] = c.get("almofada_em") or ""
                p["tinta_estimada"] = False
                if not p["tintas"] and (p["rendimento_preto"] or p["rendimento_cor"]):
                    pag = self.store.paginas_desde(p["nome"], p["recarga_em"])
                    p["paginas_desde_recarga"] = pag
                    p["tinta_estimada"] = True

                    def resto(rend):
                        return max(0, round(100 - pag * 100 / rend)) if rend else None

                    p["tintas"] = [
                        {"cor": cor, "descricao": desc + " (estimado)", "percentual": resto(rend), "tipo": "tinta", "estimado": True}
                        for cor, desc, rend in (("K", "Preto", p["rendimento_preto"]), ("C", "Ciano", p["rendimento_cor"]), ("M", "Magenta", p["rendimento_cor"]), ("Y", "Amarelo", p["rendimento_cor"]))
                        if rend
                    ]
                p["almofada"] = None
                if p["limite_almofada"]:
                    pag = self.store.paginas_desde(p["nome"], p["almofada_em"])
                    p["almofada"] = {"paginas": pag, "limite": p["limite_almofada"], "percentual": min(100, round(pag * 100 / p["limite_almofada"]))}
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
                            "tipo_alerta": "tinta",
                            "tinta": p["tipo_tinta"],
                        }
                    )
                if p["almofada"] and p["almofada"]["percentual"] >= 90:
                    alertas.append(
                        {"nivel": "recarga", "impressora": p["nome"], "texto": f"{nome_exib}: almofada em {p['almofada']['percentual']}% ({p['almofada']['paginas']} de {p['almofada']['limite']} páginas)"}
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

            except Exception as e:
                log.exception("erro ao montar %s", p.get("nome"))
                erros_tela.append(f"{p.get('nome')}: {type(e).__name__}: {e}")
                p.setdefault("online", not p.get("offline"))
                p.setdefault("tintas", [])
                p.setdefault("fila", [])
                p.setdefault("precisa_recarga", False)
                p.setdefault("almofada", None)
                p.setdefault("alerta_min", 20)
                p.setdefault("contagens", {k: dict(vazio) for k in ("dia", "semana", "mes")})
                for k in ("apelido", "tipo_tinta", "ml_tanque"):
                    p.setdefault(k, "")

        sem_driver = []
        if usb is not None:
            portas_em_uso = {(p.get("porta") or "").upper() for p in impressoras}
            vistos = set()
            for d in usb:
                if (d.get("porta") or "").upper() in portas_em_uso or d["raiz"] in vistos:
                    continue
                vistos.add(d["raiz"])
                sem_driver.append({**{k: d.get(k) for k in ("porta", "fabricante", "modelo", "descricao", "vid", "pid")}, **usb_devices.link_driver(d.get("fabricante") or "", d.get("modelo") or "")})
        if sem_driver:
            alertas.insert(0, {"nivel": "aviso", "impressora": "", "texto": f"{len(sem_driver)} impressora(s) ligada(s) na USB sem driver instalado"})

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
            "sem_driver": sem_driver,
            "todas_impressoras": todas,
            "erros": erros_coletor + erros_tela,
            "usb_ok": usb is not None,
            "log_ativo": log,
            "ultima_leitura": ultima,
            "computador": socket.gethostname(),
            "ultimo_erro": self.store.meta("ultimo_erro"),
        }


class FonteWindows:
    """Leituras reais do Windows e da rede."""

    def impressoras_todas(self):
        return windows_printers.listar_impressoras(incluir_virtuais=True)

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

    def usb(self):
        if not usb_devices.IS_WINDOWS:
            return None
        return usb_devices.listar_usb()

    def tinta_usb(self, caminho):
        return tinta_usb.ler_status_epson(caminho)

    def pagina_teste(self, nome):
        windows_printers.imprimir_pagina_teste(nome)

    def conexao_manutencao(self, impressora, dispositivo_usb, cfg, ip, comunidade):
        if dispositivo_usb:
            return manutencao.ConexaoUsb(dispositivo_usb["caminho"], cfg)
        if ip:
            return manutencao.ConexaoRede(ip, cfg, comunidade)
        raise ConnectionError("sem USB e sem IP")

    def ativar_log(self):
        spooler_events.ativar_log()
