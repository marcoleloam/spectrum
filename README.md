# Spectrum

Spectrum é o tooling local que orquestra o trabalho nos projetos do Marco via T3 Code. Antes ele se chamava **Factory** (e parte vinha do Oráculo). Ele reúne quatro peças:

- **Manifestos de projeto** (`projects/*.toml`): perfis de gcloud, Azure, Databricks e OCI e os remotes git de cada projeto. As credenciais aparecem **só pela localização** (serviço e conta no Keychain, caminho no Secret Manager ou caminho de arquivo), nunca pelo valor.
- **Preflight**: checa logins e credenciais sem alterar nada e mostra o comando de renovação.
- **Env**: ativa os perfis de um projeto no shell ou roda um comando com eles.
- **Git credential helper**: entrega ao git o PAT da fonte declarada no manifesto.
- **Dream**: compila a wiki de um projeto no vault Obsidian a partir das transcrições do T3, com etapas de prepare, check, diff, merge e gc.

## CLI

```bash
spectrum dream prepare <projeto> [--since ISO] [--limit N] [--force]
spectrum dream check   <projeto> <branch> [--json] [--committed]
spectrum dream diff    <projeto> <branch> [--stat-only]
spectrum dream status  <projeto> [--json]
spectrum dream reindex <projeto> <branch>
spectrum dream merge   <projeto> <branch> --yes
spectrum dream discard <projeto> <branch> --yes
spectrum dream gc      <projeto> [--days 7] [--yes]

spectrum preflight <projeto|--all>          # exit 1 se uma checagem obrigatória falhar
spectrum env <projeto> -- <cmd...>          # roda o comando com os perfis do projeto
eval "$(spectrum env <projeto> --exports)"  # só exporta, sem cd
source factory-env <projeto>                # exporta e faz cd no repo (precisa de source)
spectrum git-credential get                 # protocolo de credenciais do git
spectrum projects                           # lista os manifestos
spectrum home                               # mostra o SPECTRUM_HOME
```

### Notificações Grok Bot e OpenBot

`spectrum notify watch` entrega eventos de término e pedidos pendentes aos dois
receptores de forma independente, sem conteúdo de mensagens. Grok Bot usa o JSON
original com Bearer; OpenBot mantém envelope `spectrum.t3.thread` e HMAC-SHA256.
As credenciais ficam somente no Keychain: `Spectrum.Webhook.grokbot` / `factory`
e `Spectrum.Webhook.openbot` / `spectrum`, no formato `<https-url> <secret>`.
Veja [contratos, configuração e operação](docs/notify.md).

`spectrum notify test` envia um evento real novo a cada alvo habilitado com
credencial válida e mostra os códigos HTTP por alvo. Preserve os dois itens
Keychain e todos os arquivos de estado; novos alvos começam com uma baseline
sem replay de eventos históricos.

### Contratos e handoffs

```bash
spectrum prompt new .factory/prompts/task.md --title 'Minha tarefa'
spectrum prompt check .factory/prompts/task.md
spectrum handoff new --thread-id mcp:ID-T3
spectrum handoff check .factory/handoffs --json
spectrum review mcp:ID-T3 --json
```

Prompts declaram Job, Sources, Judgment, Output e Forbidden, com defaults globais.
Cada thread escreve seu handoff com ID T3 e evidências; ambos os skeletons precisam ser preenchidos
antes de passar no check. Veja [docs/thread-contract.md](docs/thread-contract.md)
para formato TOML + Markdown, convenções e limites da validação.

### Wrappers de compatibilidade

Os comandos antigos continuam com a mesma interface:

| antigo | equivale a |
|---|---|
| `factory-dream dream-<sub> …` | `spectrum dream <sub> …` |
| `factory-preflight …` | `spectrum preflight …` |
| `factory-env <p> -- cmd` / `source factory-env <p>` | `spectrum env <p> -- cmd` |
| `factory-git-credential get` | `spectrum git-credential get` |

Após a migração, o git config de cada projeto deve apontar para `!~/.t3/spectrum/bin/factory-git-credential`. Esse caminho é um symlink para `bin/factory-git-credential` deste repo e é preservado como wrapper de compatibilidade.

