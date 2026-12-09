<div align="center">

# Rocket{IN} — Academia de Lobinhos

**Plataforma de cursos da {IN} Junior, construída sobre o [Frappe Learning](https://github.com/frappe/lms).**

</div>

---

## Sumário

1. [O que é este projeto](#1-o-que-é-este-projeto)
2. [Estado atual e quem faz o quê](#2-estado-atual-e-quem-faz-o-quê)
3. [Como o projeto é organizado](#3-como-o-projeto-é-organizado)
4. [Passo a passo: rodando o projeto na sua máquina](#4-passo-a-passo-rodando-o-projeto-na-sua-máquina)
5. [Rotina de desenvolvimento do dia a dia](#5-rotina-de-desenvolvimento-do-dia-a-dia)
6. [Testes e qualidade de código](#6-testes-e-qualidade-de-código)
7. [Fluxo de trabalho no Git](#7-fluxo-de-trabalho-no-git)
8. [Issues e convenção de nomes](#8-issues-e-convenção-de-nomes)
9. [Problemas comuns](#9-problemas-comuns)
10. [Documentação do projeto](#10-documentação-do-projeto)
11. [Créditos e licença](#11-créditos-e-licença)

---

## 1. O que é este projeto

A {IN} Junior está criando a sua própria plataforma de cursos para o treinamento do processo seletivo
(JavaScript, GitHub, HTML, CSS, APIs e Promises, TypeScript, React, Node e os projetos em equipe).
Em vez de começar do zero, usamos o **Frappe Learning** (LMS de código aberto) como base e
**personalizamos a interface** com a identidade visual da {IN}, seguindo o Figma do projeto.

O que a plataforma precisa ter:

- Visualização dos cursos, com aulas em vídeo (playlists do YouTube).
- **Entrega de tarefas**: o aluno envia o link do repositório no GitHub e acompanha a nota e o feedback.
- Área do aluno ("Área do lobinho") com progresso por curso.

O Frappe Learning já traz cursos, aulas, progresso e tarefas com entrega. Algumas coisas do Figma **não existem
na base** (nota de 0 a 10, PDF de requisitos da tarefa, painel de feedbacks etc.). Essas lacunas estão
mapeadas em [`docs/ESCOPO-FIGMA-X-FRAPPE.md`](docs/ESCOPO-FIGMA-X-FRAPPE.md) e viraram issues.

## 2. Estado atual e quem faz o quê

**Fase atual: somente interface.** Por enquanto, só o time de frontend mexe no código, e o trabalho é
estilizar as páginas do Figma. O backend entra depois, para as lacunas e para o deploy.

| Pessoa | Papel | Foco |
|---|---|---|
| Emanuel | Dev frontend | Estilização das páginas (ver issues) |
| Matheus Garcia | Dev frontend | Estilização das páginas (ver issues) |
| Lucas Nogueira | Dev backend | Alimentação de conteúdo e lacunas do backend (fase seguinte) |
| Henrique | Dev backend | Alimentação de conteúdo e lacunas do backend (fase seguinte) |
| Davi Mello / Douglas Cristiano | Projetos | Deploy e CI/CD |

A lista completa de tarefas, em ordem de prioridade, está nas **Issues** do repositório. A primeira
página a ser estilizada é o **login**.

## 3. Como o projeto é organizado

```
rocket-in/
├── frontend/           # Aplicativo Vue 3 (a interface que o aluno vê, servida em /lms)
│   └── src/
│       ├── pages/        # Uma página por rota
│       ├── components/   # Componentes reutilizáveis
│       ├── routes.js     # Todas as rotas
│       └── index.css     # Estilos globais
├── lms/                # Backend (app Frappe, em Python)
│   ├── www/              # Páginas servidas pelo Frappe (ex.: o login)
│   └── lms/doctype/      # Modelos de dados (curso, aula, tarefa, entrega...)
├── docs/               # Documentação da equipe (manual, escopo)
├── docker/             # Setup Docker herdado do Frappe (NÃO use, veja a seção 9)
└── .github/workflows/  # CI/CD
```

Ideia central: **o backend é o Frappe (Python); a interface é um app Vue separado em `frontend/`**,
feito com Tailwind e com a biblioteca de componentes `frappe-ui`. Quem estiliza mexe quase só em
`frontend/`. A tela de login é uma exceção: ela é do Frappe, e não do app Vue.
O [manual de frontend](docs/MANUAL-FRONTEND.md) explica isso em detalhe.

## 4. Passo a passo: rodando o projeto na sua máquina

> **Importante.** Este projeto está na linha de desenvolvimento do Frappe (versão 17). Ela exige
> **Python 3.14** e **Node 24**, e usa a ferramenta **`pilot`** (e não o antigo `bench`) para criar o ambiente.
> A interface (`frontend/`) **só funciona dentro de uma instalação Frappe**, porque depende do pacote
> `frappe/ui`, que vem junto com o Frappe. Não dá para rodar `yarn install` num clone isolado.
>
> Os passos abaixo seguem o que o nosso CI faz para montar o ambiente (`.github/helper/install-e2e.sh`).
> Se algum passo falhar na sua máquina, fale no canal do time antes de improvisar, e depois corrija este README.

### Passo 0 — Sistema operacional

- **macOS** (com [Homebrew](https://brew.sh)), **Ubuntu 24.04+**, Debian 12+, Fedora 43+ ou Arch: funcionam direto.
- **Windows**: use o **WSL2 com Ubuntu 24.04** e faça tudo dentro do terminal do Ubuntu. Não há suporte nativo.

### Passo 1 — Instalar os pré-requisitos

| Ferramenta | Versão | Para quê |
|---|---|---|
| Git | qualquer recente | Versionamento |
| Node.js | **24** | Frontend e build |
| Yarn | 1.x (`npm install --global yarn`) | Gerenciador de pacotes do frontend |
| MariaDB | 10.6 ou superior | Banco de dados |
| Redis | qualquer recente | Cache e filas |
| Python | 3.11+ no sistema | Só para rodar o `pilot`. O ambiente do projeto usa o 3.14, que o `pilot` baixa sozinho |

**macOS:**

```bash
brew install git node@24 mariadb redis
npm install --global yarn
brew services start mariadb
brew services start redis
```

**Ubuntu / WSL2:**

```bash
sudo apt update
sudo apt install -y git curl mariadb-server redis-server
# Node 24: instale pelo nvm (https://github.com/nvm-sh/nvm) ou pelo NodeSource
nvm install 24 && nvm use 24
npm install --global yarn
sudo service mariadb start
sudo service redis-server start
```

Confira as versões:

```bash
node -v      # precisa começar com v24
git --version
mariadb --version
redis-server --version
```

### Passo 2 — Preparar o MariaDB

O Frappe precisa de **utf8mb4** e de uma senha para o usuário `root` do banco.

```bash
# macOS: normalmente o root não tem senha. Defina uma (troque SUA_SENHA):
sudo mariadb -u root -e "ALTER USER 'root'@'localhost' IDENTIFIED BY 'SUA_SENHA'; FLUSH PRIVILEGES;"

# Usar utf8mb4 como padrão:
sudo mariadb -u root -p -e "SET GLOBAL character_set_server='utf8mb4'; SET GLOBAL collation_server='utf8mb4_unicode_ci';"
```

Anote a senha. Você vai usá-la no passo 4. (O `SET GLOBAL` vale até reiniciar o banco. Para tornar
permanente, adicione `character-set-server = utf8mb4` e `collation-server = utf8mb4_unicode_ci` na seção
`[mysqld]` do arquivo de configuração do MariaDB.)

### Passo 3 — Instalar o `pilot`

```bash
curl -fsSL https://raw.githubusercontent.com/frappe/pilot/develop/install.sh | bash
```

Abra um terminal novo (para o `pilot` entrar no `PATH`) e confira:

```bash
pilot --help
```

### Passo 4 — Criar o ambiente (bench) com o Frappe

```bash
pilot new rocketin --frappe-branch develop

pilot -b rocketin set-bench-config mariadb_existing true
pilot -b rocketin set-bench-config mariadb_host 127.0.0.1
pilot -b rocketin set-bench-config mariadb_port 3306
pilot -b rocketin set-bench-config mariadb_admin_user root
pilot -b rocketin set-bench-config mariadb_password "SUA_SENHA"

pilot -b rocketin init
```

Isso baixa o Frappe e monta o ambiente em `~/pilot/benches/rocketin`. **Demora alguns minutos.**

### Passo 5 — Ligar os servidores do ambiente

Num terminal **dedicado** (ele fica ocupado enquanto o ambiente estiver ligado):

```bash
pilot -b rocketin start
```

Deixe esse terminal aberto. Para desligar, use `Ctrl+C`.

### Passo 6 — Instalar o nosso app dentro do ambiente

Em **outro terminal**:

```bash
# Dependência do Learning
pilot -b rocketin get-app https://github.com/frappe/payments

# O nosso projeto (este repositório)
pilot -b rocketin get-app https://github.com/IN-Junior-UFF/rocket-in --branch main

# Confira onde o app foi parar (esperado: apps/lms)
ls ~/pilot/benches/rocketin/apps
```

### Passo 7 — Criar o site e instalar o app

```bash
pilot -b rocketin new-site lms.localhost --admin-password admin --apps frappe payments
pilot -b rocketin install-app lms.localhost lms
```

O usuário administrador é **`Administrator`** e a senha é **`admin`**. É só para desenvolvimento local.
Nunca use essa senha num servidor.

### Passo 8 — Configurar o site para desenvolvimento

Edite `~/pilot/benches/rocketin/sites/lms.localhost/site_config.json` e adicione estas duas linhas
(sem remover o que já existe, e cuidando das vírgulas):

```json
"developer_mode": 1,
"ignore_csrf": 1
```

- `developer_mode`: recarrega mudanças de configuração sem precisar reconstruir tudo.
- `ignore_csrf`: **obrigatório** para o servidor de desenvolvimento do frontend (Vite) conseguir
  chamar a API do Frappe. Sem isso, você verá erros de *CSRFToken*. **Nunca use em produção.**

Reinicie o ambiente (`Ctrl+C` no terminal do passo 5 e `pilot -b rocketin start` de novo).

### Passo 9 — Conferir que funcionou

Abra no navegador: **<http://lms.localhost:8000/lms>**

Você deve ver o Frappe Learning. Faça login com `Administrator` / `admin`. Na primeira vez, o Frappe
abre um assistente de configuração: preencha com dados de teste e conclua.

> Se `lms.localhost` não abrir, adicione `127.0.0.1 lms.localhost` ao arquivo `/etc/hosts`
> (no Windows com WSL2, edite o `hosts` do Windows).

### Passo 10 — Rodar o frontend com atualização instantânea

Em um terceiro terminal:

```bash
cd ~/pilot/benches/rocketin/apps/lms/frontend
yarn install
yarn dev
```

Abra **<http://lms.localhost:8080/lms>**. A porta **8080** é o servidor de desenvolvimento: cada arquivo
`.vue` que você salvar atualiza a página na hora. A porta 8000 mostra a versão "compilada" e só muda
depois de um build.

Pronto: três terminais abertos (`pilot start`, `yarn dev` e um livre para `git`), e você está dentro do projeto.

## 5. Rotina de desenvolvimento do dia a dia

```bash
# 1. Ligar o ambiente (terminal 1)
pilot -b rocketin start

# 2. Ligar o frontend (terminal 2)
cd ~/pilot/benches/rocketin/apps/lms/frontend && yarn dev

# 3. Abrir http://lms.localhost:8080/lms e trabalhar
```

| Quero... | Comando |
|---|---|
| Ver a versão compilada (como em produção) | `yarn build` em `frontend/`, depois `pilot -b rocketin build --apps lms` e abrir a porta 8000 |
| Reinstalar dependências do frontend | `cd frontend && yarn install` |
| Atualizar o código | `cd ~/pilot/benches/rocketin/apps/lms && git pull` |

**Onde editar o código:** sempre dentro de `~/pilot/benches/rocketin/apps/lms`. Essa pasta **é** o
clone do repositório, então `git` funciona normalmente ali. Não edite uma segunda cópia em outra pasta.

## 6. Testes e qualidade de código

```bash
# Frontend (dentro de frontend/)
yarn test            # roda uma vez
yarn test:watch      # roda ao salvar

# Lint e formatação (dentro do repositório)
pip install pre-commit
pre-commit install   # uma vez. Depois roda sozinho a cada commit
pre-commit run --all-files
```

O `pre-commit` roda ruff (Python), prettier e eslint. Se ele alterar algum arquivo, faça `git add` de
novo e repita o commit.

Mudança de interface precisa ter teste quando mexe em comportamento. Mudança só de estilo (cor,
espaçamento) não precisa, mas exige **print antes e depois** no Pull Request.

## 7. Fluxo de trabalho no Git

O Pull Request vai para a branch **`main`**. Uma issue = uma branch = um Pull Request.

**A branch de cada issue já está criada e vinculada a ela** (aparece em *Development*, na lateral da issue, e o
nome também está no corpo). Você não cria a branch: você a puxa e traz a `main` para dentro dela.

```bash
git fetch origin
git checkout style/1002-1-login-tela-de-login-com-a-identidade-in   # o nome está na issue
git merge origin/main                                               # traz o que já entrou na main

# ...trabalhe...

git add <arquivos>
git commit -m "style(login): aplica a identidade visual na tela de login"
git push
```

Depois abra o Pull Request no GitHub, escreva `Closes #<número da issue>` na descrição e anexe
os prints de antes e depois.

**Mensagens de commit** seguem o padrão Conventional Commits: `feat:`, `fix:`, `style:`, `refactor:`,
`test:`, `docs:`, `ci:`, com escopo opcional, como `style(login):`. Um commit por mudança coerente.

**Textos visíveis ao usuário** ficam dentro de `__('...')` nos arquivos Vue, para continuarem traduzíveis.
**Não edite** a pasta `lms/locale/`: ela é gerenciada por outra ferramenta.

## 8. Issues e convenção de nomes

Título: `TIPO:NÚMERO/Descrição`.

| Tipo | Uso |
|---|---|
| `FEAT` | Funcionalidade nova ou tarefa de conteúdo/infraestrutura |
| `STYLE` | Mudança visual (a maior parte do trabalho do frontend agora) e desenho no Figma |
| `EPICO` | Agrupador de várias tarefas |

O **número** indica a ordem de prioridade (menor = primeiro). O sufixo **`-N`** indica a parte de uma
tarefa maior. Exemplos: `STYLE:1002-1/Tela de login`, `STYLE:1002-2/Esqueci minha senha`.
Cada grupo de issues pertence a um *Milestone* com o mesmo número.

**Dificuldade.** Toda issue tem uma tag de dificuldade:

| Tag | Quando |
|---|---|
| `dificuldade: fácil` | Poucos arquivos, sem lógica nova (um componente, uma tela simples) |
| `dificuldade: média` | Uma tela completa ou vários componentes; alguma decisão de layout |
| `dificuldade: difícil` | Mexe em estrutura, em página do Frappe (Jinja) ou em componente compartilhado |

**Kanban.** O quadro do projeto fica na aba *Projects* da organização no GitHub e tem todas as issues, nas
colunas *Backlog → Em andamento → Em revisão → Concluído*. Ao começar uma issue, mova o cartão para *Em
andamento*; ao abrir o Pull Request, para *Em revisão*. Quando o PR com `Closes #N` entra na `main`, a issue
fecha e o cartão vai para *Concluído*.

## 9. Problemas comuns

| Sintoma | Causa e solução |
|---|---|
| Erros de `CSRFToken` ao usar a porta 8080 | Falta `"ignore_csrf": 1` no `site_config.json` (passo 8). Reinicie o ambiente. |
| `Failed to resolve import @framework/ui/...` | O link `node_modules/@framework/ui` não leva a lugar nenhum. O app precisa estar em `apps/lms` dentro do bench. Veja a mensagem do Vite: ela traz o comando `ln -sfn` para consertar. |
| `yarn install` reclama da versão do Node | Use Node 24 (`node -v`). |
| A página carrega, mas sem estilo ou desatualizada | Você está na porta 8000 sem ter feito build. Use a 8080 durante o desenvolvimento. |
| `lms.localhost` não abre | Adicione `127.0.0.1 lms.localhost` ao `/etc/hosts`. |
| Erro de banco ao criar o site | Confira a senha do `root` e o utf8mb4 (passo 2). |
| Minha mudança no login não aparece na 8080 | O login é uma página do Frappe (`lms/www/login.html`), não do Vue. Veja o manual, seção "Login". Recarregue a página. |

**Não use** `docker/docker-compose.yml` nem `docker-installation.md` para desenvolver: eles baixam o código
**original do Frappe**, e não o nosso, então nenhuma alteração sua apareceria.

## 10. Documentação do projeto

| Documento | Para quê |
|---|---|
| [`docs/MANUAL-FRONTEND.md`](docs/MANUAL-FRONTEND.md) | **Leia antes de estilizar.** Como mexer na interface dentro desta arquitetura |
| [`docs/ESCOPO-FIGMA-X-FRAPPE.md`](docs/ESCOPO-FIGMA-X-FRAPPE.md) | O que o Frappe já tem, o que falta e quem resolve |
| [`AGENTS.md`](AGENTS.md) | Convenções técnicas do repositório |
| [Documentação do Frappe Learning](https://docs.frappe.io/learning) | Referência oficial da base |

## 11. Créditos e licença

Este projeto é um *fork* do [Frappe Learning](https://github.com/frappe/lms), da Frappe Technologies,
distribuído sob a licença **AGPL-3.0** (veja [`license.txt`](license.txt)). Mantemos os créditos originais
e, como a licença exige, o código-fonte das nossas modificações permanece aberto para quem usar a plataforma.

Construído com [Frappe Framework](https://github.com/frappe/frappe) e [Frappe UI](https://github.com/frappe/frappe-ui).
