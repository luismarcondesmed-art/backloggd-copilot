"""Linha de comando: login, sync, status, log, retry, web e mcp."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys


def _print(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="backloggd-copilot", description="Copiloto do Backloggd.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("login", help="abre o navegador para você entrar no Backloggd (uma vez)")
    sp.add_argument("--timeout", type=float, default=300)

    sp = sub.add_parser("sync", help="atualiza o cache local com suas listas")
    sp.add_argument("--details", type=int, default=40, help="jogos sem detalhes a buscar (padrão 40)")
    sp.add_argument("--lists", nargs="*", help="played playing backlog wishlist")

    sub.add_parser("status", help="mostra o estado do cache")

    sp = sub.add_parser("log", help="registra uma sessão de jogo")
    sp.add_argument("game", help="nome ou slug do jogo")
    sp.add_argument("minutes", type=int)
    sp.add_argument("--date", help="hoje, ontem, AAAA-MM-DD ou DD/MM/AAAA")
    sp.add_argument("--started", action="store_true")
    sp.add_argument("--finished", action="store_true")
    sp.add_argument("--note")
    sp.add_argument("--tags", nargs="*")
    sp.add_argument("--privacy", choices=["public", "friends", "private", "default"])

    sub.add_parser("retry", help="reenvia sessões pendentes")

    sp = sub.add_parser("web", help="abre a interface web local")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8765)

    sub.add_parser("mcp", help="servidor MCP via stdio")

    args = p.parse_args(argv)

    if args.cmd == "mcp":
        from .mcp_server import main as mcp_main

        mcp_main()
        return 0
    if args.cmd == "web":
        import uvicorn

        print(f"Backloggd Copilot em http://{args.host}:{args.port}")
        uvicorn.run("backloggd_copilot.web.app:app", host=args.host, port=args.port, log_level="warning")
        return 0
    if args.cmd == "login":
        from .service import login

        user = asyncio.run(login(timeout=args.timeout))
        print(f"Logado como {user}. A sessão fica salva no perfil local do navegador.")
        return 0

    from .service import Copilot

    cp = Copilot()
    if args.cmd == "status":
        _print(cp.status())
    elif args.cmd == "sync":
        _print(asyncio.run(cp.sync(details=args.details, lists=args.lists)))
    elif args.cmd == "log":
        res = asyncio.run(cp.log_play(args.game, args.minutes, when=args.date, started=args.started,
                                      finished=args.finished, note=args.note, tags=args.tags,
                                      privacy=args.privacy))
        _print(res)
        return 0 if res.get("ok") else 1
    elif args.cmd == "retry":
        _print(asyncio.run(cp.retry_pending()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