## Instalação (symlinks)

O código fica neste repo. Em `~/.t3/spectrum`, exposto no `PATH` via `~/.t3/spectrum/bin`, ficam symlinks por arquivo:

```
~/.t3/spectrum/bin/{spectrum,factory-*,_*.py}   -> <repo>/bin/
~/.t3/spectrum/tests/*.py                       -> <repo>/tests/
~/.t3/spectrum/projects/*.toml                  -> <repo>/projects/
~/.t3/spectrum/README.md                        -> <repo>/README.md
~/.t3/spectrum/dreams/<p>/dream-instructions.md -> <repo>/templates/dream-instructions.<p>.md
```

Os wrappers resolvem o próprio diretório seguindo os symlinks. Por isso funcionam tanto pelo caminho em `~/.t3/spectrum/bin` quanto direto do repo. Se você criar um manifesto novo, crie-o em `projects/` aqui e ligue com `ln -s "$PWD/projects/<p>.toml" ~/.t3/spectrum/projects/`.

## `SPECTRUM_HOME`

`SPECTRUM_HOME` é o diretório de **estado** e tem como padrão `~/.t3/spectrum`. A mudança de default não move o estado existente: mova o estado manualmente, se quiser. A precedência é `SPECTRUM_HOME` não vazio, depois `FACTORY_ROOT` não vazio (alias explícito), depois o novo default. Não há busca automática no diretório legado. Dele saem:

- `projects/` (os manifestos lidos por preflight, env e git-credential);
- `dreams/<projeto>/` (worktrees, inputs, transcrições e `last-dream.json`);
- `azure/` (os `AZURE_CONFIG_DIR` isolados).

Outras variáveis:
- `FACTORY_VAULT`: vault Obsidian, padrão `~/Obsidian/Oraculo`.
- `FACTORY_T3_STATE`: SQLite do T3, padrão `~/.t3/userdata/statev2.sqlite`.
- `FACTORY_CRED_TIMEOUT` e `FACTORY_CRED_DEBUG=1`: ajustes do helper de credencial; o debug não mostra o segredo.
- `FACTORY_PREFLIGHT_TIMEOUT`: timeout do preflight.

As variáveis exportadas por `env` mantêm os nomes antigos (`FACTORY_PROJECT`, `FACTORY_REPO`).

## Instruções de dream

`spectrum dream prepare` procura as instruções nesta ordem:
1. `<vault>/projects/<id>/dream-instructions.md`
2. `$SPECTRUM_HOME/dreams/<projeto>/dream-instructions.md`
3. `templates/dream-instructions.<projeto>.md`
4. `templates/dream-instructions.template.md`
5. o texto embutido no script

## O que fica fora do Git

Fica tudo em `~/.t3/spectrum` e está coberto pelo `.gitignore`:

- `azure/`: `az.sess`, `azureProfile.json` e os caches do Azure CLI;
- execuções de dream: `dreams/*/YYYY-MM-DD/wiki` (worktrees), `inputs/` (transcrições, `decision.json`, `deletions.json`, manifest, export), `PROMPT.md`, `DIFF-SUMMARY*`;
- `last-dream.json` e os backups dele;
- `run/`, logs, `preflight-last.txt`;
- `registry.json`, `auth-inventory.*`, `oraculo-*.json`, `pr-candidates.md`;
- qualquer `.bak`, `__pycache__`, `.env*` e chaves.

## Testes

Sem dependências e sem pytest:

```bash
python3 tests/run_all.py                 # todos
python3 tests/test_factory_dream.py      # só o dream
python3 tests/test_spectrum_cli.py       # CLI e wrappers
```

Requer Python 3.11+ (`tomllib`). Os wrappers preferem `/opt/homebrew/bin/python3`.

## Regras

- Nunca grave um valor de segredo num manifesto, no código ou na documentação. Use só a localização.
- Push, merge e deploy continuam exigindo o ok explícito do Marco.
- O `dream merge` só escreve no `master` do vault com `--yes`.

O diretório `projects/` traz só um manifesto de exemplo (`projects/example.toml`).
