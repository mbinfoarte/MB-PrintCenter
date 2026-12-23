"""Servidor local + janela do MB PrintCenter.

A tela é uma página HTML servida só em 127.0.0.1 e aberta numa janela do
Microsoft Edge em modo aplicativo (sem barra de endereço). Quando a janela
fecha, o programa termina.
"""

from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from . import manutencao
from .coletor import Coletor
from .store import Store, pasta_dados

PORTA_PADRAO = 47631
log = logging.getLogger("mbprintcenter")


def pasta_web() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "mbprintcenter" / "web"


class App:
    def __init__(self, coletor: Coletor, porta: int):
        self.coletor = coletor
        self.porta = porta
        self.token = secrets.token_urlsafe(24)
        self.ultimo_contato = time.monotonic()
        self.sair = threading.Event()
        self.janela = None  # janela nativa (pywebview), quando houver


def criar_handler(app: App):
    web = pasta_web()
    hosts_ok = {f"127.0.0.1:{app.porta}", f"localhost:{app.porta}"}

    class Handler(BaseHTTPRequestHandler):
        server_version = "MBPrintCenter"

        def log_message(self, formato, *args):  # vai para o arquivo de log, sem console
            log.debug("http %s", formato % args)

        def log_error(self, formato, *args):
            log.warning("http %s", formato % args)
            pass

        # --------------------------------------------------------- util
        def _json(self, dados, status=200):
            # ensure_ascii=True: um nome com caractere estranho vindo do Windows não quebra a resposta.
            corpo = json.dumps(dados, ensure_ascii=True, default=str).encode("ascii")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def _host_ok(self) -> bool:
            return self.headers.get("Host", "") in hosts_ok

        def _corpo(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 100_000:
                return {}
            try:
                return json.loads(self.rfile.read(n).decode("utf-8"))
            except ValueError:
                return {}

        # ---------------------------------------------------------- GET
        def do_GET(self):
            try:
                return self._get()
            except Exception as e:
                # Nunca derruba a conexão sem resposta: a tela mostra o erro.
                log.exception("erro em GET %s", self.path)
                try:
                    return self._json({"erro": f"{type(e).__name__}: {e}", "detalhe": traceback.format_exc()[-3000:]}, 500)
                except Exception:
                    return None

        def _get(self):
            if not self._host_ok():
                log.warning("host recusado: %r", self.headers.get("Host"))
                return self._json({"erro": "host"}, 403)
            url = urlparse(self.path)
            q = parse_qs(url.query)
            app.ultimo_contato = time.monotonic()
            if url.path == "/api/ping":
                return self._json({"ok": True, "app": "MBPrintCenter", "versao": __version__})
            if url.path.startswith("/api/") and self.headers.get("X-MB-Token") != app.token:
                log.warning("token recusado em %s", url.path)
                return self._json({"erro": "token"}, 403)
            if url.path == "/api/estado":
                return self._json(app.coletor.estado())
            if url.path == "/api/manutencao":
                return self._json({"impressoras": app.coletor.manutencao_lista(), "modelos_na_base": len(manutencao.modelos())})
            if url.path == "/api/historico":
                imp = (q.get("impressora") or [None])[0]
                dias = int((q.get("dias") or ["30"])[0])
                return self._json(
                    {
                        "por_dia": app.coletor.store.por_dia(imp, dias),
                        "recentes": app.coletor.store.recentes(imp, 150),
                    }
                )
            return self._estatico(url.path)

        def _estatico(self, caminho: str):
            if caminho in ("", "/"):
                caminho = "/index.html"
            alvo = (web / caminho.lstrip("/")).resolve()
            if not str(alvo).startswith(str(web.resolve())) or not alvo.is_file():
                self.send_error(404)
                return
            dados = alvo.read_bytes()
            if alvo.name == "index.html":
                dados = dados.replace(b"__MB_TOKEN__", app.token.encode()).replace(b"__MB_VERSAO__", __version__.encode())
            tipo = mimetypes.guess_type(alvo.name)[0] or "application/octet-stream"
            if alvo.suffix == ".woff2":
                tipo = "font/woff2"
            self.send_response(200)
            self.send_header("Content-Type", tipo + ("; charset=utf-8" if tipo.startswith("text/") or tipo.endswith("javascript") else ""))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)

        # --------------------------------------------------------- POST
        def do_POST(self):
            if not self._host_ok() or self.headers.get("X-MB-Token") != app.token:
                return self._json({"erro": "proibido"}, 403)
            app.ultimo_contato = time.monotonic()
            url = urlparse(self.path)
            corpo = self._corpo()
            try:
                if url.path == "/api/config":
                    nome = str(corpo.get("impressora") or "")
                    if not nome:
                        return self._json({"erro": "impressora não informada"}, 400)
                    salvo = app.coletor.store.salvar_config(nome, corpo)
                    app.coletor.atualizar_agora()
                    return self._json({"ok": True, "config": salvo})
                if url.path == "/api/atualizar":
                    app.coletor.atualizar_agora()
                    return self._json({"ok": True})
                if url.path == "/api/teste":
                    nomes = {p["nome"] for p in app.coletor.estado()["impressoras"]}
                    nome = str(corpo.get("impressora") or "")
                    if nome not in nomes:
                        return self._json({"erro": "impressora desconhecida"}, 400)
                    app.coletor.fonte.pagina_teste(nome)
                    return self._json({"ok": True})
                if url.path == "/api/marcar":
                    nome = str(corpo.get("impressora") or "")
                    if not nome:
                        return self._json({"erro": "impressora não informada"}, 400)
                    salvo = app.coletor.store.marcar(nome, str(corpo.get("marca") or ""))
                    return self._json({"ok": True, "config": salvo})
                if url.path == "/api/ler-tinta":
                    return self._json(app.coletor.ler_tinta_agora(str(corpo.get("impressora") or "")))
                if url.path == "/api/salvar-diagnostico":
                    caminho = salvar_diagnostico(app.coletor, str(corpo.get("impressora") or ""))
                    return self._json({"ok": True, "arquivo": str(caminho)})
                if url.path in ("/api/manut/ler", "/api/manut/resetar", "/api/manut/restaurar"):
                    nome = str(corpo.get("impressora") or "")
                    try:
                        if url.path == "/api/manut/ler":
                            return self._json(app.coletor.manutencao_ler(nome))
                        if url.path == "/api/manut/resetar":
                            if str(corpo.get("confirmacao") or "").strip().upper() != "RESETAR":
                                return self._json({"erro": "digite RESETAR para confirmar"}, 400)
                            return self._json(app.coletor.manutencao_resetar(nome))
                        return self._json(app.coletor.manutencao_restaurar(nome, str(corpo.get("arquivo") or "")))
                    except (ValueError, RuntimeError, ConnectionError, OSError) as e:
                        return self._json({"ok": False, "erro": str(e)}, 400)
                if url.path == "/api/ativar-log":
                    app.coletor.fonte.ativar_log()
                    return self._json({"ok": True})
                if url.path == "/api/sair":
                    self._json({"ok": True})
                    app.sair.set()
                    if app.janela is not None:
                        threading.Timer(0.3, app.janela.destroy).start()
                    return None
            except Exception as e:
                log.exception("erro em POST %s", self.path)
                return self._json({"erro": f"{type(e).__name__}: {e}", "detalhe": traceback.format_exc()[-3000:]}, 500)
            return self._json({"erro": "não encontrado"}, 404)

    return Handler


