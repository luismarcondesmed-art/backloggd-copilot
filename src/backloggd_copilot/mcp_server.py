"""Servidor MCP (stdio) do Backloggd Copilot.

Ferramentas que abrem o navegador (sync, busca, log, status, nota, listas do Backloggd) levam
alguns segundos. Com a conta conectada (`connect_account`), o login é feito sozinho quando a sessão
expira. As demais usam só o cache local.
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
- Conta: `account_status` diz se o login automático está configurado. Se uma ferramenta disser que
  não há sessão, chame `connect_account`: abre uma janela no PC do usuário para ele digitar usuário e
  senha (vão para o cofre do sistema). NUNCA peça a senha no chat.
- Ações na conta (pode fazer direto quando o pedido for claro): `set_game_status` (played, playing,
  backlog, wishlist; played aceita completed/abandoned/retired/shelved), `rate_game` (0,5 a 5),
  `like_game`, `game_state` (como o jogo está na conta). Listas no Backloggd: `backloggd_lists`,
  `create_backloggd_list`, `update_backloggd_lists`, `publish_list` (envia uma lista local).
- Remover coisas da conta (tirar status, nota ou jogo de lista) só se o usuário pediu isso.
- Listas locais (`create_list`, `add_to_list`, `export_list`) ficam só no PC até `publish_list`.
"""

mcp = MCPServer("backloggd", instructions=INSTRUCTIONS)
_copilot: Copilot | None = None

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
READ_WEB = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE_LOCAL = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
WRITE_ACCOUNT = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=True)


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
    """Cria uma lista local de jogos (só no PC; para enviar ao Backloggd use publish_list)."""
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


# ---- conta e ações no Backloggd ------------------------------------------------
@mcp.tool(annotations=READ)
def account_status() -> dict:
    """Se o login automático está configurado (usuário salvo, senha no cofre) e o último erro."""
    return copilot().account_status()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
async def connect_account() -> dict:
    """Abre uma janela no computador do usuário para ele digitar usuário e senha do Backloggd.

    A senha vai direto para o cofre do sistema (não passa pelo chat) e passa a ser usada para entrar
    sozinho quando a sessão expirar. Avise o usuário que a janela vai abrir e espere ele preencher.
    """
    return await copilot().connect_account()


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
def forget_account() -> dict:
    """Apaga usuário e senha salvos (a sessão do navegador continua até expirar)."""
    return copilot().forget_account()


@mcp.tool(annotations=READ_WEB)
async def game_state(game: str) -> dict:
    """Como o jogo está na conta: played (e tipo), playing, backlog, wishlist, nota e curtida."""
    return await copilot().game_state(game)


@mcp.tool(annotations=WRITE_ACCOUNT)
async def set_game_status(game: str, status: str, on: bool = True, played_type: str | None = None) -> dict:
    """Marca ou desmarca um status do jogo na conta do Backloggd.

    status: played | playing | backlog | wishlist. on=false desmarca.
    played_type (só com played): played | completed | retired | shelved | abandoned.
    Não faz nada se o jogo já estiver no estado pedido.
    """
    return await copilot().set_status(game, status, on, played_type)


@mcp.tool(annotations=WRITE_ACCOUNT)
async def rate_game(game: str, stars: float | None) -> dict:
    """Dá nota ao jogo (0,5 a 5 estrelas, passos de 0,5). stars=0 ou vazio remove a nota.
    No Backloggd, dar nota também marca o jogo como played."""
    return await copilot().rate(game, stars)


@mcp.tool(annotations=WRITE_ACCOUNT)
async def like_game(game: str, on: bool = True) -> dict:
    """Curte (on=true) ou descurte o jogo."""
    return await copilot().like(game, on)


@mcp.tool(annotations=READ_WEB)
async def backloggd_lists(game: str | None = None) -> list[dict]:
    """Listas da conta no Backloggd. Com `game`, diz em quais o jogo já está (has_game)."""
    return await copilot().backloggd_lists(game)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
async def create_backloggd_list(title: str, games: list[str] | None = None, ranked: bool = False) -> dict:
    """Cria uma lista na conta do Backloggd (pública, como as do site) e adiciona os jogos na ordem."""
    return await copilot().create_backloggd_list(title, games, ranked)


@mcp.tool(annotations=WRITE_ACCOUNT)
async def update_backloggd_lists(game: str, add: list[str] | None = None,
                                 remove: list[str] | None = None) -> dict:
    """Põe o jogo nas listas `add` e tira das listas `remove` (nomes das listas do Backloggd)."""
    return await copilot().update_backloggd_lists(game, add, remove)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
async def publish_list(name: str, ranked: bool = False) -> dict:
    """Cria no Backloggd uma lista igual à lista local `name` (mesmos jogos, mesma ordem)."""
    return await copilot().publish_list(name, ranked)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
