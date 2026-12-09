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
- **Navegador real (Playwright) com perfil persistente**: o usuário faz login uma vez (`backloggd-copilot login`, janela visível). Nenhuma senha é guardada. Não implementar evasão de anti-bot (nada de spoof de TLS/fingerprint); se houver desafio, esperar/pedir execução com `BACKLOGGD_COPILOT_HEADED=1`.
- Lock de arquivo (`filelock`) serializa o uso do perfil entre MCP e web. Abrir o navegador só durante a operação.
- Leitura de listas/jogos por HTML (`parse.py`), cache em SQLite (`store.py`). Escrita (log) dirigindo a UI (`logger.py`).
- Licença **GPL-3.0** (o fluxo de log foi baseado no apploggd, GPL-3.0; parsers baseados no snekloggd, MIT). Manter créditos no README.
- Referências (clonar para consulta, não copiar código): `github.com/nik250dev/apploggd` (fluxo de log, seletores em `app/BackloggdMirror/Services/BackloggdBrowserService.cs`), `github.com/Uinelj/snekloggd` (parsers e URLs de listas/populares), `github.com/Qewertyy/Backloggd-API`.

## Estado atual
Feito (escrito, ainda NÃO testado contra o site real):
- `config.py`, `parse.py`, `store.py`, `browser.py`, `reader.py`, `logger.py`.

Falta fazer:
1. `analysis.py`: resumo (contagem por lista, distribuição de notas, gêneros/plataformas/décadas, média por gênero).
2. `recommend.py`: perfil de gosto (peso por gênero = média de (nota − média do usuário) × log(1+n)); `backlog_picks` (ordenar backlog por afinidade); `discover` (candidatos de `/games/lib/popular/genre:<slug>;obscurity:<0-100>/` sem os jogos já na biblioteca, com justificativa).
3. `service.py`: fachada `Copilot` (status, sync, summary, library, search, game, log_play com fila `pending` no SQLite se falhar, listas locais criar/exportar, recomendações).
4. `mcp_server.py` (FastMCP, stdio): ferramentas `sync_library`, `library_summary`, `list_games`, `search_game`, `get_game`, `log_play`, `pending_logs`, `taste_profile`, `recommend_from_backlog`, `discover_games`, `create_list`, `add_to_list`, `export_list`, `ideas_context`.
5. `web/app.py` (FastAPI) + `web/static/index.html`: UI minimalista em pt-BR (abas Biblioteca, Registrar, Análises, Descobrir, Listas), tema claro/escuro, sem framework pesado; endpoints `/api/*`.
6. `cli.py`: `login`, `sync`, `web`, `mcp`, `log`.
7. Plugin do Claude: `.claude-plugin/plugin.json`, `.mcp.json` (comando `uv run --directory … backloggd-copilot-mcp`), `skills/backloggd/SKILL.md` (como usar as ferramentas, tom, fluxo de recomendação).
8. Testes (`pytest`): parsers com fixtures HTML **reais** salvas de páginas públicas; store; análise/recomendação; aritmética do log; API web com `TestClient`; fluxo do `logger.py` contra uma página-mock local.
9. README (instalação, login, uso no Claude Code, uso web, limites), `git commit`, criar repo no GitHub (`gh repo create backloggd-copilot --public --source=. --push`).

## Verificação ao vivo (obrigatória, na máquina do dono)
- `uv sync && uv run playwright install chromium`
- `uv run backloggd-copilot login` → `sync` → conferir contagens contra o perfil.
- Salvar HTML real de uma lista, de uma página de jogo e de populares em `tests/fixtures/` e ajustar `parse.py` se os seletores divergirem.
- Logar uma sessão de teste curta e conferir no Backloggd; ajustar seletores do `logger.py` se necessário.
- Itens que o site pode não permitir por automação simples (marcar como limitação no README se for o caso): criar listas **no** Backloggd, mudar status (playing/backlog/wishlist) e dar nota. Listas locais já cobrem "criar listas".

## Regras
- Português brasileiro na UI e na documentação.
- Não commitar nada de `~/.backloggd-copilot` (perfil, cookies, banco).
- Não inventar dados: se algo não puder ser verificado, dizer no README.