def salvar_diagnostico(coletor: Coletor, impressora: str) -> Path:
    """Grava num arquivo tudo o que o programa sabe (inclui a resposta crua da impressora) e abre a pasta."""
    from datetime import datetime

    estado = coletor.estado()
    with coletor._lock:
        usb_tinta = dict(coletor._usb_tinta)
        usb = coletor._usb
    dados = {
        "versao": __version__,
        "quando": datetime.now().isoformat(timespec="seconds"),
        "impressora": impressora,
        "estado": estado,
        "usb": usb,
        "leituras_usb": usb_tinta,
    }
    pasta = pasta_dados() / "diagnosticos"
    pasta.mkdir(parents=True, exist_ok=True)
    nome = "".join(c if c.isalnum() else "_" for c in (impressora or "geral"))[:40]
    arquivo = pasta / f"diagnostico-{nome}-{datetime.now():%Y%m%d-%H%M%S}.json"
    arquivo.write_text(json.dumps(dados, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    if sys.platform == "win32":
        subprocess.Popen(["explorer.exe", "/select,", str(arquivo)])
    return arquivo


# ------------------------------------------------------------------ janela


def achar_edge() -> str | None:
    candidatos = []
    for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            candidatos.append(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    for c in candidatos:
        if c.is_file():
            return str(c)
    return shutil.which("msedge") or shutil.which("msedge.exe")


def abrir_janela(url: str) -> subprocess.Popen | None:
    edge = achar_edge()
    if edge:
        perfil = pasta_dados() / "janela"
        return subprocess.Popen(
            [
                edge,
                f"--app={url}",
                f"--user-data-dir={perfil}",
                "--window-size=1440,920",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-features=Translate",
            ]
        )
    webbrowser.open(url)
    return None


def ja_rodando(porta: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{porta}/api/ping", timeout=1) as r:
            return json.loads(r.read()).get("app") == "MBPrintCenter"
    except Exception:
        return False


# -------------------------------------------------------------- diagnóstico


def pasta_area_de_trabalho() -> Path:
    if sys.platform == "win32":
        try:
            import ctypes

            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Desktop"


def testar_http(coletor: Coletor) -> dict:
    """Sobe o servidor numa porta livre e faz o mesmo caminho da tela: página, depois /api/estado."""
    res: dict = {}
    app = App(coletor, 0)
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), criar_handler(app))
    app.porta = servidor.server_address[1]
    servidor.RequestHandlerClass = criar_handler(app)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{app.porta}"
    sem_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        for nome, caminho, cab in (
            ("pagina", "/", {}),
            ("ping", "/api/ping", {}),
            ("estado", "/api/estado", {"X-MB-Token": app.token}),
        ):
            t0 = time.monotonic()
            try:
                with sem_proxy.open(urllib.request.Request(base + caminho, headers=cab), timeout=60) as r:
                    corpo = r.read()
                    res[nome] = {"status": r.status, "bytes": len(corpo), "segundos": round(time.monotonic() - t0, 2)}
                    if nome == "estado":
                        e = json.loads(corpo)
                        res[nome]["impressoras"] = len(e.get("impressoras", []))
                        res[nome]["todas"] = len(e.get("todas_impressoras", []))
            except Exception as ex:
                det = ""
                if hasattr(ex, "read"):
                    try:
                        det = ex.read().decode("utf-8", "replace")[:3000]
                    except Exception:
                        pass
                res[nome] = {"erro": f"{type(ex).__name__}: {ex}", "detalhe": det, "segundos": round(time.monotonic() - t0, 2)}
    finally:
        servidor.shutdown()
    return res


def quem_esta_na_porta(porta: int) -> dict:
    try:
        sem_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with sem_proxy.open(f"http://127.0.0.1:{porta}/api/ping", timeout=2) as r:
            return {"responde": True, "resposta": r.read().decode("utf-8", "replace")[:300]}
    except Exception as e:
        return {"responde": False, "erro": f"{type(e).__name__}: {e}"}


def diagnostico(arquivo: str, demo: bool) -> int:
    """Lê tudo uma vez e grava um JSON (usado no teste automático e para suporte).

    Com ARQUIVO = "area-de-trabalho", grava na Área de Trabalho e abre no Bloco de Notas."""
    import tempfile

    abrir = arquivo.lower() in ("area-de-trabalho", "desktop")
    if abrir:
        from datetime import datetime

        arquivo = str(pasta_area_de_trabalho() / f"MBPrintCenter-diagnostico-{datetime.now():%Y%m%d-%H%M%S}.json")
    resultado: dict = {
        "versao": __version__,
        "plataforma": sys.platform,
        "windows": " ".join(str(x) for x in (sys.getwindowsversion() if sys.platform == "win32" else ())),
        "proxy": {k: v for k, v in os.environ.items() if "proxy" in k.lower()},
        "porta_padrao": quem_esta_na_porta(PORTA_PADRAO),
    }
    try:
        db = Path(tempfile.mkdtemp(prefix="mbpc-diag-")) / "diag.db"
        store = Store(db)
        fonte = None
        if demo:
            from .demo import FonteDemo

            fonte = FonteDemo()
        c = Coletor(store, fonte)
        c.ler_uma_vez(forcar_rede=True)
        resultado["estado"] = c.estado()
        resultado["http"] = testar_http(c)
        resultado["janela_nativa"] = testar_janela_nativa()
        resultado["ok"] = True
    except Exception:
        resultado["ok"] = False
        resultado["erro"] = traceback.format_exc()
    try:
        resultado["log_recente"] = (pasta_dados() / "mbprintcenter.log").read_text(encoding="utf-8", errors="replace")[-8000:]
    except Exception:
        pass
    Path(arquivo).write_text(json.dumps(resultado, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    if abrir and sys.platform == "win32":
        subprocess.Popen(["notepad.exe", arquivo])
    return 0 if resultado["ok"] else 1


# ---------------------------------------------------------------- principal


def configurar_log() -> Path:
    arquivo = pasta_dados() / "mbprintcenter.log"
    try:
        if arquivo.exists() and arquivo.stat().st_size > 2_000_000:
            arquivo.replace(arquivo.with_suffix(".log.1"))
    except OSError:
        pass
    logging.basicConfig(
        filename=str(arquivo),
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        encoding="utf-8",
    )
    return arquivo


def janela_nativa(url: str, app: "App | None" = None) -> bool:
    """Abre a tela numa janela própria do Windows (WebView2). Volta quando a janela fecha.

    Devolve False se não deu para abrir (aí quem chamou usa o plano B)."""
    try:
        import webview
    except Exception:
        log.exception("pywebview indisponível")
        return False
    try:
        icone = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "assets" / "icone.ico"
        janela = webview.create_window(
            "MB PrintCenter", url, width=1440, height=920, min_size=(1000, 680), background_color="#050505"
        )
        if app is not None:
            app.janela = janela
        kwargs = {"gui": "edgechromium"} if sys.platform == "win32" else {}
        if icone.is_file():
            kwargs["icon"] = str(icone)
        try:
            webview.start(private_mode=False, storage_path=str(pasta_dados() / "janela"), **kwargs)
        except TypeError:  # versões sem algum parâmetro
            webview.start(**{k: v for k, v in kwargs.items() if k == "gui"})
        return True
    except Exception:
        log.exception("falha ao abrir a janela nativa")
        return False


def testar_janela_nativa() -> str:
    """Confere se a janela própria consegue carregar (pywebview + WebView2), sem abrir nada."""
    try:
        import webview

        if sys.platform == "win32":
            from webview.platforms import winforms  # noqa: F401  (carrega pythonnet e o WebView2)
        return "ok " + getattr(webview, "__version__", "")
    except Exception as e:
        return f"erro: {type(e).__name__}: {e}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="MBPrintCenter")
    ap.add_argument("--demo", action="store_true", help="usa dados de demonstração")
    ap.add_argument("--porta", type=int, default=PORTA_PADRAO)
    ap.add_argument("--sem-janela", action="store_true", help="não abre a janela (só o servidor)")
    ap.add_argument("--navegador", action="store_true", help="abre no navegador em vez da janela própria")
    ap.add_argument("--diagnostico", metavar="ARQUIVO.json", help="lê tudo uma vez, grava o resultado e sai")
    args = ap.parse_args(argv)

    configurar_log()
    log.info("MB PrintCenter %s iniciando (%s)", __version__, " ".join(argv or sys.argv[1:]))

    if args.diagnostico:
        return diagnostico(args.diagnostico, args.demo)

    url = f"http://127.0.0.1:{args.porta}/"
    if ja_rodando(args.porta):
        if not args.sem_janela and (args.navegador or not janela_nativa(url)):
            abrir_janela(url)
        return 0

    if args.demo:
        from .demo import FonteDemo

        store = Store(pasta_dados() / "demo.db")
        if not store.configs():
            from .demo import configurar_demo

            configurar_demo(store)
        coletor = Coletor(store, FonteDemo())
    else:
        coletor = Coletor(Store())
    coletor.iniciar()  # a primeira leitura acontece já, em segundo plano

    app = App(coletor, args.porta)
    servidor = ThreadingHTTPServer(("127.0.0.1", args.porta), criar_handler(app))
    threading.Thread(target=servidor.serve_forever, name="http", daemon=True).start()

    try:
        if not args.sem_janela and not args.navegador and janela_nativa(url, app):
            return 0  # a janela fechou
        janela = None if args.sem_janela else abrir_janela(url)
        aberta_em = time.monotonic()
        while not app.sair.is_set():
            if janela is not None and janela.poll() is not None:
                if time.monotonic() - aberta_em < 15:
                    # O Edge entregou a janela a outro processo: passa a vigiar pela tela.
                    janela = None
                    app.ultimo_contato = time.monotonic()
                    continue
                break
            # Aberto no navegador comum: encerra depois de 10 min sem a tela aberta.
            if janela is None and not args.sem_janela and time.monotonic() - app.ultimo_contato > 600:
                break
            app.sair.wait(1)
    except KeyboardInterrupt:
        pass
    finally:
        coletor.parar()
        servidor.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
