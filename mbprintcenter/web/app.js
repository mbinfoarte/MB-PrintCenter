"use strict";
const TOKEN = document.querySelector('meta[name="mb-token"]').content;
const VERSAO = document.querySelector('meta[name="mb-versao"]').content;
let ESTADO = null;
let FILTRO = "todas";
let TELA = "geral";

const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (n) => (n ?? 0).toLocaleString("pt-BR");

async function api(caminho, corpo) {
  const op = { headers: { "X-MB-Token": TOKEN } };
  if (corpo !== undefined) {
    op.method = "POST";
    op.headers["Content-Type"] = "application/json";
    op.body = JSON.stringify(corpo);
  }
  let r;
  try {
    r = await fetch(caminho, op);
  } catch (e) {
    // Descobre se o programa está no ar ou se só esta chamada falhou.
    let vivo = "o programa não respondeu nem ao teste simples";
    try { const p = await fetch("/api/ping", { cache: "no-store" }); vivo = p.ok ? "o programa está no ar, mas esta leitura falhou" : "teste simples respondeu " + p.status; } catch (e2) {}
    throw new Error(`${e.message} em ${caminho} (${vivo}; endereço ${location.host})`);
  }
  const texto = await r.text();
  let j;
  try { j = JSON.parse(texto); } catch (e) { throw new Error(`resposta inválida (${r.status}) em ${caminho}: ${texto.slice(0, 160)}`); }
  if (!r.ok) throw new Error((j.erro || r.statusText) + (j.detalhe ? " | " + j.detalhe.trim().split("\n").slice(-3).join(" ") : ""));
  return j;
}

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("on");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove("on"), 2600);
}

/* ------------------------------------------------------------ cores */
const COR = { K: "#2B2B2B", PB: "#2B2B2B", MK: "#3A3A3A", C: "#00B7EB", M: "#FF2E93", Y: "#FFE01A", LC: "#7FDBF5", LM: "#FF8CC6", GY: "#8A8A8A", R: "#FF4A4A" };
const NOME_COR = { K: "Preto", PB: "Preto foto", MK: "Preto fosco", C: "Ciano", M: "Magenta", Y: "Amarelo", LC: "Ciano claro", LM: "Magenta claro", GY: "Cinza", R: "Vermelho" };
const corDe = (c) => COR[c] || "#BBBBBB";
// Na barra, o preto precisa aparecer sobre o fundo escuro.
const barraDe = (c) => (["K", "PB", "MK"].includes(c) ? "linear-gradient(90deg,#6b6b6b,#d9d9d9)" : corDe(c));

/* ------------------------------------------------- ícone 3D da impressora */
let _svgId = 0;
function icone3d(p) {
  const id = "g" + _svgId++;
  const ordem = ["K", "C", "M", "Y"];
  const tintas = p.tintas && p.tintas.length ? p.tintas : ordem.map((c) => ({ cor: c, percentual: null }));
  const usar = tintas.slice(0, 4);
  const tanques = usar
    .map((t, i) => {
      const pct = t.percentual == null ? 75 : t.percentual;
      const h = Math.max(2, Math.round((30 * pct) / 100));
      const x = 37 + i * 6;
      return `<rect x="${x}" y="58" width="4" height="30" rx="1" fill="#1a1a1a" stroke="#555" stroke-width=".5"/><rect x="${x}" y="${88 - h}" width="4" height="${h}" rx="1" fill="${corDe(t.cor)}"/>`;
    })
    .join("");
  const luz = p.online ? "#39E58C" : "#FF5A5A";
  const grande = /bizhub|konica|imageprograf|tm-|plotter/i.test(p.nome + " " + p.driver);
  const escala = grande ? 'transform="translate(0,-6) scale(1,1.08)"' : "";
  return `<svg role="img" aria-label="Impressora" width="170" height="122" viewBox="0 0 200 140">
  <defs>
    <linearGradient id="${id}t" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4A4A4A"/><stop offset="1" stop-color="#2C2C2C"/></linearGradient>
    <linearGradient id="${id}f" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2A2A2A"/><stop offset="1" stop-color="#0E0E0E"/></linearGradient>
    <linearGradient id="${id}s" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#1C1C1C"/><stop offset="1" stop-color="#090909"/></linearGradient>
    <radialGradient id="${id}g" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="${p.online ? "#FFD400" : "#FF5A5A"}" stop-opacity=".35"/><stop offset="1" stop-color="#FFD400" stop-opacity="0"/></radialGradient>
  </defs>
  <ellipse cx="100" cy="128" rx="82" ry="9" fill="url(#${id}g)"/>
  <g ${escala}>
  <polygon points="70,30 140,30 150,8 80,8" fill="#F3F3F3" opacity=".92"/>
  <polygon points="28,44 152,44 176,28 52,28" fill="url(#${id}t)" stroke="#FFF" stroke-opacity=".14"/>
  <polygon points="152,44 176,28 176,100 152,118" fill="url(#${id}s)" stroke="#FFF" stroke-opacity=".14"/>
  <rect x="28" y="44" width="124" height="74" rx="3" fill="url(#${id}f)" stroke="#FFF" stroke-opacity=".14"/>
  <rect x="34" y="52" width="26" height="40" rx="3" fill="#000" opacity=".55"/>
  ${tanques}
  <rect x="68" y="86" width="76" height="6" rx="2" fill="#050505"/>
  <polygon points="74,92 138,92 132,112 80,112" fill="#F3F3F3"/>
  <rect x="116" y="52" width="28" height="14" rx="2" fill="#0B0B0B" stroke="#FFD400" stroke-opacity=".5"/>
  <circle cx="146" cy="76" r="2.6" fill="${luz}"/>
  </g></svg>`;
}

