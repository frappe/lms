# Manual de Frontend — como estilizar e modificar a plataforma

Para: Emanuel e Matheus Garcia (devs frontend). Vale também para quem entrar depois.

**Antes de ler:** rode o projeto seguindo o [README](../README.md). Este manual assume que você já tem
`pilot start` e `yarn dev` funcionando em <http://lms.localhost:8080/lms>.

> Este manual descreve **o que o código do repositório faz hoje**. Os trechos marcados com
> **(convenção do time)** são decisões nossas, ainda não existem no código: são o jeito que combinamos
> de fazer. Se discordar de alguma, abra uma discussão antes de sair fazendo diferente.

---

## Índice

1. [O mapa da arquitetura](#1-o-mapa-da-arquitetura)
2. [Onde fica cada tela do Figma](#2-onde-fica-cada-tela-do-figma)
3. [As regras que o projeto impõe (e os testes que as cobram)](#3-as-regras-que-o-projeto-impõe-e-os-testes-que-as-cobram)
4. [Aplicando a identidade visual {IN}](#4-aplicando-a-identidade-visual-in)
5. [Receita: estilizar uma página ou componente que já existe](#5-receita-estilizar-uma-página-ou-componente-que-já-existe)
6. [Receita: criar uma página nova](#6-receita-criar-uma-página-nova)
7. [Receita: trocar o menu lateral pela barra superior do Figma](#7-receita-trocar-o-menu-lateral-pela-barra-superior-do-figma)
8. [Login e "Esqueci minha senha" (páginas do Frappe)](#8-login-e-esqueci-minha-senha-páginas-do-frappe)
9. [Dados do backend: como pegar e o que fazer quando faltam](#9-dados-do-backend-como-pegar-e-o-que-fazer-quando-faltam)
10. [Textos e tradução](#10-textos-e-tradução)
11. [Responsivo, acessibilidade e modo escuro](#11-responsivo-acessibilidade-e-modo-escuro)
12. [Testes e checklist antes de abrir o Pull Request](#12-testes-e-checklist-antes-de-abrir-o-pull-request)
13. [Erros que você provavelmente vai ver](#13-erros-que-você-provavelmente-vai-ver)

---

## 1. O mapa da arquitetura

```
Navegador
   │
   ├── http://lms.localhost:8080/lms   ← Vite (dev). Atualiza a página quando você salva.
   │         │  (repassa /api, /login, /files, /assets... para o Frappe)
   │         ▼
   └── http://lms.localhost:8000       ← Frappe (Python). Banco de dados, regras, API e login.
```

**Duas "famílias" de tela convivem:**

| Família | Tecnologia | Onde fica | Exemplos |
|---|---|---|---|
| **Aplicativo (SPA)** | Vue 3 + Tailwind + `frappe-ui` | `frontend/src/` | Home, cursos, aulas, área do aluno |
| **Páginas do Frappe** | HTML com Jinja (servido pelo Python) | `lms/www/` e o que o Frappe traz | **Login**, certificado, cadastro |

Quase todo o seu trabalho é na primeira família. **O login é da segunda** (seção 8).

**Peças do frontend que você vai usar:**

| Peça | O que é | Onde ver |
|---|---|---|
| **Vue 3** (`<script setup>`) | Framework dos componentes `.vue` | qualquer arquivo em `src/pages/` |
| **Tailwind CSS** | Estilo por classes (`flex`, `p-4`, `text-ink-gray-9`) | `frontend/tailwind.config.js` |
| **frappe-ui** | Biblioteca de componentes (`Button`, `Badge`, `Dialog`, `Input`...) e dos **tokens de cor** | `node_modules/frappe-ui` |
| **vue-router** | Rotas | `frontend/src/routes.js` |
| **Ícones Lucide** | Ícones por classe, ex.: `<span class="lucide-x size-4" />` | usado em todo o código |

**Anatomia de uma tela:**

```
App.vue
 └─ Layout (escolhido pela rota e pelo tamanho da tela)
     ├─ DesktopLayout   = menu lateral + conteúdo        (components/Layouts/pages/desktop/)
     ├─ MobileLayout    = versão de celular               (components/Layouts/pages/mobile/)
     └─ NoSidebarLayout = sem menu (ex.: modo aula)
         └─ <router-view>  ← aqui entra a página da rota (src/pages/...)
```

A rota `/courses/:courseName` (por exemplo) aponta para `pages/Courses/CourseDetail.vue`, que monta
`CoursePage.vue`, que usa dezenas de componentes de `src/components/`. Para achar "o componente que desenha
tal coisa", procure o **texto visível** na tela (em inglês, pois o código é em inglês) com busca global
no editor.

---

## 2. Onde fica cada tela do Figma

O Figma tem 7 telas. Esta tabela diz por onde começar. Os arquivos são pontos de partida: ao abrir a
página, siga os `import` para os componentes filhos.

| Tela no Figma | Rota | Arquivo principal | Tarefa |
|---|---|---|---|
| Login | `/login` | `lms/www/login.html` (**Frappe**, seção 8) | `STYLE:1002-1` |
| Login — esqueci minha senha | `/login#forgot` | idem | `STYLE:1002-2` |
| Barra superior, rodapé e painéis laterais | todas | `components/Layouts/`, `components/Sidebar/` | `STYLE:1003-*` |
| Homepage | `/lms` | `pages/Home/Home.vue`, `StudentHome.vue` | `STYLE:1004-*` |
| Todos os cursos | `/lms/courses` | `pages/Courses/Courses.vue`, `components/CourseCard.vue` | `STYLE:1005-*` |
| Área do lobinho | `/lms/...` (a definir) | `pages/Home/StudentHome.vue` ou página nova | `STYLE:1006-*` |
| Curso — aula fechada | `/lms/courses/:curso` | `pages/Courses/CoursePage.vue`, `CourseOutline.vue` | `STYLE:1007-*` |
| Curso — aula aberta | `/lms/courses/:curso/learn/:cap-:aula` | `pages/Lesson.vue`, `StudentLessonSidebar.vue` | `STYLE:1008-*` |

### Telas de painel (instrutor e administrador)

Estas **não estão no Figma** ainda (o `EPICO:1500` do Emanuel desenha). O **tema global** (`STYLE:1001-1`) já as
recolore, então a estilização delas é principalmente conferir e ajustar o que o tema não cobre.

| Área | Arquivos de partida | Tarefa |
|---|---|---|
| Entregas dos alunos (corretor) | `pages/Assignments.vue`, `pages/AssignmentSubmissions.vue`, `pages/AssignmentSubmission.vue`, `components/Submissions/SubmissionsPage.vue` | `STYLE:1600-*` |
| Cadastro e usuários | `lms/www/new-sign-up.html` (**página do Frappe**), `components/Settings/Members/`, `pages/Forms/MemberForm.vue` | `STYLE:1610-*` |
| Configurações (modal) | `components/Settings/Settings.vue`, `settings.ts` | `STYLE:1610-3`, `STYLE:1640-*` |
| Perfil | `pages/Profile.vue` e abas | `STYLE:1620-*` |
| Cursos (instrutor) | `pages/Courses/CourseEditor.vue`, `pages/LessonForm.vue`, `pages/Courses/CourseDashboard.vue` | `STYLE:1630-*` |
| Demais | veja `docs/ESCOPO-FIGMA-X-FRAPPE.md`, seção 3.1 | `STYLE:1650` a `1670` |

Dicas para o painel: (1) a lista de entregas (`SubmissionsPage.vue`) é **compartilhada** por tarefas, quizzes
e exercícios, então ao mexer nela confira as três páginas; (2) teste sempre **como administrador e como aluno**;
(3) as Configurações abrem como **modal** a partir do menu do usuário, e a nova barra superior precisa manter
essa porta de entrada para administradores.

> **Cuidado ao comparar com o Figma.** O Figma foi desenhado com dados de exemplo (cursos de SQL, Python
> e UX/UI que não estão no conteúdo real, notas "8/10" etc.). Algumas coisas que aparecem lá **ainda não
> existem no backend** (nota numérica, PDF de requisitos, resumo da Área do lobinho). Elas estão listadas
> em [`ESCOPO-FIGMA-X-FRAPPE.md`](ESCOPO-FIGMA-X-FRAPPE.md). Estilize a estrutura com dados fictícios e
> **não invente campos no backend**: veja a seção 9.

---

## 3. As regras que o projeto impõe (e os testes que as cobram)

Este repositório é rígido com estilo, e **os testes reprovam** quando a regra é violada. Conhecer estas
regras vai poupar horas.

### 3.1 Nada de cor "solta" no código  ← a mais importante

O arquivo `frontend/src/tests/designTokens.test.ts` (roda em `yarn test` e no CI) **reprova**:

| Você escreveu | Por que reprova | Em vez disso |
|---|---|---|
| `bg-[#0A2A8F]`, `color: #0A2A8F`, `rgb(10,42,143)` | Cor literal | Use um **token** (seção 4) |
| `bg-blue-500`, `text-gray-700` | Cor "crua" da paleta: não muda no modo escuro | `bg-surface-...`, `text-ink-...` ou token da marca |
| `var(--blue-500)`, `theme('colors.blue.500')` | Idem | Token |
| `bg-white`, `border-black` | Cego ao tema | `bg-surface-base`, `border-outline-gray-2` |
| `dark:bg-...` sobre um token | O token já alterna sozinho | Remova o `dark:` |
| `<input type="checkbox">` nativo | Use o componente | `Checkbox` / `Radio` do frappe-ui |
| `rounded-md`, `rounded-lg` (apelidos antigos) | Não geram CSS | `rounded-5`, `rounded-6` (o teste diz qual) |

**O vocabulário de cores do projeto** (as três famílias de "tokens semânticos"):

- `surface-*` — fundos: `bg-surface-base` (fundo da página), `bg-surface-gray-1`, `bg-surface-gray-2`...
- `ink-*` — textos e ícones: `text-ink-gray-9` (mais escuro) até `text-ink-gray-4` (mais claro)
- `outline-*` — bordas: `border-outline-gray-1`, `border-outline-gray-2`...

Os números de cada família e o que significa o resto (`ink-blue-*`, `surface-blue-*` etc.) estão no pacote
`frappe-ui`. Rode `yarn test` e leia a mensagem de erro: ela aponta arquivo, linha e a correção.

**Exceção legítima:** um valor que não pode ser token (ex.: uma imagem em `data:` URI). Marque a linha
com um comentário que **explique o motivo**:

```css
/* token-exempt: <motivo em uma frase> */
```

ou, para um bloco inteiro, `/* token-exempt-start: motivo */` ... `/* token-exempt-end */`.
Comentário sem motivo também reprova. A paleta da marca (seção 4) é o uso previsto dessa exceção.

### 3.2 Contraste (acessibilidade)

`text-ink-gray-5` (cinza claro) **não passa** no contraste mínimo (4,5:1) sobre fundo branco. Para texto,
use `text-ink-gray-6` ou mais escuro. `a11y-contrast.test.ts` reprova texto em `ink-gray-5`. O mesmo
vale para o azul da marca: **confira o contraste** do texto sobre o fundo antes de adotar a cor.

### 3.3 Use `frappe-ui` antes de criar HTML próprio

Botões, campos, selos, caixas de diálogo, abas e menus já existem em `frappe-ui`. Crie um componente
próprio só quando o frappe-ui não resolver. É regra do projeto ([`AGENTS.md`](../AGENTS.md)).

```vue
<Button variant="solid" size="md" @click="enviar">{{ __('Enviar tarefa') }}</Button>
<Badge theme="amber" size="sm">{{ __('Pendente') }}</Badge>
```

Para dar a cara da {IN} aos componentes do frappe-ui, **estilize pelos tokens** (seção 4) e, quando for
preciso, por uma classe sua passada ao componente (`<Button class="btn-in" />`). **Não** copie o
componente do `node_modules`.

### 3.4 Sempre pense nos "irmãos"

Ao mexer numa tela, confira os parentes dela: **desktop e celular** (`MobileLayout`), curso e *batch*,
página da aula e editor do curso. Pelo [`AGENTS.md`](../AGENTS.md), um conserto precisa considerar essas variações.

### 3.5 Margens e direção do texto

O projeto suporta idiomas escritos da direita para a esquerda (RTL). Por isso o código usa
**propriedades lógicas**: `ms-2` / `me-2` (em vez de `ml-` / `mr-`), `ps-` / `pe-`, `start-` / `end-`,
`border-s` / `border-e`, `text-start`. **Use essas**, não as `left/right`.

---

## 4. Aplicando a identidade visual {IN}

> **(convenção do time)** Tudo desta seção é o **plano combinado** para aplicar a marca, e é o trabalho da
> tarefa `STYLE:1001`. Nada disso existe ainda. Quem fizer a 1001 cria os arquivos e **atualiza este
> manual** com os valores finais.

### 4.1 A ideia: trocar o tema por baixo, não pintar tela por tela

Todos os componentes usam tokens (`bg-surface-gray-1`, `text-ink-gray-9`...). Cada token é uma **variável CSS**
(`--surface-gray-1`, `--ink-gray-9`...) definida pelo frappe-ui. Se você **redefinir as variáveis**, o app
inteiro muda de cor de uma vez, sem editar centenas de arquivos. É o caminho mais barato e o mais seguro.

Só depois, para o que o tema sozinho não resolve (gradiente azul, botão com a cara da {IN}, fonte dos
títulos), crie classes e utilitários próprios.

### 4.2 Passo a passo

**Passo 1. Levantar os valores no Figma.** No Figma, selecione elementos e leia (aba *Inspect* / *Dev
Mode*): cores (azul principal, azul escuro do rodapé, fundo claro, cinzas), fonte dos títulos e do corpo,
raio das bordas, sombras. Anote numa tabela. **Não estime pelo PDF**: ele é uma imagem.

**Passo 2. Criar o arquivo da marca**: `frontend/src/styles/brand-in.css`.

```css
/* token-exempt-start: paleta oficial da marca {IN} — o único lugar onde cores literais são permitidas */
:root {
	/* Paleta própria (nomes novos, sem conflito com o frappe-ui) */
	--in-blue-700: #0b3fb8;   /* ← valores de exemplo: troque pelos do Figma */
	--in-blue-900: #00164f;
	--in-gradient: linear-gradient(180deg, var(--in-blue-700), var(--in-blue-900));

	/* Redefinição de tokens existentes: o app inteiro passa a usar a marca */
	--surface-base: #f4f8ff;
	--ink-gray-9: #00164f;
}
/* token-exempt-end */
```

> Os valores acima são **exemplos**. Use os do Figma.
>
> **Confirme que funcionou:** no navegador, abra o DevTools, selecione o `<html>` e veja se
> `--surface-base` mostra o novo valor. Se o frappe-ui declarar o token em outro seletor (por exemplo
> `[data-theme='light']`), redefina **no mesmo seletor**, depois do import dele.

**Passo 3. Importar depois do frappe-ui.** Em `frontend/src/index.css`, logo após as duas linhas
`@import` do topo (a ordem importa: o que vem depois vence):

```css
@import 'frappe-ui/style.css';
@import './styles/blockEditor.css';
@import './styles/brand-in.css';
```

**Passo 4. Expor a paleta ao Tailwind** (para usar `bg-in-blue-900` nas classes), em
`frontend/tailwind.config.js`, dentro de `theme.extend`:

```js
colors: {
	in: {
		'blue-700': 'var(--in-blue-700)',
		'blue-900': 'var(--in-blue-900)',
	},
},
```

Daí `class="bg-in-blue-900 text-ink-base"` funciona e **passa** no teste de tokens (não é cor literal
nem cor crua da paleta). Se o teste reclamar, leia a mensagem: ela diz a linha.

**Passo 5. Fonte.** Prefira instalar a fonte por pacote npm (`yarn add @fontsource/<nome-da-fonte>`) e
importá-la em `frontend/src/main.js`; o Vite cuida do caminho do arquivo em desenvolvimento e produção.
Verifique a licença da fonte do Figma. Depois aponte o Tailwind para ela (`theme.extend.fontFamily`) e
use `font-display` nos títulos.

**Passo 6. Logo, favicon e nome.**

| O quê | Onde |
|---|---|
| Favicon | `frontend/public/favicon.png` |
| Logo da barra e do login | arquivos SVG em `frontend/src/assets/` (importe no componente) e `lms/public/images/` (para a página de login) |
| Nome "Academia de Lobinhos" | Configurações do site (Website Settings → nome do app) e o texto da barra superior |

**Passo 7. Botão da marca (gradiente azul do Figma).** Crie uma classe em `brand-in.css`:

```css
.btn-in {
	background: var(--in-gradient);
	border-radius: 0.5rem;
}
```

e use `<Button class="btn-in text-ink-base">` (a cor do texto vem de um token, não do CSS).
Se o botão do frappe-ui continuar pintando por cima do gradiente, confira no DevTools qual regra vence e,
só então, aumente a especificidade (`.btn-in.btn-in`).

### 4.3 Decisão pendente: modo escuro

O app tem modo escuro (`data-theme="dark"`, `src/utils/theme.ts`). **O Figma só mostra o modo claro.**
Redefinir tokens só para o claro deixa o escuro com a paleta do Frappe, "meio certo". Antes de a 1001 ir
longe, o time decide: **(a) travar o app no modo claro** (tirar a opção de tema do usuário) ou
**(b) manter o modo escuro** e redefinir também as variáveis em `[data-theme='dark']`. A recomendação é
(a), por ser o que o Figma entrega e custar bem menos. A decisão é de quem lidera o projeto: pergunte
na issue da 1001 e registre a resposta lá.

---

## 5. Receita: estilizar uma página ou componente que já existe

1. **Abra a tela** no navegador (porta 8080) e o Figma ao lado.
2. **Ache o arquivo.** Use a tabela da seção 2 ou busque no editor um texto visível da tela.
3. **Leia o `<template>` do arquivo de cima para baixo** e identifique quais blocos correspondem aos
   blocos do Figma. Um `.vue` tem 3 partes: `<template>` (HTML), `<script setup>` (lógica) e, às vezes,
   `<style>`. Seu trabalho está quase todo no `<template>`, nas **classes**.
4. **Altere somente classes e marcação.** Não mexa na lógica (`<script>`) nem nas chamadas à API, a
   menos que a tarefa peça.
5. **Use tokens e a paleta da marca** (seções 3 e 4). Espaçamento e tipografia com as classes do
   Tailwind (`p-6`, `gap-4`, `text-xl`, `font-semibold`).
6. **Preserve atributos de teste e acessibilidade.** Não remova `data-testid="..."`, `aria-*`, `role`.
   Os testes dependem deles.
7. **Confira os estados**: carregando, vazio, erro, hover, foco, desabilitado. O Figma costuma mostrar
   só o estado "feliz".
8. **Confira o celular** (DevTools → modo responsivo, 390 px de largura).
9. **Rode `yarn test`** e `pre-commit run --all-files`.
10. **Tire os prints** (antes e depois, desktop e celular) e abra o PR.

**Exemplo.** Trocar o card de curso para o visual do Figma: abra `components/CourseCard.vue` e ajuste só as
classes do container e dos textos, mantendo as chamadas existentes.

```vue
<!-- Antes -->
<div class="rounded-lg border p-4">…</div>

<!-- Depois (ilustrativo) -->
<div class="rounded-6 border border-outline-gray-2 bg-surface-base p-5 shadow-sm hover:shadow-md">…</div>
```

---

## 6. Receita: criar uma página nova

Precisa disso, por exemplo, para a **Área do lobinho**, se ela não couber em `StudentHome.vue`.

1. **Crie o componente** em `frontend/src/pages/AreaDoLobinho.vue`:

```vue
<template>
	<div class="w-full p-5 sm:px-12 sm:py-10">
		<h1 class="text-2xl font-semibold text-ink-gray-9">{{ __('Área do lobinho') }}</h1>
	</div>
</template>

<script setup lang="ts">
import { usePageMeta } from 'frappe-ui'
usePageMeta(() => ({ title: __('Área do lobinho') }))
</script>
```

2. **Registre a rota** em `frontend/src/routes.js`, dentro do array `routes`:

```js
{
	path: '/area-do-lobinho',
	name: 'AreaDoLobinho',
	component: () => import('@/pages/AreaDoLobinho.vue'),
	meta: { requiresLogin: true },   // só para quem está logado
},
```

3. **Abra** <http://lms.localhost:8080/lms/area-do-lobinho>.
4. **Ligue um link** para ela (menu/barra superior).
5. **Escreva um teste** em `frontend/src/tests/` que monte a página (use um teste existente parecido,
   como `assignmentCard.test.ts`, de modelo) quando houver comportamento. Só estilo não precisa.

> A rota precisa de uma entrada **estática antes** de rotas com parâmetro (`/courses/:courseName` vence
> `/courses/qualquercoisa`). Veja o comentário no próprio `routes.js`.

---

## 7. Receita: trocar o menu lateral pela barra superior do Figma

**Contexto.** Hoje o app tem um menu lateral fixo (`components/Sidebar/AppSidebar.vue`, dentro de
`DesktopLayout.vue`). O Figma tem uma **barra superior** ("Academia de Lobinhos", links *Início* e *Cursos*,
botão *Login* ou *Área do lobinho*) e um **painel lateral** que abre por cima, com: Início, Cursos, Quem
somos, Área do aluno, Youtube, Discord, Fale conosco e, quando logado, Mudar nome, Mudar e-mail ou senha
e Sair. É a tarefa `STYLE:1003`, a base de todas as outras telas.

**Plano sugerido (convenção do time):**

1. Crie `components/Layouts/pages/desktop/TopbarLayout.vue` com: barra superior + `<main>` + rodapé.
   Copie a estrutura de `DesktopLayout.vue` (inclusive o link "pular para o conteúdo" e o
   `id="main-content"`, que são de acessibilidade).
2. Crie `components/Layouts/PainelLateral.vue` (o painel que abre). Reaproveite o
   estado de "logado ou não" que `AppSidebar.vue` já usa (`isLoggedIn`, `redirectToLogin`).
3. Em `App.vue`, no `computed` chamado `Layout`, troque `DesktopLayout` por `TopbarLayout`.
4. Faça o mesmo para o celular em `MobileLayout.vue` (ou mantenha o menu de baixo existente se o Figma
   não definir o celular: **pergunte** antes de decidir).
5. Rodapé azul-escuro ("Academia de Lobinhos — Conhecimento que transforma. Impacto que constrói.")
   como componente reutilizável `components/Layouts/RodapeIN.vue`.
6. **Não apague** `AppSidebar.vue` ainda: instrutores e administradores usam o menu lateral para
   gerenciar cursos. Decida com o time se eles continuam com a interface atual, e use isso para escolher
   o layout por papel do usuário.

> Esta é a mudança de maior impacto do projeto. Faça em um PR próprio, pequeno, e peça revisão antes de
> começar as páginas que dependem dela.

---

## 8. Login e "Esqueci minha senha" (páginas do Frappe)

A tela de login **não é Vue**. É a página `login` do Frappe (um HTML com Jinja), por isso mudar classes em
`frontend/src/` **não afeta o login**. O app só redireciona para ela (`frontend/src/utils/login.ts`).

### Como o Frappe escolhe a página

O Frappe procura `www/login.html` em cada app instalado, **do último instalado para o primeiro**. Como o
`lms` é instalado depois do `frappe`, um `lms/www/login.html` **tem prioridade** sobre o original.

### Passo a passo

1. **Copie os dois arquivos originais** para o nosso app (o `.html` e o `.py`), a partir do bench:

```bash
cd ~/pilot/benches/rocketin/apps
cp frappe/frappe/www/login.html lms/lms/www/login.html
cp frappe/frappe/www/login.py   lms/lms/www/login.py
```

   (O `.py` é necessário: ele fornece ao HTML variáveis como `logo`, `app_name` e `disable_signup`. Se
   você copiar só o HTML, a página perde esse contexto.)

2. **Reinicie** o `pilot start` e abra <http://lms.localhost:8000/login> (saia da conta antes).
3. **Edite `lms/www/login.html`** para chegar ao layout do Figma: coluna esquerda com logo e formulário,
   coluna direita com o fundo em gradiente azul e a frase.
4. **Coloque o CSS em um arquivo próprio**, `lms/public/css/login-in.css`, e carregue-o no bloco `head_include`
   do HTML:

```html
{% block head_include %}
<link rel="stylesheet" href="/assets/lms/css/login-in.css">
{% endblock %}
```

   (Se o `head_include` do original já tiver conteúdo, **mantenha-o** e acrescente o `<link>`.)

5. **Declare a paleta também nesse arquivo.** A página de login **não carrega** o CSS do app Vue, então as
   variáveis `--in-*` de `brand-in.css` não chegam lá. No topo do `login-in.css`, repita só as variáveis
   `--in-*` (a fonte oficial dos valores continua sendo `brand-in.css`; ao mudar uma, mude a outra) e
   use `var(--in-blue-900)` no resto do arquivo. Esse arquivo fica fora de `frontend/src/`, então o teste
   de tokens não o vê, mas a regra vale igual: cor só aparece nas declarações da paleta.
6. **Edite os textos.** O botão ("Continue" no original, "Acessar" no Figma) é um texto no HTML. O rótulo
   do primeiro campo vem da variável `login_label`, montada no `login.py` a partir de "Email" e de
   "Username" (este só entra se o login por nome de usuário estiver ligado nas configurações do sistema,
   o que é a tarefa `FEAT:3000-4`). Para o Figma ("Identificação de usuário"), escreva o texto direto no
   HTML, no lugar de `{{ login_label }}`.

### O que **não** pode ser quebrado

O JavaScript do login (incluído no fim do HTML, vindo de
`apps/frappe/frappe/templates/includes/login/login.js`) encontra os elementos **pelos nomes**. Os
principais, que você **não pode renomear nem remover**:

- `id`: `login_email`, `login_password`, `forgot_email`, `login_token`, `otp_div`, `twofactor_div`
- seções: `for-login`, `for-forgot`, `for-signup`, `for-email-login`, `for-login-with-email-link`
- classes: `form-login`, `form-forgot`, `btn-forgot`, `page-card-body`, `login-content`, `page-card`,
  `toggle-password` e `app-logo`
- os links de navegação `#login`, `#forgot` e `#signup` (a troca de tela é feita pelo `#` da URL)
- o botão de entrar é um `<button type="submit">` dentro de `form-login`

Pode **mudar a aparência** (classes de estilo, cores, posição, textos) e **reorganizar** o HTML em volta.
Antes de mexer, **leia o `login.js`** e procure o nome que você pretende alterar: se aparece lá, ele é intocável.

### "Esqueci minha senha"

O Figma mostra uma tela **sem formulário**: um ícone de e-mail, o texto "Se você quer mudar seu e-mail ou sua
senha, fale com alguém da diretoria de operações" e dois botões (**Perfil do lobinho**, só para quem está
logado, e **Página inicial**). Isso é a seção `for-forgot` do HTML. Substitua o conteúdo dela. Se o login
parar de funcionar ao remover o formulário, **mantenha-o no HTML escondido** (`class="hide"`) em vez
de apagá-lo. A parte de "desligar o e-mail de redefinição" é do backend (`FEAT:3000-4`).

> **Teste o que você mexer:** saia da conta, entre com credenciais certas, com credenciais erradas, e
> clique em "Esqueci minha senha" e em "Voltar". Capture tudo no PR.

---

## 9. Dados do backend: como pegar e o que fazer quando faltam

Nesta fase **o frontend não altera Python**. Se a tela precisa de um dado que a API não entrega, **não
invente**: use dados fictícios na tela e abra (ou comente em) uma issue de backend.

**Como o frontend busca dados** (padrão do projeto, via `frappe-ui`):

```ts
import { createResource } from 'frappe-ui'

const cursos = createResource({
	url: 'lms.lms.utils.get_courses',   // caminho Python da função liberada para a web
	params: { filters: {} },
	auto: true,                          // busca ao abrir
})
// no template: cursos.data, cursos.loading, cursos.error
```

Para ver **de onde uma tela tira os dados**, abra a página `.vue` e procure `createResource` ou `call(`:
o `url` é o caminho da função Python (em `lms/lms/api.py`, `lms/lms/utils.py`).

**Dados fictícios** enquanto o backend não tem o campo:

- Deixe numa constante no topo do componente, com o comentário `// TODO(FEAT:3000-2): trocar pelo dado real`.
- Para um teste, não dependa deles.

**O que já existe e serve ao Figma:** lista de cursos e categorias, progresso do aluno por curso, entrega de
tarefa por link (tipo URL), status e comentário do corretor. **O que falta:** veja
[`ESCOPO-FIGMA-X-FRAPPE.md`](ESCOPO-FIGMA-X-FRAPPE.md).

---

## 10. Textos e tradução

- Todo texto que o usuário lê vai dentro de `__('...')` nos arquivos Vue.
- O texto dentro de `__()` é a **chave em inglês**; a tradução para português vem de arquivos que o time
  traduz (Crowdin). **Não edite `lms/locale/` à mão.**
- Para o nosso caso, escrever `__('Área do lobinho')` em português já aparece certo; o ideal é decidir
  com o time se a **fonte** do texto será inglês (padrão do projeto) ou português. Pergunte antes de
  traduzir tudo, para não misturar.
- No Python (login), os textos usam `_("...")`.

---

## 11. Responsivo, acessibilidade e modo escuro

**Responsivo.** Mobile primeiro com breakpoints do Tailwind (`sm:`, `md:`, `lg:`). A tela tem versão de
celular própria (`MobileLayout`), escolhida por `useScreenSize()` (`isMobile`). Teste em 390 px e 1280 px.

**Acessibilidade.** Mantenha: foco visível, contraste mínimo, `alt` nas imagens, `aria-label` em botões
só com ícone, navegação por teclado. Há testes (`a11y-*.test.ts`) que cobrem formulário, teclado, mídia e
contraste.

**Modo escuro.** Veja a decisão pendente na seção 4.3.

---

## 12. Testes e checklist antes de abrir o Pull Request

```bash
cd ~/pilot/benches/rocketin/apps/lms/frontend
yarn test                       # todos os testes do frontend
yarn test src/tests/designTokens.test.ts   # só o teste de cores
cd .. && pre-commit run --all-files        # formatação
```

**Checklist do PR** (cole na descrição):

- [ ] Rodei `yarn test` e passou (principalmente `designTokens` e `a11y-contrast`)
- [ ] Rodei `pre-commit run --all-files`
- [ ] Sem cor em hex, `bg-blue-500`, `bg-white`; usei tokens e a paleta da marca
- [ ] Textos novos dentro de `__()`
- [ ] Conferi o celular (390 px) e o desktop
- [ ] Conferi os estados: carregando, vazio, erro, hover, foco
- [ ] Não removi `data-testid`, `aria-*` nem `id` usados pelo JS
- [ ] Anexei **prints de antes e depois** (desktop e celular)
- [ ] Comparei lado a lado com o Figma
- [ ] Escrevi `Closes #<issue>`

---

## 13. Erros que você provavelmente vai ver

| Mensagem / sintoma | Causa | Solução |
|---|---|---|
| `designTokens.test.ts ... — literal colour` | Cor em hex ou `rgb()` | Token ou a paleta da marca (seção 4) |
| `... — never flips` | Classe como `bg-blue-500` | Token (`bg-surface-...`) |
| `... — no such token` | Nome de token que não existe | Veja o vocabulário na seção 3.1 |
| `... — use rounded-5` | Apelido de raio antigo (`rounded-md`) | Troque pelo que o teste indica |
| `frappe-ui@x ... toBe frappe-ui@y` | `node_modules` desatualizado | `yarn install` |
| Classe do Tailwind "não faz nada" | O Tailwind só gera o que acha no código; classe montada por texto (`'bg-' + cor`) não é detectada | Escreva a classe inteira |
| Mudança no Vue não aparece | Está na porta 8000 | Use a 8080 (`yarn dev`) |
| Mudança no login não aparece | O login é do Frappe | Seção 8; recarregue a página |
| `Failed to resolve import @framework/ui` | O app não está em `apps/lms` dentro do bench | README, seção 9 |
