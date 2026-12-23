# MB PrintCenter

Gerenciador das impressoras da loja, para Windows 10 e 11.

## O que a versão 0.2 faz

- Lista as impressoras instaladas no computador, com status **online/offline** e se é **USB** (porta) ou **rede** (IP). Impressora USB desligada ou com cabo solto aparece **offline**, como no Painel de Controle.
- **Tinta das Epson pela USB**: pergunta o status (@BDC ST2) à própria impressora pelo canal de controle IEEE 1284.4, só quando ela está parada. Só leitura, usando a biblioteca aberta `epson-usb` (MIT).
- **Tinta estimada** por rendimento do tanque (páginas) para as impressoras que não informam, com capacidade em ml e botão "Recarga feita".
- **Barra da almofada** de 0 a 100% pelas páginas impressas desde o último reset, com limite informado por impressora.
- **Impressoras sem driver**: mostra o que está ligado na USB sem driver, com o modelo informado pela impressora e o link do site oficial de drivers.
- **Salvar diagnóstico**: grava num arquivo a leitura completa (inclui a resposta crua da impressora) para suporte.
- **Conta as impressões** por impressora (hoje, semana, mês), com trabalhos que deram **erro** ou foram **cancelados**. A contagem vem do registro de impressões do Windows (log `PrintService/Operational`, eventos 307, 310 e 372).
- **Nível de tinta/toner** das impressoras de rede que informam por SNMP (padrão Printer-MIB), com alerta de recarga abaixo do mínimo escolhido.
- Cadastro por impressora: apelido, **tipo de tinta** (aparece no alerta para não misturar), alerta mínimo e IP.
- Fila de impressão ao vivo e botão para a página de teste do próprio Windows.
- Modo demonstração (`--demo`) com dados de exemplo.

Fica para as próximas versões: tinta pela USB nas Canon (a maioria das MegaTank não mede o tanque), leitura real do contador da almofada, contagem por tipo de papel e estoque, perfis de impressão e integração com o ArtSys.

O programa **não** inclui nem chama Adjustment Program, Service Tool, keygen ou qualquer ferramenta com licença contornada.

## Como instalar na loja

1. Abra a aba **Releases** deste repositório e baixe `MBPrintCenter-Instalador-x.y.z.exe`.
2. Execute. Se o Windows mostrar “O Windows protegeu o computador”, clique em **Mais informações → Executar assim mesmo** (o instalador ainda não tem assinatura digital).
3. Aceite o pedido de administrador. O instalador liga o registro de impressões do Windows (vem desligado de fábrica) e o deixa com 50 MB.
4. Abra o **MB PrintCenter** pelo atalho. A tela abre numa janela própria (usa o Microsoft Edge que já vem no Windows).

A contagem começa a partir da instalação: o Windows não guarda o que foi impresso antes de o registro ser ligado.

Os dados ficam em `%LOCALAPPDATA%\MBPrintCenter\dados.db`.

## Desenvolvimento

```
pip install -r requirements.txt -r requirements-dev.txt
python -m mbprintcenter --demo          # dados de exemplo
python -m mbprintcenter                 # Windows de verdade
python -m mbprintcenter --diagnostico saida.json   # lê tudo uma vez e grava o resultado
python -m pytest -q tests
```

Cada envio para `main` roda o GitHub Actions em Windows: testes, diagnóstico real, empacotamento com PyInstaller, teste do `.exe` e geração do instalador com Inno Setup. O instalador sai em **Actions → artefatos** e na página **Releases** (versão em `mbprintcenter/__init__.py`).

## Estrutura

| Arquivo | Para que serve |
|---|---|
| `mbprintcenter/windows_printers.py` | Impressoras, portas, status e fila (spooler do Windows) |
| `mbprintcenter/spooler_events.py` | Registro de impressões do Windows |
| `mbprintcenter/usb_devices.py` | Impressoras presentes na USB, porta e modelo (IEEE 1284 ID) |
| `mbprintcenter/tinta_usb.py` | Status e tinta das Epson pela USB |
| `mbprintcenter/snmp.py` | Leitura de tinta e contador pela rede (SNMP v2c, só leitura) |
| `mbprintcenter/store.py` | Banco SQLite local |
| `mbprintcenter/coletor.py` | Junta tudo e monta os alertas |
| `mbprintcenter/app.py` | Servidor local (127.0.0.1) e janela |
| `mbprintcenter/web/` | Tela no visual da loja |
| `installer/mbprintcenter.iss` | Script do instalador |

Fontes Inter e Orbitron embutidas sob a SIL Open Font License 1.1.

## Manutenção Epson (v0.5)

Tela **Manutenção**: lê e reseta a almofada de tinta das Epson que estão na base
aberta (`mbprintcenter/dados/epson_modelos.json`, extraída do projeto
[epson_print_conf](https://github.com/Ircama/epson_print_conf), licença EUPL-1.2,
ver `mbprintcenter/dados/LICENCA-*`). Pela USB usa a biblioteca `epson-usb` (MIT);
pela rede, SNMP. Antes de gravar salva um backup em
`%LOCALAPPDATA%\MBPrintCenter\backups-eeprom`, confere cada gravação lendo de volta
e permite desfazer. Modelos fora da base ficam bloqueados. Nada de Adjustment
Program, Service Tool ou keygen no pacote.
