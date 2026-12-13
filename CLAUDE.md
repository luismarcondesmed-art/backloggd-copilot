# Backloggd Copilot — briefing para o Claude Code

Trabalhe de forma autônoma até o resultado estar pronto, funcionando e publicado no GitHub.
Não peça permissão para passos rotineiros (instalar dependências, rodar testes, commitar).
Pare e pergunte somente para: login no Backloggd (o dono entra uma vez no navegador) e criar o
repositório remoto, se `gh` não estiver autenticado.

## Objetivo
Ferramenta para o dono (Luis, usuário do Backloggd) que:
1. **Loga jogos automaticamente** no Backloggd (sessões de jogo no diário), pelo chatbot e por uma interface própria.
2. **Recomenda jogos**, faz **análises** da biblioteca, **cria listas** e dá **ideias** do que jogar.
3. Duas interfaces: (a) **chatbot** = servidor MCP + plugin do Claude Code/Desktop; (b) **web local** minimalista e moderna, com integração completa ao Backloggd.
Só Backloggd por enquanto (Letterboxd fica para depois).

## Decisões de arquitetura (já tomadas)
- Python 3.11+, `uv`. Pacote em `src/backloggd_copilot/`.
- **Sempre o navegador padrão do sistema** (pedido do dono), nunca o Chromium embutido do Playwright:
  `default_browser.py` detecta o padrão (aqui: Edge) e o `browser.py` lança esse executável. Sem
  fallback silencioso; `BACKLOGGD_COPILOT_CHROME`/`_CHANNEL` só se o dono pedir outro.
- **Navegador real (Playwright) com perfil persistente**: o usuário faz login uma vez (`backloggd-copilot login`, janela visível). Nenhuma senha é guardada. Não implementar evasão de anti-bot (nada de spoof de TLS/fingerprint); se houver desafio, esperar/pedir execução com `BACKLOGGD_COPILOT_HEADED=1`.
- Lock de arquivo (`filelock`) serializa o uso do perfil entre MCP e web. Abrir o navegador só durante a operação.
- Leitura de listas/jogos por HTML (`parse.py`), cache em SQLite (`store.py`). Escrita (log) dirigindo a UI (`logger.py`).
- Licença **GPL-3.0** (o fluxo de log foi baseado no apploggd, GPL-3.0; parsers baseados no snekloggd, MIT). Manter créditos no README.
- Referências (clonar para consulta, não copiar código): `github.com/nik250dev/apploggd` (fluxo de log, seletores em `app/BackloggdMirror/Services/BackloggdBrowserService.cs`), `github.com/Uinelj/snekloggd` (parsers e URLs de listas/populares), `github.com/Qewertyy/Backloggd-API`.

## Estado atual (09/12/2026)
Feito e testado (`uv run pytest`, 46 testes):
- Núcleo: `config`, `parse`, `store`, `browser`, `reader`, `logger`.
- `analysis.py`, `recommend.py`, `service.py` (fachada `Copilot`, fila `pending`), `cli.py`.
- `mcp_server.py`: usa **mcp 2.x** (`from mcp.server.mcpserver import MCPServer`, não FastMCP). São 17
  ferramentas, verificadas via stdio com um cliente MCP real.
- `web/app.py` + `web/static/index.html`, conferidos no navegador com dados de exemplo.
- Plugin: `.claude-plugin/plugin.json` (com `mcpServers` inline, sem `.mcp.json` na raiz, para não
  conflitar com o projeto), `.claude-plugin/marketplace.json`, `skills/backloggd/SKILL.md`.
- Fixtures reais (salvas deslogado): página de jogo, lista "played", populares e a rejeição do Anubis.

Verificação ao vivo **concluída** em 09/12/2026 (usuário HeavenNZX, Edge):
- Anti-bot (BotStopper/Anubis) rejeita headless em tudo; aceita janela real. Padrão: janela
  minimizada (`--start-minimized`); `HEADED=1` mostra, `HEADLESS=1` força headless.
- URL das listas: `/u/<user>/games/<lista>/by/added/?page=N` (o formato antigo perde `?page=`).
  Logado são 70 jogos por página; deslogado, 40.
- Sync bate com o "Showing N games" do site (played 168, backlog 86, playing 3).
- Autocomplete, populares por gênero e `obscurity` funcionam logado e com janela.
- `logger.log_play` registrou 15 min de Dying Light: The Beast em 09/12/2026 e a sessão apareceu
  no Journal, sem ajuste de seletores.
- Nomes de gênero exibidos ≠ slugs ("RPG" → `role-playing-rpg`): o mapeamento vem dos links
  (`meta.genre_slugs`).
- Bug corrigido: `FileLock` precisa de `thread_local=False` (adquirido em `to_thread`).

Repositório: https://github.com/luismarcondesmed-art/backloggd-copilot (**público** desde 13/12/2026, a pedido do
dono). Não commitar dados pessoais (perfil, cookies, banco).

Recomendações (13/12/2026):
- `developers` = 1º nome do subtítulo ("by <estúdio>, <publicadora>"); o resto vai para
  `publishers`. Conferido em 249 jogos reais (nunca mais de dois nomes). Bancos antigos são
  migrados no `Store()` sem buscar de novo.
- Estúdio só pesa com ≥ 2 jogos avaliados (`MIN_STUDIO_GAMES`).
- `backlog_picks` separa em `already_played` os jogos do backlog que também estão em "played".

## Verificação ao vivo (obrigatória, na máquina do dono)
- `uv sync` (não precisa de `playwright install`: usa o navegador padrão instalado)
- `uv run backloggd-copilot login` → `sync` → conferir contagens contra o perfil.
- Salvar HTML real de uma lista, de uma página de jogo e de populares em `tests/fixtures/` e ajustar `parse.py` se os seletores divergirem.
- Logar uma sessão de teste curta e conferir no Backloggd; ajustar seletores do `logger.py` se necessário.
- Itens que o site pode não permitir por automação simples (marcar como limitação no README se for o caso): criar listas **no** Backloggd, mudar status (playing/backlog/wishlist) e dar nota. Listas locais já cobrem "criar listas".

## Regras
- Português brasileiro na UI e na documentação.
- Não commitar nada de `~/.backloggd-copilot` (perfil, cookies, banco).
- Não inventar dados: se algo não puder ser verificado, dizer no README.
