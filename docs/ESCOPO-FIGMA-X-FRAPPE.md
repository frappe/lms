# Escopo: o que o Figma pede × o que o Frappe já entrega

Este documento responde a duas perguntas:

1. A base do Frappe Learning já tem **visualização de cursos e entrega de tarefas**?
2. O que do Figma **não existe** na base e, portanto, virou tarefa?

> Origem: PDF "Figma Rocketin" (7 telas) e PDF "Todo conteúdo do Treinamento 27.1".
> Conferido no código do repositório (`lms/lms/doctype/`, `frontend/src/`). Onde não deu para
> confirmar só lendo o código, está marcado como **verificar**.

---

## 1. Resposta curta

**Sim: a base já tem visualização de cursos e entrega de tarefas.** Não é preciso construir isso do zero.

- **Tarefa (`LMS Assignment`)** com enunciado em texto rico e tipo de entrega: PDF, **URL**, imagem,
  documento, texto, áudio ou vídeo. Para o nosso caso (aluno envia o link do repositório no GitHub),
  usa-se o tipo **URL**.
- **Entrega (`LMS Assignment Submission`)** com aluno, tarefa, curso, aula, resposta, **status**
  (Aprovado / Reprovado / Não corrigido), **comentários** e **avaliador**.
- Tela de entrega e de correção: `frontend/src/components/Assignment.vue`,
  `frontend/src/pages/AssignmentSubmission.vue`, `frontend/src/pages/AssignmentSubmissions.vue`.
- Cursos com capítulos e aulas, progresso do aluno e catálogo com filtro por categoria e busca.

O que falta são **detalhes do Figma** que a base não cobre. Eles estão abaixo.

---

## 2. Lacunas (viram tarefas de backend)

| # | Figma pede | O que a base tem | Lacuna | Tarefa |
|---|---|---|---|---|
| L1 | Botão **"Baixar PDF de requisitos"** e o PDF exibido na própria página, dentro de um quadro | Enunciado só em texto rico (`question`). Não há campo de arquivo no doctype `LMS Assignment` | Falta um campo **anexo (PDF)** na tarefa e a API devolvê-lo | `FEAT:3000-1` |
| L2 | **Nota "8/10"** em "Projetos e feedbacks" | Só `status` (Aprovado/Reprovado/Não corrigido). Sem nota numérica | Falta campo **nota (0 a 10)** na entrega, preenchido pelo corretor | `FEAT:3000-2` |
| L3 | **Área do lobinho**: contadores (tarefas pendentes, entregues, cursos em andamento, finalizados) e lista "Projetos e feedbacks" (nota, curso, nome da tarefa, corretor, comentário) | Dados existem separados (matrículas, progresso, entregas), mas não há uma consulta única que os junte | Falta um **endpoint de resumo** do aluno | `FEAT:3000-3` |
| L4 | Login por **"Identificação de usuário"** e checkbox "Lembrar minha identificação" | O Frappe permite login por nome de usuário por configuração (`System Settings`). O formulário padrão fala em e-mail | Configurar e validar; ajustar textos | `FEAT:3000-4` |
| L5 | **"Esqueci minha senha"** mostra orientação para falar com a diretoria de operações, sem enviar e-mail | O Frappe envia e-mail de redefinição de senha | Decidir se desativa a redefinição por e-mail; a tela em si é visual (`STYLE:1002-2`) | `FEAT:3000-4` |
| L6 | **Aula concluída** quando o aluno assiste ao vídeo todo **ou adianta até o final**; **desafio concluído** ao enviar o link | **Já existe em parte.** Em Configurações → Curso → Progresso há `enforce_video_completion` (vídeo, inclusive YouTube), `enforce_assignment_completion` (tarefa) e `prevent_skipping_videos`. Lógica em `lms/lms/doctype/course_lesson/course_lesson.py` | **Configurar e testar** (vídeo e tarefa obrigatórios, impedir adiantar **desligado**). Corrigir só o que falhar | `FEAT:3000-5` |
| L7 | Lista do curso com **aulas e desafios intercalados** ("Aula 03", "Desafio prático 1", "Aula 04"...), sem "capítulos" | O Frappe organiza curso → capítulo → aula. A tarefa é um bloco dentro de uma aula | Definir o modelo: um capítulo único oculto + desafio como item próprio da lista. Precisa de decisão técnica antes | `FEAT:3000-6` |
| L8 | **Indicador de conclusão do curso**: (aulas + desafios concluídos) / (aulas + desafios) | O progresso existe por matrícula, calculado sobre aulas | Conferir se os desafios entram na conta; ajustar se não entrarem | `FEAT:3000-5` |
| L9 | **"Concluir curso"** preenche 100% e marca tudo como feito (sem requisitos para clicar) | Não identificado | Método novo | `FEAT:3000-5` |

## 3. O que é só interface (não precisa de backend)

| Figma | Onde mexer | Tarefa |
|---|---|---|
| Login | `lms/www/login.html` (página do Frappe, não do Vue) | `STYLE:1002-1` |
| Esqueci minha senha | idem | `STYLE:1002-2` |
| Barra superior + rodapé + painéis laterais (deslogado e logado) | `frontend/src/components/Layouts/` e `components/Sidebar/` | `STYLE:1003-*` |
| Homepage | `frontend/src/pages/Home/` | `STYLE:1004-*` |
| Todos os cursos | `frontend/src/pages/Courses/Courses.vue`, `components/CourseCard.vue` | `STYLE:1005-*` |
| Área do lobinho | `frontend/src/pages/Home/StudentHome.vue` (ou nova página) | `STYLE:1006-*` |
| Curso com aula fechada | `frontend/src/pages/Courses/CoursePage.vue` | `STYLE:1007-*` |
| Curso com aula aberta | `frontend/src/pages/Lesson.vue`, `components/StudentLessonSidebar.vue` | `STYLE:1008-*` |

