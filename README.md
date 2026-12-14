# Backloggd Copilot

Copiloto pessoal para o [Backloggd](https://backloggd.com): registra sessões de jogo no seu diário,
analisa sua biblioteca, recomenda o que jogar e monta listas. Funciona de dois jeitos:

- **Chatbot**: servidor MCP + plugin do Claude Code / Claude Desktop ("joguei 1h30 de Hades ontem",
  "o que eu jogo hoje com 40 minutos?", "monta uma lista de metroidvanias curtos").
- **Web local**: interface minimalista em `http://127.0.0.1:8765` com abas Biblioteca, Registrar,
  Análises, Descobrir e Listas, tema claro/escuro.

> Projeto não oficial, sem relação com o Backloggd. Ele usa a sua própria conta, num navegador
> real, no seu computador.

## Como funciona

- O Backloggd não tem API pública. O projeto abre o **seu navegador padrão** (via Playwright) com
  um perfil próprio em `~/.backloggd-copilot/browser-profile`, separado do perfil que você usa no
  dia a dia. A sessão fica salva nesse perfil. O navegador padrão precisa ser baseado em Chromium (Edge, Chrome, Brave, Vivaldi,
  Opera). Firefox e Safari não podem ser controlados assim; nesse caso, aponte outro navegador
  com `BACKLOGGD_COPILOT_CHROME`.
- **Conta conectada (opcional, recomendado)**: você digita usuário e senha uma vez numa janela local
  (`backloggd-copilot account`, botão "Conectar conta" na web ou a ferramenta `connect_account` no
  chat). A senha vai para o **cofre do sistema** (Gerenciador de Credenciais do Windows, Keychain,
  Secret Service) via `keyring`, nunca para arquivo do projeto nem para a conversa com o Claude.
  Quando a sessão expira, o projeto entra sozinho com ela. Se o site recusar a senha, ele **não
  tenta de novo** até você reconectar, para não arriscar bloqueio da conta. Sem conta conectada,
  `backloggd-copilot login` abre a janela para você entrar à mão, como antes.
- A leitura (listas e páginas de jogo) é feita pelo HTML; o resultado fica num cache SQLite
  (`~/.backloggd-copilot/library.db`). Análises e recomendações usam só esse cache.
- O registro de sessões dirige a interface do site (botão de log → Journal → dia → modal).
- Status, nota, curtida e listas do Backloggd chamam as mesmas rotas que os botões da página do jogo
  chamam, de dentro do navegador logado e com o token CSRF da página. Antes de agir, o estado é lido
  da página, então pedir "backlog" para um jogo que já está no backlog não o tira de lá.
- Um lock de arquivo impede que o MCP e a web usem o perfil ao mesmo tempo. O navegador só fica
  aberto durante cada operação.
- O navegador abre numa janela real **minimizada** (o site rejeita o modo headless).
  `BACKLOGGD_COPILOT_HEADED=1` mostra a janela normalmente; `BACKLOGGD_COPILOT_HEADLESS=1` força
  o modo sem janela.
- Não há evasão de anti-bot. Se o site responder com desafio/bloqueio, a operação falha com
  `BlockedError`.

## Instalação

Requer [uv](https://docs.astral.sh/uv/) (ele instala o Python 3.12 sozinho).

```powershell
git clone https://github.com/<seu-usuario>/backloggd-copilot
cd backloggd-copilot
uv sync
uv run backloggd-copilot account   # janela para salvar usuário e senha (login automático)
uv run backloggd-copilot sync      # lê suas listas e busca detalhes de 40 jogos
```

Rode `sync` de novo (ou `sync --details 200`) para completar os detalhes (gênero, plataforma, nota
média) dos jogos. As recomendações ficam melhores quanto mais jogos com nota e detalhes.

## Uso no Claude Code / Claude Desktop

**Como plugin do Claude Code** (traz o servidor MCP e a skill `backloggd`):

```
/plugin marketplace add luismarcondesmed-art/backloggd-copilot
/plugin install backloggd-copilot@backloggd-copilot
```

Ou pelo terminal: `claude plugin marketplace add luismarcondesmed-art/backloggd-copilot` e
`claude plugin install backloggd-copilot@backloggd-copilot`. Requer `uv` no PATH; na primeira
vez o servidor instala as dependências e pode demorar um pouco. Para desenvolver, use o caminho
de um clone local no lugar de `luismarcondesmed-art/backloggd-copilot`.

**Só o servidor MCP** (Claude Code):

```powershell
claude mcp add backloggd -- uv run --quiet --directory C:\caminho\para\backloggd-copilot backloggd-copilot-mcp
```

No Claude Desktop, adicione ao `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "backloggd": {
      "command": "uv",
      "args": ["run", "--quiet", "--directory", "C:\\caminho\\para\\backloggd-copilot", "backloggd-copilot-mcp"]
    }
  }
}
```

### Ferramentas MCP

| Ferramenta | O que faz |
|---|---|
| `status` | usuário, contagens, último sync, sessões pendentes |
| `sync_library` | atualiza o cache a partir do Backloggd (abre o navegador) |
| `library_summary` | contagens, distribuição de notas, gêneros, plataformas, décadas, média por gênero |
| `list_games` | lista jogos do cache com filtro e ordenação |
| `search_game` / `get_game` | busca por nome (autocomplete do site) e detalhes de um jogo |
| `log_play` | registra uma sessão no diário (soma ao tempo já registrado no dia) |
| `pending_logs` / `retry_pending` | sessões que falharam ao enviar e reenvio |
| `taste_profile` | peso por gênero/estúdio a partir das suas notas |
| `recommend_from_backlog` | backlog (e wishlist) ordenados por afinidade, com motivos |
| `discover_games` | jogos populares nos seus gêneros favoritos que você ainda não tem |
| `ideas_context` | pacote de contexto para o assistente sugerir o que jogar agora |
| `create_list` / `add_to_list` / `get_lists` / `export_list` | listas locais (markdown, csv, json) |
| `account_status` / `connect_account` / `forget_account` | login automático: estado, janela para salvar usuário e senha, apagar |
| `game_state` | como o jogo está na sua conta (status, tipo de played, nota, curtida) |
| `set_game_status` | marca/desmarca played, playing, backlog, wishlist; played aceita completed, retired, shelved, abandoned |
| `rate_game` | nota de 0,5 a 5 (0 remove); no Backloggd, dar nota também marca como played |
| `like_game` | curte/descurte |
| `backloggd_lists` / `create_backloggd_list` / `update_backloggd_lists` | listas na conta do Backloggd |
| `publish_list` | cria no Backloggd uma cópia de uma lista local |

## Uso pela web

```powershell
uv run backloggd-copilot web       # http://127.0.0.1:8765
```

Clique num jogo da Biblioteca para mudar status, tipo de "jogado", nota e curtida na conta. Na aba
Listas, "Publicar no Backloggd" cria a lista no site.

## Linha de comando

```powershell
uv run backloggd-copilot status
uv run backloggd-copilot log "Hades" 90 --date ontem --note "chegou no Elysium"
uv run backloggd-copilot retry
uv run backloggd-copilot account            # janela; ou: account --login usuario (senha no terminal)
uv run backloggd-copilot account status     # ou: account forget
uv run backloggd-copilot mark "Bloodborne" playing
uv run backloggd-copilot mark "Hades" played --type completed
uv run backloggd-copilot rate "Hades" 4.5
```

`--date` aceita `hoje`, `ontem`, `AAAA-MM-DD` ou `DD/MM/AAAA`. Se o envio falhar, a sessão fica na
fila local e pode ser reenviada com `retry` (ou pela aba Registrar).

## Recomendações: a conta

- **Perfil de gosto**: para cada gênero, `peso = média(sua nota − sua média) × ln(1 + n)`, usando os
  jogos "played" com nota. Gêneros que você avalia acima da sua média ficam positivos; `n` grande
  dá mais confiança.
- **Do backlog**: soma dos pesos dos gêneros do jogo ÷ √(nº de gêneros), + metade do peso do
  estúdio (se positivo), + `0,4 × (média da comunidade − 3)`.
- **Descobrir**: páginas de populares por gênero (`/games/lib/popular/genre:<slug>/`), sem os
  jogos que já estão na sua biblioteca.

## Limites e o que foi verificado

Verificado no site real em 09/12/2026, com Microsoft Edge:

- **Leitura das listas** (`/u/<usuário>/games/<lista>/by/added/?page=N`): as contagens batem com o
  "Showing N games" do site. O formato antigo das URLs redireciona e perde a paginação.
- **Página de jogo, autocomplete, populares por gênero e filtro de obscuridade.**
- **Registro no diário**: uma sessão de 15 min foi registrada e apareceu no Journal.
- **Anti-bot**: o site (BotStopper/Anubis) **rejeita o modo headless**, mas aceita o navegador com
  janela. Por isso o padrão é uma janela real que abre **minimizada**. Se o site mudar e passar a
  bloquear também isso, as operações falham com `BlockedError`; não há tentativa de contornar.

Outros limites:

- O fluxo de registro depende dos IDs atuais do site (`#journal-nav`, `#play_date_hours`…). Se o
  Backloggd mudar a interface, o erro aponta o seletor que falhou e a sessão fica pendente.
- A conta "Games Played" do perfil pode diferir um pouco da lista "played" (165 × 168 no teste);
  o projeto usa a lista.
- **Ações na conta (status, nota, curtida, listas do Backloggd)**: as rotas foram lidas do
  JavaScript do site em 14/12/2026 e a **leitura** do estado foi conferida ao vivo (Hades:
  Completed, ★4,5; Bloodborne: Backlog). Escrita ao vivo: curtir e descurtir Hades (POST e DELETE
  com o token CSRF) funcionou e foi conferido relendo a página. Status, nota e listas usam o mesmo
  mecanismo, mas só foram testados contra um site simulado; confira na primeira vez que usar. Listas criadas pelo projeto ficam sem descrição (edite no site se quiser).
  O Backloggd exige e-mail confirmado para criar listas.
- **Login automático**: testado contra uma página simulada com o mesmo formulário do site
  (`#user_login`, `#user_password`, `#user_remember_me`). A página real de login não tem captcha
  (14/12/2026); se passar a ter, o login automático falha e é preciso entrar com `login`.

## Desenvolvimento

```powershell
uv run pytest
uv run python scripts/save_fixtures.py <usuario>   # salva HTML real de páginas públicas em tests/fixtures/
```

Os dados locais ficam em `~/.backloggd-copilot` (ou em `BACKLOGGD_COPILOT_HOME`) e nunca vão para o
repositório. Outras variáveis: `BACKLOGGD_COPILOT_HEADED=1` (mostra a janela),
`BACKLOGGD_COPILOT_CHROME` (caminho de outro navegador, no lugar do padrão),
`BACKLOGGD_COPILOT_CHANNEL` (ex.: `chrome`, `msedge`).

## Créditos e licença

- Fluxo de registro baseado no [apploggd](https://github.com/nik250dev/apploggd) (GPL-3.0).
- Parsers e URLs de listas/populares baseados no [snekloggd](https://github.com/Uinelj/snekloggd) (MIT).
- Referência adicional: [Backloggd-API](https://github.com/Qewertyy/Backloggd-API).

Licença: [GPL-3.0-or-later](LICENSE).
