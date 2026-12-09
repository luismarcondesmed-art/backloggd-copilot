"""Servidor MCP (stdio) do Backloggd Copilot.

Ferramentas que abrem o navegador (sync, busca online, log, descobrir) levam alguns segundos e
dependem de você ter feito `backloggd-copilot login` uma vez. As demais usam só o cache local.
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .service import Copilot

INSTRUCTIONS = """\
Copiloto do Backloggd do usuário. Responda em português do Brasil.
- Comece por `library_summary` ou `taste_profile` para conhecer o gosto do usuário. Se a biblioteca
  estiver vazia ou desatualizada, rode `sync_library` (abre o navegador, pode levar alguns minutos).
- Para registrar jogatina use `log_play` (soma minutos ao dia escolhido no diário do Backloggd).
  Confirme jogo, data e duração com o usuário antes se algo estiver ambíguo.
- Recomendações: `recommend_from_backlog` (o que jogar do backlog), `discover_games` (jogos novos),
  `ideas_context` (contexto para sugerir algo agora). Sempre explique o porquê com os dados.
- Listas criadas aqui são locais (`create_list`, `add_to_list`, `export_list`); o Backloggd não
  recebe essas listas automaticamente.
"""

mcp = MCPServer("backloggd", instructions=INSTRUCTIONS)
_copilot: Copilot | None = None

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
READ_WEB = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE_LOCAL = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)


def copilot() -> Copilot:
    global _copilot
    if _copilot is None:
        _copilot = Copilot()
    return _copilot


def _brief(game: dict) -> dict[str, Any]:
    keys = ("slug", "name", "year", "list_type", "user_rating", "avg_rating", "genres", "platforms")
    return {k: game.get(k) for k in keys if game.get(k) not in (None, [], "")}


@mcp.tool(annotations=READ)
def status() -> dict:
    """Usuário configurado, contagem por lista, data do último sync e sessões pendentes."""
    return copilot().status()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
async def sync_library(details: int = 40, lists: list[str] | None = None) -> dict:
    """Atualiza o cache local com as listas do Backloggd (played, playing, backlog, wishlist).

    details: quantos jogos sem detalhes (gênero, plataforma, nota média) buscar nesta rodada.
    lists: subconjunto de listas a sincronizar; padrão = todas.
    """
    return await copilot().sync(details=details, lists=lists)


@mcp.tool(annotations=READ)
def library_summary() -> dict:
    """Análise da biblioteca: contagens, distribuição de notas, gêneros, plataformas, décadas,
    média por gênero e jogos mais bem avaliados."""
    return copilot().summary()


@mcp.tool(annotations=READ)
def list_games(list_type: str | None = None, query: str | None = None, sort: str = "added",
               limit: int = 50) -> list[dict]:
    """Lista jogos do cache local.

    list_type: played | playing | backlog | wishlist (vazio = todas).
    sort: added | title | rating | year | avg.
    """
    return [_brief(g) for g in copilot().library(list_type, query, sort, limit)]


@mcp.tool(annotations=READ_WEB)
async def search_game(query: str) -> dict:
    """Procura um jogo pelo nome na sua biblioteca e no Backloggd. Devolve slugs."""
    return await copilot().search(query)


@mcp.tool(annotations=READ_WEB)
async def get_game(slug: str, refresh: bool = False) -> dict:
    """Detalhes de um jogo (gêneros, plataformas, nota média, descrição, em quais listas está)."""
    return await copilot().game(slug, refresh=refresh)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                      idempotentHint=False, openWorldHint=True))
async def log_play(game: str, minutes: int, date: str | None = None, started: bool = False,
                   finished: bool = False, note: str | None = None, tags: list[str] | None = None,
                   privacy: str | None = None) -> dict:
    """Registra uma sessão de jogo no diário do Backloggd (soma ao tempo já registrado no dia).

    game: nome ou slug do jogo. minutes: duração da sessão.
    date: 'hoje' (padrão), 'ontem', AAAA-MM-DD ou DD/MM/AAAA.
    started/finished: marca a sessão como início/fim da jogatina.
    privacy: public | friends | private | default (privacidade da nota).
    Se falhar, a sessão fica na fila (veja pending_logs).
    """
    return await copilot().log_play(game, minutes, when=date, started=started, finished=finished,
                                    note=note, tags=tags, privacy=privacy)


@mcp.tool(annotations=READ)
def pending_logs(include_done: bool = False) -> list[dict]:
    """Sessões registradas por aqui. Por padrão só as pendentes (que falharam ao enviar)."""
    return copilot().plays(status=None if include_done else "pending")


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
async def retry_pending() -> dict:
    """Tenta enviar de novo ao Backloggd as sessões pendentes."""
    return await copilot().retry_pending()


@mcp.tool(annotations=READ)
def taste_profile() -> dict:
    """Perfil de gosto: peso por gênero e estúdio, calculado das suas notas em relação à sua média."""
    return copilot().taste_profile()


@mcp.tool(annotations=READ)
def recommend_from_backlog(limit: int = 10, include_wishlist: bool = False) -> dict:
    """Ordena o backlog (e opcionalmente a wishlist) por afinidade com o seu perfil, com motivos."""
    return copilot().backlog_picks(limit=limit, include_wishlist=include_wishlist)


@mcp.tool(annotations=READ_WEB)
async def discover_games(genres: list[str] | None = None, obscurity: int | None = None,
                         limit: int = 12) -> dict:
    """Jogos populares nos seus gêneros favoritos (ou nos gêneros pedidos) que você ainda não tem.

    genres: nomes ou slugs de gênero (ex.: 'Role-playing (RPG)' ou 'role-playing-rpg').
    obscurity: 0-100, filtro de obscuridade da página de populares do Backloggd.
    """
    return await copilot().discover(genres=genres, obscurity=obscurity, limit=limit)


@mcp.tool(annotations=READ)
def ideas_context(mood: str | None = None, minutes_available: int | None = None) -> dict:
    """Contexto para sugerir o que jogar agora: gêneros favoritos, jogando, melhores do backlog e
    sessões recentes. Use com o humor e o tempo disponível do usuário."""
    return copilot().ideas_context(mood=mood, minutes_available=minutes_available)


@mcp.tool(annotations=WRITE_LOCAL)
def create_list(name: str, description: str = "") -> dict:
    """Cria uma lista local de jogos (não é publicada no Backloggd)."""
    return copilot().create_list(name, description)


@mcp.tool(annotations=WRITE_LOCAL)
async def add_to_list(name: str, games: list[str], notes: list[str] | None = None) -> dict:
    """Adiciona jogos (nomes ou slugs) a uma lista local; cria a lista se não existir.
    notes: comentário opcional por jogo, na mesma ordem."""
    return await copilot().add_to_list(name, games, notes)


@mcp.tool(annotations=READ)
def get_lists() -> list[dict]:
    """Listas locais e seus jogos."""
    return copilot().lists()


@mcp.tool(annotations=READ)
def export_list(name: str, format: str = "markdown") -> str:
    """Exporta uma lista local como markdown, csv ou json."""
    return copilot().export_list(name, format)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