> **Atenção para a mudança de layout.** Hoje o app tem **menu lateral fixo** (`AppSidebar.vue`). O Figma tem
> **barra superior** com um painel lateral que abre sob demanda. Isso é uma mudança estrutural
> de layout, e não só de cor. Por isso a barra superior vem **antes** das páginas (`STYLE:1003`).


## 3.1 Páginas administrativas e de instrutor (também precisam de estilização)

Além das 7 telas do Figma, o app tem **dezenas de telas de painel** (instrutor e administrador).
Escaneadas a partir de `frontend/src/routes.js`, `frontend/src/components/Settings/` e `lms/www/`.
Todas viraram issues `STYLE:16xx` para Emanuel e Matheus, e o `EPICO:1500` pede que Emanuel
**termine o desenho delas no Figma**.

| Grupo | Telas (rota) | Issues |
|---|---|---|
| **Tarefas e entregas** | Tarefas `/assignments`, formulário de tarefa, **entregas dos alunos** `/assignments/submissions`, **correção de uma entrega** `/assignment-submission/...` | `STYLE:1600-*` |
| **Usuários e login** | **Cadastro por convite** `lms/www/new-sign-up.html` (onde o usuário define nome de usuário e senha), usuários, convites e papéis, estrutura das Configurações (Geral, Cadastro, Marca, Preferências), assistente `/setup` | `STYLE:1610-*` |
| **Perfil** | `/user/:username` e `/user/:username/edit` | `STYLE:1620-*` |
| **Gestão de cursos** | Criar/editar curso, editor de aula e capítulo, painel do curso, matrícula e importação | `STYLE:1630-*` |
| **Configurações** | Progresso, Categorias, Selos, Comunicação (e-mail), integrações, pagamentos | `STYLE:1640-*` |
| **Avaliações** (baixa prioridade) | Quizzes, respostas, exercícios de programação | `STYLE:1650-*` |
| **Turmas e programas** (baixa prioridade) | `/batches`, `/programs` | `STYLE:1660-*` |
| **Demais** | Estatísticas, certificado, vagas, importação, cobrança, erros e estados, celular | `STYLE:1670-*` |

Várias dessas funcionalidades (vagas, cobrança, pagamentos, turmas, programas) **provavelmente não serão
usadas** pela {IN}. Nesses casos, a decisão é **esconder do menu** em vez de estilizar. Cada issue de
baixa prioridade traz esse aviso.

## 4. Conteúdo a cadastrar (feito pelo backend, dentro da interface)

Origem: PDF "Todo conteúdo do Treinamento 27.1". Tudo isso é cadastrado **pela interface da plataforma**
(a área de instrutor), sem mexer em código. Isso é o `EPICO:2000`.

| # | Curso | Aulas | Tarefa |
|---|---|---|---|
| 1 | JavaScript | 18 | Existe, **mas é entregue por e-mail**, não pela plataforma |
| 2 | GitHub | 10 | Não tem |
| 3 | HTML | 10 | Tem (vídeo-tarefa) |
| 4 | CSS | 17 | Tem (vídeo-tarefa) |
| 5 | APIs e Promises | 6 (+ playlist alternativa) | Vídeo-tarefa **sem link no documento** |
| 6 | Projeto Carrinhos | só vídeos de apoio | Projeto em equipe (3 vídeos de apoio) |
| 7 | TypeScript | 6 | Não informada |
| 8.1 | React (Front-end) | 26 | Vídeo-tarefa **"A DEFINIR"** |
| 8.2 | Node (Back-end) | 39 | Vídeo-tarefa e vídeo de setup **"A DEFINIR"** |
| 9 | Projeto Cop{IN}ha (final) | só vídeo da tarefa | Projeto final em equipe |

Os links das playlists e das tarefas estão no PDF original. As tarefas em PDF estão na pasta do
Google Drive citada nele ("Tarefas").

### Pendências de informação (precisam de resposta antes de cadastrar)

- [ ] **APIs e Promises:** o campo "Vídeo Tarefa" está vazio.
- [ ] **React:** vídeo-tarefa marcado "A DEFINIR".
- [ ] **Node:** vídeo-tarefa e vídeo de setup marcados "A DEFINIR".
- [ ] **JavaScript:** a tarefa é entregue por e-mail. Manter assim, ou passar a entregar pela plataforma?
- [ ] **TypeScript:** o PDF não diz se existe tarefa.
- [ ] O PDF cita "Processo Seletivo **26.2**" no projeto final, mas o arquivo se chama **27.1**. Confirmar qual é o correto.
- [ ] O Figma mostra cursos que **não estão no PDF** (SQL, Python, UX/UI Design, Git e GitHub). Eram só
      exemplos de layout ou serão cursos reais?
- [ ] A pasta do Drive com as tarefas em PDF é a fonte oficial dos arquivos? (Quem tem acesso a ela?)

## 5. Deploy e CI/CD

Nada disso existe para o nosso fork. Os fluxos herdados do Frappe pedem máquinas com o rótulo `frappe-arc`, que pelo
que se vê pertencem à organização original. No nosso repositório, esses jobs provavelmente ficam
esperando por uma máquina que não existe (**verificar** na primeira execução).
Isso é o `EPICO:4000`, atribuído a Davi e Douglas. O arquivo de CI/CD já foi criado em
`.github/workflows/rocketin-ci-cd.yml` e precisa ser revisado e ativado por eles.