const ICONE_USB = `<svg viewBox="0 0 24 24" fill="none" stroke="#FFD400" stroke-width="2" stroke-linecap="round"><path d="M12 2v14M8 6l4-4 4 4M6 12v2a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2v-2M12 16v3"/><circle cx="12" cy="21" r="1.5"/></svg>`;
const ICONE_REDE = `<svg viewBox="0 0 24 24" fill="none" stroke="#FFD400" stroke-width="2" stroke-linecap="round"><path d="M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M12 19.5h.01"/></svg>`;

function conexaoTexto(p) {
  if (p.conexao === "usb") return `${ICONE_USB}USB · ${esc(p.porta)}`;
  if (p.conexao === "rede") return `${ICONE_REDE}Rede · ${esc(p.ip || p.porta)}`;
  if (p.conexao === "compartilhada") return `${ICONE_REDE}Compartilhada`;
  return esc(p.porta);
}

function statusHtml(p) {
  if (!p.online) return `<span class="status off"><i></i>Offline</span>`;
  if (p.erro || (p.fila || []).some((j) => j.erro)) return `<span class="status at"><i></i>Atenção</span>`;
  return `<span class="status on"><i></i>Online</span>`;
}

function motivoSemTinta(p) {
  if (p.conexao === "rede") return p.ip ? "A impressora não informou o nível pela rede." : "Informe o IP em Configurar para ler a tinta.";
  if (p.conexao === "usb") {
    if (!p.online) return "Ligue a impressora para ler a tinta.";
    const l = p.leitura_usb;
    if (l && l.erro) return "Não consegui ler a tinta pela USB. Informe o rendimento do tanque em Configurar para ver o estimado.";
    if (/epson/i.test(p.nome + " " + p.driver + " " + (p.modelo_usb || ""))) return "Lendo a tinta pela USB…";
    return "Esta marca não informa a tinta pela USB. Informe o rendimento do tanque em Configurar para ver o estimado.";
  }
  return "Informe o rendimento do tanque em Configurar para ver o estimado.";
}

