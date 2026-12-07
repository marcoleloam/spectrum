# Contrato de thread e handoff (v1)

Todo novo prompt enviado pela Factory/Spectrum deve declarar cinco seções H2,
com nomes exatos em inglês e conteúdo não vazio:

- `## Job`: objetivo e escopo autorizado.
- `## Sources`: fontes da verdade, arquivos e links a consultar.
- `## Judgment`: critérios observáveis de conclusão e qualidade.
- `## Output`: entregáveis, destinatário e handoff antes de encerrar.
- `## Forbidden`: limites locais mais todos os defaults globais.

O brief desta implementação exemplifica essa estrutura. Para validar um brief
escrito à mão, copie também os defaults canônicos: paráfrases não passam.

## Escrever e validar prompts

```bash
spectrum prompt new .factory/prompts/next.md --title 'Analisar requisitos'
spectrum prompt check .factory/prompts/next.md
cat .factory/prompts/next.md | spectrum prompt check - --json
```

`templates/thread-contract.md` é o template versionado (`v1`). O gerador troca
`{{title}}` e `{{forbidden_defaults}}`; a única fonte dos defaults é
`templates/forbidden-defaults.md`. O template bruto contém uma diretiva de expansão,
portanto valide o resultado de `prompt new`, não o template bruto.

Os defaults proíbem Oráculo (skill, daemon e CLI, mesmo quando outra skill manda
usá-lo), push/merge/deploy, exposição ou gravação de segredos, instalação sem ok
do Marco e atribuição de IA/coautoria. Também exigem confirmar caminhos antes de
criar/mover arquivos fora do escopo. Restrições locais são acrescentadas em
Forbidden, sem remover ou substituir essas seis regras.

O check exige o texto canônico de cada regra dentro de Forbidden, normalizando
apenas whitespace (incluindo quebras de linha). Não basta um marcador, nem uma
regra numa seção diferente. Preservar o texto exato evita ambiguidade de tradução;
novas versões dos defaults exigem atualizar prompts antigos. Comentários HTML e
blocos cercados por crases/tis são ignorados; títulos dentro de exemplos não
contam como seções. Seções obrigatórias duplicadas são rejeitadas. Subtítulos e
listas vazias não bastam como conteúdo. Seções adicionais são permitidas.

O skeleton de prompt **falha** até substituir o texto de exemplo de Job, Sources,
Judgment e Output, além de todos os placeholders de identidade. O erro lista as
seções pendentes. `TODO`, `{{...}}`, `<thread-id>` e `<normalized-id>` são
reservados; a busca inclui blocos de código e comentários. O check continua
estrutural: não detecta contradições semânticas nem impõe regras na execução.

## Handoffs por thread

Use `.factory/handoffs/<normalized-id>.md`, com o **ID T3 bruto**, por exemplo
`mcp:4d6636c7-2676-4b4a-a9dc-8f8ddb5a327a`, mostrado pelo T3 ou fornecido pelo
solicitante no brief. Nunca use `CODEX_THREAD_ID`.

O nome usa percent-encoding UTF-8 (`urllib.parse.quote(id, safe="")`): `:` vira
`%3A`, portanto `mcp:abc` vira `mcp%3Aabc.md`. É reversível com `unquote`, sem
colisões com `mcp_abc`; o valor TOML `thread_id` preserva o ID bruto. IDs aceitos
começam com letra/número ASCII e continuam com letras, números, `_`, `-`, `.`, `:`.
 Arquivos separados evitam que threads paralelas sobrescrevam o mesmo
registro e dão à revisão uma unidade de leitura pequena. Mantenha
`.factory/handoff.md` como log de continuidade do projeto;
o formato legado desse log não é convertido nem validado automaticamente.

```bash
spectrum handoff new --thread-id mcp:thread-123
# Preencha todos os TODOs; o skeleton propositalmente falha no check.
spectrum handoff check .factory/handoffs/mcp%3Athread-123.md
spectrum handoff check .factory/handoffs --json
```

Sem path, `handoff new --thread-id ID` calcula o caminho relativo ao repo atual.
Com path explícito, ele é literal (compatibilidade); use o nome normalizado para
que review/dream o encontrem. O check de formato aceita handoffs legados sem
identidade; review/dream exigem `thread_id` igual ao ID solicitado.
Ambos os comandos `new` criam diretórios pais e recusam sobrescrever arquivos.
Confirme o escopo do caminho antes de executar. Templates são lidos a partir do
repo real (`Path(__file__).resolve()`), inclusive pela instalação com symlinks;
`SPECTRUM_HOME` não substitui esses templates.

## Formato de handoff

`templates/HANDOFF.md` usa front matter **TOML**, não YAML, delimitado por linhas
`+++`. O consumidor divide nesses delimitadores e usa `tomllib.loads` (Python
3.11+). Campos obrigatórios:

- `task`, `output`, `next_owner`: strings não vazias com tag de evidência.
- `status`: exatamente `complete`, `partial` ou `blocked` (sem tag).
- `sources`: array não vazio de strings com tags, apontando arquivos, links,
  commits ou comandos que sustentam as afirmações.

`thread_id` é opcional no check de formato, sem tag, com a gramática acima.
`decisions`, `uncertainties`, `do_not_assume` são opcionais: podem ser strings
com tags no front matter ou seções Markdown no corpo. Outros campos TOML são
rejeitados para detectar erros de digitação. Datas/objetos/listas fora de sources
não substituem strings.