function tanquesHtml(p) {
  let html = "";
  if (!p.tintas || !p.tintas.length) {
    html = `<div class="sem-tinta">${motivoSemTinta(p)}</div>`;
  } else {
    html = `<div class="tanques">${p.tintas
      .map((t) => {
        const pct = t.percentual;
        const baixo = pct != null && pct <= p.alerta_min;
        return `<div class="tanque" title="${esc(t.descricao)}"><b style="color:${t.cor === "K" ? "#DDD" : corDe(t.cor)}">${esc(t.cor)}</b><div class="barra"><span style="width:${pct ?? 0}%;background:${barraDe(t.cor)};${baixo ? "box-shadow:0 0 8px #FF5A5A" : ""}"></span></div><span style="${baixo ? "color:#FF8A8A;font-weight:700" : ""}">${pct == null ? "?" : pct + "%"}</span></div>`;
      })
      .join("")}</div>`;
    const notas = [];
    if (p.tinta_estimada) notas.push(`<span class="tag-est">estimado</span> por páginas desde a recarga`);
    if (p.ml_tanque) notas.push(`Tanque: ${esc(p.ml_tanque)}`);
    if (notas.length) html += `<div class="nota-tinta">${notas.join(" · ")}</div>`;
  }
  return html + almofadaHtml(p);
}

function almofadaHtml(p) {
  const a = p.almofada;
  if (!a) return "";
  const cor = a.percentual >= 90 ? "#FF5A5A" : a.percentual >= 75 ? "#FFD400" : "#39E58C";
  return `<div class="almofada"><div class="linha"><span>Almofada</span><span style="color:${cor};font-weight:700">${a.percentual}%</span></div>
    <div class="barra grossa"><span style="width:${a.percentual}%;background:linear-gradient(90deg,#39E58C,${cor});box-shadow:0 0 8px ${cor}"></span></div>
    <div class="nota-tinta">${num(a.paginas)} de ${num(a.limite)} páginas desde o último reset</div></div>`;
}

/* ------------------------------------------------------------ visão geral */
function passaFiltro(p) {
  switch (FILTRO) {
    case "online": return p.online;
    case "offline": return !p.online;
    case "usb": return p.conexao === "usb";
    case "rede": return p.conexao === "rede" || p.conexao === "compartilhada";
    case "recarga": return p.precisa_recarga;
    default: return true;
  }
}

function renderGeral() {
  const e = ESTADO;
  const r = e.resumo;
  $("#k-total").textContent = r.total;
  $("#k-total-d").textContent = `${r.online} online · ${r.total - r.online} offline`;
  $("#k-dia").textContent = num(r.paginas.dia);
  $("#k-dia-d").textContent = `semana ${num(r.paginas.semana)} · mês ${num(r.paginas.mes)}`;
  $("#k-erro").textContent = r.erros_dia;
  $("#k-rec").textContent = r.recarga;

  const al = [];
  for (const er of e.erros || []) {
    al.push(`<div class="alerta erro"><b>Erro de leitura</b><span>${esc(er)}</span><a href="#" data-ir="sobre" style="margin-left:auto;font-weight:700">Diagnóstico</a></div>`);
  }
  if (e.log_ativo === false) {
    al.push(`<div class="alerta aviso"><b>Registro de impressões desligado.</b><span>Sem ele o contador não funciona.</span><a href="#" data-ir="sobre" style="margin-left:auto;font-weight:700">Ligar agora</a></div>`);
  }
  for (const a of e.alertas) {
    const titulo = { recarga: /almofada/.test(a.texto) ? "Almofada" : "Recarga necessária", erro: "Erro", offline: "Offline", aviso: "Sem driver" }[a.nivel] || "";
    al.push(`<div class="alerta ${a.nivel}"><b>${titulo}</b><span>${esc(a.texto)}</span>${a.tinta ? `<span class="tag-tinta">tinta ${esc(a.tinta)}</span>` : ""}${a.impressora ? `<a href="#" data-abrir="${esc(a.impressora)}" style="margin-left:auto;font-weight:700">Abrir</a>` : `<a href="#" data-ir="semdriver" style="margin-left:auto;font-weight:700">Ver</a>`}</div>`);
  }
  $("#alertas").innerHTML = al.join("");

  const lista = e.impressoras.filter(passaFiltro);
  if (!e.ultima_leitura) {
    $("#grade").innerHTML = `<div class="vazio vidro">Lendo as impressoras do Windows…</div>`;
    return;
  }
  if (!e.impressoras.length) {
    const ocultas = (e.todas_impressoras || []).length;
    $("#grade").innerHTML = `<div class="vazio vidro">Nenhuma impressora física encontrada neste computador.${ocultas ? ` O Windows informou ${ocultas} impressora(s) virtual(is) (PDF, XPS...), que ficam ocultas.` : ""} <a href="#" data-ir="sobre">Ver diagnóstico</a></div>`;
    return;
  }
  if (!lista.length) {
    $("#grade").innerHTML = `<div class="vazio vidro">Nenhuma impressora neste filtro.</div>`;
    return;
  }
  $("#grade").innerHTML = lista
    .map((p) => `
    <button class="tile vidro" data-abrir="${esc(p.nome)}">
      <div class="linha">${statusHtml(p)}${p.tipo_tinta ? `<span class="tag-tinta">${esc(p.tipo_tinta)}</span>` : ""}</div>
      <div><div class="nome-imp">${esc(p.apelido || p.nome)}</div>${p.apelido ? `<div class="apelido">${esc(p.nome)}</div>` : ""}</div>
      <div><span class="conex">${conexaoTexto(p)}</span></div>
      <div class="icone3d">${icone3d(p)}</div>
      ${tanquesHtml(p)}
      <div class="cont">
        <div><div class="n">${num(p.contagens.dia.paginas)}</div><div class="r">hoje</div></div>
        <div><div class="n">${num(p.contagens.semana.paginas)}</div><div class="r">semana</div></div>
        <div><div class="n">${num(p.contagens.mes.paginas)}</div><div class="r">mês</div></div>
      </div>
    </button>`)
    .join("");
}

/* ------------------------------------------------------------ detalhe */
function abrirDetalhe(nome) {
  const p = ESTADO.impressoras.find((x) => x.nome === nome);
  if (!p) return;
  const c = p.contagens;
  const fila = (p.fila || []).length
    ? `<table class="t"><thead><tr><th>Documento</th><th>Usuário</th><th class="num">Páginas</th><th>Status</th></tr></thead><tbody>${p.fila
        .map((j) => `<tr><td>${esc(j.documento)}</td><td>${esc(j.usuario)}</td><td class="num">${j.paginas}</td><td class="${j.erro ? "err" : ""}">${esc(j.status)}</td></tr>`)
        .join("")}</tbody></table>`
    : `<div class="sem-tinta">Fila vazia.</div>`;
  $("#dlg-corpo").innerHTML = `
    <div class="linha"><div><h1 style="font-size:24px">${esc(p.apelido || p.nome)}</h1>${p.apelido ? `<div class="apelido">${esc(p.nome)}</div>` : ""}</div>${statusHtml(p)}</div>
    <div style="display:flex;gap:18px;flex-wrap:wrap;align-items:center">
      <div class="icone3d">${icone3d(p)}</div>
      <div style="flex:1;min-width:240px">${tanquesHtml(p)}</div>
    </div>
    <div class="info">
      <div><small>Conexão</small><span>${p.conexao === "usb" ? "USB" : p.conexao === "rede" ? "Rede" : esc(p.conexao)}</span></div>
      <div><small>${p.conexao === "usb" ? "Porta USB" : "IP / porta"}</small><span>${esc(p.ip || p.porta)}</span></div>
      <div><small>Driver</small><span>${esc(p.driver)}</span></div>
      <div><small>Status no Windows</small><span>${esc((p.textos || []).join(", "))}</span></div>
      <div><small>Tipo de tinta</small><span>${esc(p.tipo_tinta || "não informado")}</span></div>
      <div><small>Alerta de recarga</small><span>abaixo de ${p.alerta_min}%</span></div>
      ${p.contador_interno != null ? `<div><small>Contador da impressora</small><span>${num(p.contador_interno)} páginas</span></div>` : ""}
      ${p.modelo_rede ? `<div><small>Modelo (rede)</small><span>${esc(p.modelo_rede)}</span></div>` : ""}
    </div>
    <table class="t"><thead><tr><th></th><th class="num">Hoje</th><th class="num">Semana</th><th class="num">Mês</th></tr></thead><tbody>
      <tr><td>Páginas impressas</td><td class="num">${num(c.dia.paginas)}</td><td class="num">${num(c.semana.paginas)}</td><td class="num">${num(c.mes.paginas)}</td></tr>
      <tr><td>Trabalhos</td><td class="num">${num(c.dia.trabalhos)}</td><td class="num">${num(c.semana.trabalhos)}</td><td class="num">${num(c.mes.trabalhos)}</td></tr>
      <tr><td>Com erro</td><td class="num err">${c.dia.erros}</td><td class="num err">${c.semana.erros}</td><td class="num err">${c.mes.erros}</td></tr>
      <tr><td>Cancelados</td><td class="num">${c.dia.cancelados}</td><td class="num">${c.semana.cancelados}</td><td class="num">${c.mes.cancelados}</td></tr>
    </tbody></table>
    <div class="vidro painel" style="display:flex;flex-direction:column;gap:10px">
      <h2 style="margin:0">Tinta e almofada</h2>
      ${p.leitura_usb ? `<div class="nota-tinta">Leitura pela USB: ${p.leitura_usb.erro ? `<span class="err">falhou (${esc(p.leitura_usb.erro).slice(0, 160)})</span>` : "ok"}${p.leitura_usb.lido_em ? " · " + esc(p.leitura_usb.lido_em) : ""}</div>` : ""}
      <div class="acoes">
        ${p.conexao === "usb" ? `<button class="btn" id="d-ler">Ler tinta agora</button>` : ""}
        <button class="btn" id="d-recarga">Recarga feita</button>
        <button class="btn" id="d-almofada">Reset da almofada feito</button>
        <button class="btn" id="d-manut">Manutenção / reset</button>
        <button class="btn" id="d-diag">Salvar diagnóstico</button>
      </div>
      ${!p.limite_almofada && !p.rendimento_preto && !p.rendimento_cor ? `<div class="nota-tinta">Em Configurar, informe o limite da almofada e o rendimento do tanque para ver as barras.</div>` : ""}
      ${p.recarga_em ? `<div class="nota-tinta">Última recarga marcada: ${dataLocal(p.recarga_em)}</div>` : ""}
      ${p.almofada_em ? `<div class="nota-tinta">Último reset da almofada: ${dataLocal(p.almofada_em)}</div>` : ""}
      <div class="nota-tinta">"Reset da almofada feito" só registra a data e zera a barra aqui. Para resetar a impressora de verdade, use Manutenção / reset.</div>
    </div>
    <div><h2>Fila agora</h2>${fila}</div>
    <div class="acoes">
      <button class="btn cheio" id="d-teste">Imprimir página de teste do Windows</button>
      <button class="btn" id="d-config">Configurar</button>
      <button class="btn" id="d-hist">Ver impressões</button>
      <button class="btn" id="d-fechar" style="margin-left:auto">Fechar</button>
    </div>`;
  $("#d-fechar").onclick = () => $("#dlg").close();
  $("#d-config").onclick = () => { $("#dlg").close(); irPara("config"); setTimeout(() => document.getElementById("cfg-" + cssId(p.nome))?.scrollIntoView({ behavior: "smooth" }), 50); };
  $("#d-hist").onclick = () => { $("#dlg").close(); $("#sel-imp").value = p.nome; irPara("impressoes"); };
  $("#d-teste").onclick = async () => {
    if (!confirmarTeste(p)) return;
    try { await api("/api/teste", { impressora: p.nome }); toast("Página de teste enviada"); } catch (err) { toast("Não deu: " + err.message); }
  };
  duploClique("#d-recarga", "Clique de novo: tanques cheios agora", async () => { await api("/api/marcar", { impressora: p.nome, marca: "recarga_em" }); toast("Recarga registrada"); await recarregarDetalhe(p.nome); });
  duploClique("#d-almofada", "Clique de novo: zerar a barra da almofada", async () => { await api("/api/marcar", { impressora: p.nome, marca: "almofada_em" }); toast("Reset registrado"); await recarregarDetalhe(p.nome); });
  const ler = $("#d-ler");
  if (ler) ler.onclick = async () => {
    ler.disabled = true; ler.textContent = "Lendo…";
    try { const r = await api("/api/ler-tinta", { impressora: p.nome }); toast(r.erro ? "Não deu: " + r.erro.slice(0, 80) : "Tinta lida"); } catch (e) { toast(e.message); }
    await recarregarDetalhe(p.nome);
  };
  $("#d-manut").onclick = () => { $("#dlg").close(); MANUT = null; irPara("manutencao"); };
  $("#d-diag").onclick = async () => {
    try { const r = await api("/api/salvar-diagnostico", { impressora: p.nome }); toast("Salvo: " + r.arquivo.split(/[\\/]/).pop()); } catch (e) { toast(e.message); }
  };
  if (!$("#dlg").open) $("#dlg").showModal();
}

async function recarregarDetalhe(nome) {
  await carregar();
  abrirDetalhe(nome);
}

function duploClique(sel, aviso, acao) {
  const b = $(sel);
  if (!b) return;
  const original = b.textContent;
  b.onclick = async () => {
    if (!b.dataset.confirma) {
      b.dataset.confirma = "1"; b.textContent = aviso;
      setTimeout(() => { delete b.dataset.confirma; b.textContent = original; }, 4000);
      return;
    }
    delete b.dataset.confirma; b.disabled = true;
    try { await acao(); } catch (e) { toast(e.message); }
  };
}

const dataLocal = (utc) => new Date(utc + "Z").toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });

function confirmarTeste(p) {
  // Confirmação dentro da própria janela, sem diálogo do navegador.
  const b = $("#d-teste");
  if (b.dataset.confirma) { delete b.dataset.confirma; b.textContent = "Imprimir página de teste do Windows"; return true; }
  b.dataset.confirma = "1";
  b.textContent = "Clique de novo para confirmar";
  setTimeout(() => { if (b.dataset.confirma) { delete b.dataset.confirma; b.textContent = "Imprimir página de teste do Windows"; } }, 4000);
  return false;
}

const cssId = (s) => s.replace(/[^a-zA-Z0-9]/g, "_");

/* ------------------------------------------------------------ impressões */
async function renderImpressoes() {
  const e = ESTADO;
  const sel = $("#sel-imp");
  const atual = sel.value;
  sel.innerHTML = `<option value="">Todas</option>` + e.impressoras.map((p) => `<option value="${esc(p.nome)}">${esc(p.apelido || p.nome)}</option>`).join("");
  sel.value = atual;
  $("#tab-cont tbody").innerHTML = e.impressoras
    .map((p) => {
      const c = p.contagens;
      return `<tr><td>${esc(p.apelido || p.nome)}</td><td class="num">${num(c.dia.paginas)}</td><td class="num">${num(c.semana.paginas)}</td><td class="num">${num(c.mes.paginas)}</td><td class="num">${num(c.mes.trabalhos)}</td><td class="num ${c.mes.erros + c.mes.cancelados ? "err" : ""}">${c.mes.erros + c.mes.cancelados}</td></tr>`;
    })
    .join("") || `<tr><td colspan="6">Nenhuma impressora.</td></tr>`;

  const h = await api("/api/historico?dias=30&impressora=" + encodeURIComponent(sel.value || ""));
  const mapa = Object.fromEntries(h.por_dia.map((d) => [d.dia, d]));
  const dias = [];
  for (let i = 29; i >= 0; i--) {
    const d = new Date(); d.setDate(d.getDate() - i);
    const k = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    dias.push({ k, rot: String(d.getDate()), v: mapa[k]?.paginas || 0 });
  }
  const max = Math.max(1, ...dias.map((d) => d.v));
  $("#grafico").innerHTML = dias.map((d) => `<div class="col" title="${d.k.split("-").reverse().join("/")}: ${d.v} páginas"><span style="height:${Math.round((d.v / max) * 120)}px"></span><small>${d.rot}</small></div>`).join("");

  const nomes = Object.fromEntries(e.impressoras.map((p) => [p.nome, p.apelido || p.nome]));
  $("#tab-rec tbody").innerHTML = h.recentes
    .map((r) => {
      const quando = new Date(r.quando + "Z").toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
      const res = { impresso: "Impresso", erro: "Erro", cancelado: "Cancelado" }[r.tipo];
      return `<tr><td>${quando}</td><td>${esc(nomes[r.impressora] || r.impressora)}</td><td>${esc(r.documento)}</td><td>${esc(r.usuario)}</td><td class="num">${r.paginas || ""}</td><td class="${r.tipo !== "impresso" ? "err" : ""}">${res}</td></tr>`;
    })
    .join("") || `<tr><td colspan="6">Ainda não há impressões registradas.</td></tr>`;
}

/* ------------------------------------------------------------ config */
let configDesenhada = false;
function renderConfig(forcar) {
  if (configDesenhada && !forcar) return; // não apaga o que a pessoa está digitando
  configDesenhada = true;
  $("#lista-config").innerHTML = ESTADO.impressoras
    .map((p) => `
    <form class="vidro painel" id="cfg-${cssId(p.nome)}" data-nome="${esc(p.nome)}">
      <h2>${esc(p.nome)}</h2>
      <div class="form">
        <label>Apelido<input name="apelido" value="${esc(p.apelido)}" placeholder="ex.: Epson do balcão"></label>
        <label>Tipo de tinta<input name="tipo_tinta" value="${esc(p.tipo_tinta)}" placeholder="ex.: pigmentada, corante, sublimática" list="tintas"></label>
        <label>Alerta de recarga (%)<input name="alerta_min" type="number" min="0" max="100" value="${p.alerta_min}"></label>
        ${p.conexao === "rede" ? `<label>IP da impressora<input name="ip" value="${esc(p.ip || "")}" placeholder="192.168.0.25"></label>` : ""}
        <label>Capacidade dos tanques<input name="ml_tanque" value="${esc(p.ml_tanque)}" placeholder="ex.: 65 ml cada cor"></label>
        <label>Rendimento do preto (páginas)<input name="rendimento_preto" type="number" min="0" value="${p.rendimento_preto || ""}" placeholder="ex.: 4500"></label>
        <label>Rendimento das cores (páginas)<input name="rendimento_cor" type="number" min="0" value="${p.rendimento_cor || ""}" placeholder="ex.: 7500"></label>
        <label>Limite da almofada (páginas)<input name="limite_almofada" type="number" min="0" value="${p.limite_almofada || ""}" placeholder="ex.: 6000"></label>
        ${p.conexao === "usb" ? `<label style="flex-direction:row;align-items:center;gap:8px"><input type="hidden" name="tinta_usb" value="0"><input type="checkbox" name="tinta_usb" value="1" ${p.tinta_usb ? "checked" : ""} style="min-height:auto;width:18px;height:18px">Ler tinta pela USB (Epson)</label>` : ""}
        <button class="btn cheio" type="submit">Salvar</button>
      </div>
    </form>`)
    .join("") + `<datalist id="tintas"><option value="Corante (dye)"><option value="Pigmentada"><option value="Sublimática"><option value="Toner"><option value="Pigmentada (preto) + corante (cores)"></datalist>`;
  document.querySelectorAll("#lista-config form").forEach((f) => {
    f.onsubmit = async (ev) => {
      ev.preventDefault();
      const dados = Object.fromEntries(new FormData(f));
      dados.impressora = f.dataset.nome;
      try {
        await api("/api/config", dados);
        toast("Salvo");
        await carregar();
      } catch (err) { toast("Erro ao salvar: " + err.message); }
    };
  });
}

/* ------------------------------------------------------------ sem driver */
function renderSemDriver() {
  const e = ESTADO;
  const lista = e.sem_driver || [];
  if (!e.usb_ok) {
    $("#lista-sem-driver").innerHTML = `<div class="vazio vidro">Não foi possível consultar a USB neste computador.</div>`;
    return;
  }
  if (!lista.length) {
    $("#lista-sem-driver").innerHTML = `<div class="vazio vidro">Todas as impressoras ligadas na USB já têm driver instalado.</div>`;
    return;
  }
  $("#lista-sem-driver").innerHTML = lista
    .map((d) => `
    <div class="vidro painel linha">
      <div><div class="nome-imp">${esc([d.fabricante, d.modelo].filter(Boolean).join(" ") || d.descricao || "Impressora desconhecida")}</div>
      <div class="apelido">Porta ${esc(d.porta || "?")} · USB ${d.vid != null ? d.vid.toString(16).padStart(4, "0").toUpperCase() : "?"}:${d.pid != null ? d.pid.toString(16).padStart(4, "0").toUpperCase() : "?"}</div></div>
      ${d.url ? `<a class="btn cheio" href="${esc(d.url)}" target="_blank" rel="noopener">Abrir drivers no site da ${esc(d.site)}</a>` : `<span class="sem-tinta">Procure o driver no site oficial do fabricante.</span>`}
    </div>`)
    .join("") + `<p class="desc">No site, procure pelo modelo acima, baixe o driver oficial e instale. Depois de instalar, a impressora aparece na Visão geral.</p>`;
}

/* ------------------------------------------------------------ manutenção */
let MANUT = null;
const LEITURAS = {};

async function carregarManut() {
  MANUT = { impressoras: [] };
  $("#lista-manut").innerHTML = `<div class="vazio vidro">Lendo as impressoras…</div>`;
  try { MANUT = await api("/api/manutencao"); } catch (e) { $("#lista-manut").innerHTML = `<div class="vazio vidro err">${esc(e.message)}</div>`; return; }
  renderManut();
}

function barraAlmofada(a) {
  if (a.percentual == null) return `<div class="nota-tinta err">${esc(a.nome)}: ${esc(a.erro || "sem leitura")}</div>`;
  const pc = Math.max(0, Math.min(100, a.percentual));
  const cor = pc >= 90 ? "#FF5A5A" : pc >= 70 ? "#FFB020" : "#39E58C";
  return `<div class="almofada"><div class="linha"><span>${esc(a.nome)}</span><span style="color:${cor};font-weight:700">${a.percentual}%</span></div>
    <div class="barra grossa"><span style="width:${pc}%;background:linear-gradient(90deg,#39E58C,${cor});box-shadow:0 0 8px ${cor}"></span></div></div>`;
}

function renderManut() {
  const lista = MANUT.impressoras || [];
  if (!lista.length) { $("#lista-manut").innerHTML = `<div class="vazio vidro">Nenhuma impressora encontrada.</div>`; return; }
  $("#lista-manut").innerHTML = lista.map((p) => {
    const id = cssId(p.nome);
    const l = LEITURAS[p.nome];
    let situacao, acoes = "";
    if (p.suportado && p.canal) {
      situacao = `<span style="color:#39E58C">Reset disponível</span> · modelo ${esc(p.modelo)} · pela ${p.canal === "usb" ? "USB" : "rede"}`;
      acoes = `<button class="btn" data-manut-ler="${esc(p.nome)}">Ler almofada</button>
        <button class="btn cheio" data-manut-reset="${esc(p.nome)}">Resetar almofada</button>`;
    } else if (p.suportado) {
      situacao = `Modelo ${esc(p.modelo)} tem reset, mas a impressora não está ligada (USB desligado ou sem IP).`;
    } else if (p.epson) {
      situacao = `${esc(p.codigo || "Modelo")} ainda não tem dados abertos confirmados. Use a ferramenta da Epson para este modelo.`;
    } else {
      situacao = `Não é Epson: reset pela ferramenta da marca.`;
    }
    const backups = (p.backups || []).map((b) => `<option value="${esc(b.arquivo)}">${esc(dataLocal(b.quando))} · ${esc(b.modelo || "")}</option>`).join("");
    return `<div class="vidro painel" style="display:flex;flex-direction:column;gap:10px" id="manut-${id}">
      <div class="linha"><div><div class="nome-imp">${esc(p.apelido || p.nome)}</div><div class="apelido">${esc(p.driver)}</div></div>
      <div class="acoes">${acoes}</div></div>
      <div class="nota-tinta">${situacao}${p.fila ? ` · <span class="err">${p.fila} trabalho(s) na fila: espere terminar</span>` : ""}</div>
      ${l ? `${l.serie ? `<div class="nota-tinta">Série: ${esc(l.serie)}</div>` : ""}${(l.almofadas || []).map(barraAlmofada).join("")}` : ""}
      ${l && l.msg ? `<div class="nota-tinta ${l.okMsg ? "" : "err"}">${esc(l.msg)}</div>` : ""}
      <div class="hidden" data-manut-conf="${esc(p.nome)}" style="display:flex;flex-direction:column;gap:8px">
        <div class="nota-tinta err">Só resete se a almofada foi trocada ou limpa: com ela cheia a tinta pode vazar. O programa salva um backup da memória antes.</div>
        <div class="linha"><input placeholder="Digite RESETAR" data-manut-txt="${esc(p.nome)}" style="max-width:220px"><button class="btn cheio" data-manut-ok="${esc(p.nome)}">Confirmar reset</button><button class="btn" data-manut-cancela="${esc(p.nome)}">Cancelar</button></div>
      </div>
      ${backups && p.suportado && p.canal ? `<div class="linha"><select data-manut-sel="${esc(p.nome)}">${backups}</select><button class="btn" data-manut-desfazer="${esc(p.nome)}">Desfazer (voltar ao backup)</button></div>` : ""}
    </div>`;
  }).join("");
  $("#manut-rodape").textContent = `Base aberta com ${MANUT.modelos_na_base || 0} modelos Epson (projeto epson_print_conf, licença EUPL-1.2). Antes de cada reset o programa salva um backup da memória da impressora.`;
}

async function manutAcao(nome, caminho, corpo, msgOk) {
  const caixa = document.getElementById("manut-" + cssId(nome));
  caixa?.querySelectorAll("button").forEach((b) => (b.disabled = true));
  toast("Falando com a impressora…");
  try {
    const r = await api(caminho, { impressora: nome, ...corpo });
    LEITURAS[nome] = { ...(LEITURAS[nome] || {}), ...(r.almofadas ? { almofadas: r.almofadas, serie: r.serie } : {}), ...(r.depois ? { almofadas: r.depois } : {}) };
    if (r.ok === false) LEITURAS[nome].msg = r.erro + (r.backup ? " Backup: " + r.backup : ""), LEITURAS[nome].okMsg = false;
    else if (msgOk) LEITURAS[nome].msg = msgOk(r), LEITURAS[nome].okMsg = true;
  } catch (e) {
    LEITURAS[nome] = { ...(LEITURAS[nome] || {}), msg: e.message, okMsg: false };
  }
  try { MANUT = await api("/api/manutencao"); } catch (e) {}
  renderManut();
}

document.addEventListener("click", (ev) => {
  const ler = ev.target.closest("[data-manut-ler]");
  if (ler) return manutAcao(ler.dataset.manutLer, "/api/manut/ler", {}, () => "Leitura feita.");
  const sel = (attr, nome) => document.querySelector(`[${attr}="${CSS.escape(nome)}"]`);
  const rs = ev.target.closest("[data-manut-reset]");
  if (rs) { const c = sel("data-manut-conf", rs.dataset.manutReset); c.classList.toggle("hidden"); c.querySelector("input").focus(); return; }
  const can = ev.target.closest("[data-manut-cancela]");
  if (can) { sel("data-manut-conf", can.dataset.manutCancela).classList.add("hidden"); return; }
  const ok = ev.target.closest("[data-manut-ok]");
  if (ok) {
    const nome = ok.dataset.manutOk;
    const txt = sel("data-manut-txt", nome).value;
    if (txt.trim().toUpperCase() !== "RESETAR") { toast("Digite RESETAR para confirmar"); return; }
    return manutAcao(nome, "/api/manut/resetar", { confirmacao: txt }, (r) => `Reset concluído e conferido. Desligue e ligue a impressora. Backup salvo em ${r.backup}`);
  }
  const df = ev.target.closest("[data-manut-desfazer]");
  if (df) {
    const nome = df.dataset.manutDesfazer;
    const s = sel("data-manut-sel", nome);
    if (!s) return;
    if (!df.dataset.confirma) { df.dataset.confirma = "1"; df.textContent = "Clique de novo para voltar ao backup"; setTimeout(() => { delete df.dataset.confirma; df.textContent = "Desfazer (voltar ao backup)"; }, 4000); return; }
    return manutAcao(nome, "/api/manut/restaurar", { arquivo: s.value }, (r) => `Backup restaurado (${r.escritas} célula(s) gravada(s)).`);
  }
});

/* ------------------------------------------------------------ diagnóstico */
function renderSobre() {
  const e = ESTADO;
  const log = e.log_ativo === true ? "Ligado" : e.log_ativo === false ? "Desligado" : "Não foi possível verificar";
  $("#diag").innerHTML = `
    <div><small>Versão</small><span>${esc(VERSAO)}</span></div>
    <div><small>Computador</small><span>${esc(e.computador)}</span></div>
    <div><small>Última leitura</small><span>${esc(e.ultima_leitura)}</span></div>
    <div><small>Registro de impressões</small><span>${log}</span></div>
    <div><small>Leitura da USB</small><span>${e.usb_ok ? "Funcionando" : "Não disponível"}</span></div>
    ${e.ultimo_erro ? `<div style="grid-column:1/-1"><small>Último erro registrado</small><span>${esc(e.ultimo_erro)}</span></div>` : ""}`;
  const todas = e.todas_impressoras || [];
  $("#diag-imp").innerHTML = todas.length
    ? todas.map((x) => `<tr><td>${esc(x.nome)}</td><td>${esc(x.porta)}</td><td>${esc(x.driver)}</td><td>${x.conexao === "virtual" ? "oculta (virtual)" : esc(x.conexao)}</td></tr>`).join("")
    : `<tr><td colspan="4">${e.ultima_leitura ? "O Windows não informou nenhuma impressora." : "Lendo…"}</td></tr>`;
  $("#log-txt").textContent =
    e.log_ativo === true
      ? "O Windows está registrando cada impressão. É daqui que vem a contagem por impressora."
      : "O Windows vem com esse registro desligado. O instalador já liga; se estiver desligado, clique abaixo e aceite o pedido de administrador.";
  $("#btn-log").classList.toggle("hidden", e.log_ativo === true);
}

/* ------------------------------------------------------------ navegação */
function irPara(tela) {
  TELA = tela;
  document.querySelectorAll(".tela").forEach((s) => s.classList.toggle("hidden", s.id !== "tela-" + tela));
  document.querySelectorAll("nav button").forEach((b) => {
    if (b.dataset.tela === tela) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  render();
}

function render() {
  if (!ESTADO) return;
  try {
    renderTela();
    $("#erro-tela").classList.add("hidden");
  } catch (err) {
    console.error(err);
    $("#erro-tela").classList.remove("hidden");
    $("#erro-tela").textContent = "Erro ao desenhar a tela: " + (err && err.message ? err.message : err) + ". Use Diagnóstico > Salvar diagnóstico e envie o arquivo.";
  }
}

function renderTela() {
  $("#col-pc").textContent = `${ESTADO.computador} · leitura ${ESTADO.ultima_leitura || "—"}`;
  if (TELA === "geral") renderGeral();
  else if (TELA === "impressoes") renderImpressoes().catch(() => {});
  else if (TELA === "config") renderConfig(false);
  else if (TELA === "sobre") renderSobre();
  else if (TELA === "semdriver") renderSemDriver();
  else if (TELA === "manutencao" && !MANUT) carregarManut();
}

async function carregar() {
  try {
    ESTADO = await api("/api/estado");
    $("#col-tit").textContent = "Coletor ativo";
    $("#col-luz").style.background = "#39E58C";
    render();
    if (!carregar.feito) {
      carregar.feito = true;
      const h = decodeURIComponent(location.hash.slice(1));
      if (h.startsWith("detalhe:")) abrirDetalhe(h.slice(8));
      else if (["geral", "impressoes", "config", "sobre", "semdriver", "manutencao"].includes(h)) irPara(h);
    }
  } catch (e) {
    $("#erro-tela").classList.remove("hidden");
    $("#erro-tela").textContent = "Não consegui falar com o coletor: " + e.message + " · versão " + VERSAO;
    $("#col-tit").textContent = "Sem conexão com o coletor";
    $("#col-luz").style.background = "#FF5A5A";
  }
}

/* ------------------------------------------------------------ eventos */
document.querySelectorAll("nav button").forEach((b) => (b.onclick = () => { if (b.dataset.tela === "config") configDesenhada = false; if (b.dataset.tela === "manutencao") MANUT = null; irPara(b.dataset.tela); }));
$("#filtros").onclick = (ev) => {
  const b = ev.target.closest(".chip");
  if (!b) return;
  FILTRO = b.dataset.f;
  document.querySelectorAll(".chip").forEach((c) => c.setAttribute("aria-pressed", String(c === b)));
  renderGeral();
};
document.addEventListener("click", (ev) => {
  const a = ev.target.closest("[data-abrir]");
  if (a) { ev.preventDefault(); abrirDetalhe(a.dataset.abrir); return; }
  const ir = ev.target.closest("[data-ir]");
  if (ir) { ev.preventDefault(); irPara(ir.dataset.ir); }
});
$("#sel-imp").onchange = () => renderImpressoes();
$("#btn-manut-atualizar").onclick = () => carregarManut();
$("#btn-atualizar").onclick = async () => { await api("/api/atualizar", {}); toast("Lendo as impressoras…"); setTimeout(carregar, 2500); };
$("#btn-log").onclick = async () => { try { await api("/api/ativar-log", {}); toast("Aceite o pedido do Windows"); setTimeout(carregar, 5000); } catch (e) { toast(e.message); } };
$("#btn-diag-geral").onclick = async () => {
  try { const r = await api("/api/salvar-diagnostico", { impressora: "" }); toast("Salvo: " + r.arquivo.split(/[\\/]/).pop()); } catch (e) { toast(e.message); }
};
$("#btn-sair").onclick = async () => { try { await api("/api/sair", {}); } catch (e) {} document.body.innerHTML = '<div class="vazio" style="padding-top:30vh">MB PrintCenter fechado. Pode fechar esta janela.</div>'; window.close(); };

carregar();
setInterval(carregar, 10000);