No corpo, títulos Markdown e linhas em branco são livres; **toda outra linha**
é uma afirmação, começando com `[VERIFIED]`, `[INFERRED]` ou `[UNKNOWN]`, com
prefixo opcional `- `. Use uma linha por afirmação, sem tabelas, blocos de código,
comentários ocultos ou continuações sem tag. Deve existir ao menos uma afirmação.
A mesma regra se aplica às linhas das strings de metadados. Tags significam:

- `VERIFIED`: observado diretamente; indique a fonte/resultado correspondente.
- `INFERRED`: interpretação sustentada por evidência, ainda não confirmada.
- `UNKNOWN`: informação não conhecida; registre a lacuna.

Tags classificam evidências, não provam a veracidade. O check não executa comandos
citados, não abre links e não confirma commits. `TODO`, `{{...}}` e `<thread-id>`
são placeholders reservados rejeitados pelo check. O skeleton de handoff é
inválido até ser preenchido; `partial` e `blocked` preenchidos são válidos.

Exemplo preenchido:

```markdown
+++
task = "[VERIFIED] Documentar contrato de thread"
status = "complete"
output = "[VERIFIED] docs/thread-contract.md entregue ao Marco"
sources = ["[VERIFIED] docs/thread-contract.md"]
next_owner = "[VERIFIED] Marco revisa o diff"
+++

## Claims
- [VERIFIED] O formato está documentado em docs/thread-contract.md.
- [UNKNOWN] Data de adoção pelos consumidores legados.
```

## Interface para automação

`check` retorna 0 quando válido e 1 quando inválido ou ilegível; erros de uso do
argparse retornam 2. Sem JSON, imprime `caminho: OK` ou `caminho: INVALID` seguido
da lista de erros. `--json` retorna um objeto estável:

```json
{"ok": false, "files": {"handoff.md": ["missing field: task"]}}
```

Diretórios são percorridos recursivamente por `*.md`, em ordem; todos os arquivos
são validados e diretório vazio falha. Aponte para `.factory/handoffs`, não para
`.factory` inteiro. Erros não reproduzem os valores do documento. O conteúdo
nunca deve conter segredos, mesmo com tag.

## Review e rotina automática do Grok Bot

```bash
spectrum review mcp:4d6636c7-2676-4b4a-a9dc-8f8ddb5a327a --json
```

O review pede somente metadados a `t3 thread show ID --json --messages 0`.
Resolve o repo pelos manifestos de `$SPECTRUM_HOME/projects` (ou FACTORY_ROOT,
padrão ~/.t3/spectrum) e `projects/` deste repo, comparando `t3_project_id`.
Sem manifesto, consulta apenas `workspace_root` de `projection_projects` no SQLite
local em modo read-only (`FACTORY_T3_STATE` ou ~/.t3/userdata/statev2.sqlite).
Não presume cwd nem lê mensagens nesse fallback. Worktree da thread tem prioridade
sobre repo; um arquivo inválido na worktree não é ocultado pelo arquivo do repo.

JSON retorna `ok`, `thread_id`, `project_id`, `thread_link`, `path`, `status`,
`fields`, `claims`, `evidence`, `next_owner`, `errors`. Exit 0 significa handoff
válido, inclusive status partial/blocked, não trabalho aprovado. Ausência retorna
exit 1 e `error: no_handoff`, caminhos buscados e hint para transcrição. Arquivo
inválido retorna `invalid_handoff`; falhas de resolução têm erro próprio.
Chamadas T3 e resolução são injetáveis nos testes; nenhum teste chama T3 vivo.

**Procedimento de wake do Grok Bot:** extrair `thread_id` do evento, executar
`spectrum review ID --json` primeiro e ler status, claims/tags, fontes e next_owner.
Se houver handoff válido, revisar suas evidências sem pedir a transcrição inteira.
Somente se ausente/inválido ou insuficiente, usar `t3 thread show ID --json` com
mensagens e registrar o motivo do fallback. Uma tag VERIFIED não dispensa revisão.
O notify é apenas o emissor de eventos e permanece intacto. Este procedimento é o
contrato para o receptor externo; sua configuração não vive neste repo e não foi
alterada por esta entrega.

## Entrada preferencial do dream

`factory-dream` mantém seleção de threads terminadas, ordem, limite e cursores.
Para cada thread selecionada, procura o handoff na worktree declarada no payload
T3 e no `repo_path` do manifesto. Valida formato e identidade antes de usar.
Handoff válido vira snapshot em `inputs/transcripts/`, com cabeçalho de citação
T3, `Source-kind: handoff`, caminho e SHA-256 registrados em transcript-export.json.
Não carrega os corpos das mensagens nesse caso; consulta só metadados do cursor.
Ausente ou inválido usa o export de transcrição existente; erros de validação
ficam em `handoff_errors` no registro de exportação.

O snapshot resume a thread até o último cursor disponível; só dream-merge
persiste o consumo, como antes. O produtor deve atualizar o handoff antes de
encerrar cada rodada. Mudanças apenas no arquivo, sem mensagens novas, não
reabrem uma thread já consumida. Handoffs partial/blocked são fontes válidas,
mas suas lacunas devem permanecer explícitas. O prompt do dream explica a
preferência e a distinção entre tags; a migração completa do PROMPT.md legado
para os cinco campos continua separada. O log de continuidade não é consumido.
