<template>
	<PageHeader :breadcrumbs="breadcrumbs" :loading="isQuizPending">
		<template #actions>
			<template v-if="!readOnlyMode">
				<Badge
					v-if="doc?.name && !locked"
					:theme="hasUnsavedWork ? 'amber' : 'green'"
				>
					{{ hasUnsavedWork ? __('Not saved') : __('Saved') }}
				</Badge>
				<template v-if="doc?.name">
					<HeaderButton
						variant="subtle"
						icon="lucide-link"
						:label="__('Copy link')"
						@click="copyQuizLink"
					/>
					<HeaderButton
						variant="subtle"
						icon="lucide-eye"
						:label="previewLabel"
						:aria-pressed="previewing"
						:disabled="!previewing && (!!draft || dirtyCardNames.size > 0)"
						@click="togglePreview"
					/>
					<HeaderButton
						variant="subtle"
						icon="lucide-clipboard-list"
						:label="__('Submissions')"
						@click="goToSubmissions"
					/>
					<AssessmentShare
						doctype="LMS Quiz"
						:name="doc.name"
						:title="doc.title"
					/>
					<HeaderButton
						v-if="!locked"
						variant="subtle"
						theme="red"
						icon="lucide-trash-2"
						:label="__('Delete')"
						@click="deleteQuiz"
					/>
				</template>
			</template>
		</template>
	</PageHeader>
	<h1 class="sr-only">{{ pageTitle }}</h1>
	<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
	<SkeletonLoader v-if="isQuizPending" variant="form" class="flex-1" />
	<LoadError v-else-if="loadError" :error="loadError" @retry="loadQuiz" />
	<div
		v-else-if="doc"
		class="grid flex-1 grid-cols-1 lg:min-h-0 @4xl:grid-cols-[7fr,3fr]"
	>
		<div class="flex min-h-0 flex-col overflow-y-auto px-5 py-5">
			<div v-if="previewing" data-testid="quiz-preview" class="w-full">
				<Quiz :quizName="quizDetails.doc!.name" preview />
			</div>
			<template v-else>
				<p
					v-if="notAuthor"
					data-testid="quiz-read-only-note"
					class="mb-5 text-base text-ink-gray-6"
				>
					{{ __('Only the authors of this quiz can edit it.') }}
				</p>
				<div
					v-if="!locked"
					class="mb-5 flex flex-wrap items-center gap-3"
					data-testid="question-toolbar"
				>
					<FormControl
						class="min-w-48 flex-1"
						type="text"
						:disabled="isNew"
						v-model="searchQuery"
						:placeholder="__('Search questions')"
						:aria-label="__('Search questions')"
					>
						<template #prefix
							><span class="lucide-search size-4 text-ink-gray-5"
						/></template>
					</FormControl>
					<div class="flex shrink-0 items-center gap-2">
						<Button
							v-if="can('LMS Question', 'create')"
							variant="subtle"
							:disabled="isNew || bankOpen"
							@click="addBlankQuestion"
						>
							<template #prefix><span class="lucide-plus size-4" /></template>
							{{ __('New question') }}
						</Button>
						<Button
							v-if="can('LMS Question', 'read')"
							variant="subtle"
							:disabled="isNew || (bankOpen && !bankSelectionCount)"
							@click="bankOpen ? addSelectedFromBank() : openBank()"
						>
							<template #prefix
								><span class="lucide-library size-4"
							/></template>
							{{ bankOpen ? __('Add questions') : __('Question bank') }}
						</Button>
					</div>
				</div>

				<EmptyStateLayout
					v-if="isNew"
					data-testid="quiz-unnamed-state"
					name="Quiz"
					icon="lucide-pencil-line"
					:title="__('Name the quiz first')"
					:description="
						__(
							'Fill in the title under Details. The quiz is created then, and questions can go in.'
						)
					"
				/>

				<Alert
					v-else-if="showOpenEndedNotice"
					class="manual-grading-alert mb-5"
					theme="amber"
					dismissible
					:title="__('Manual grading')"
					@dismiss="dismissOpenEndedNotice"
				>
					<template #description>
						<p class="text-ink-gray-7">
							{{
								__(
									'Students answer in a rich-text editor (image embeds allowed).'
								)
							}}
							{{
								__(
									"An open-ended question can't be mixed with other types, and live answer-reveal is turned off for this quiz."
								)
							}}
						</p>
						<router-link
							class="font-medium text-ink-gray-8 underline underline-offset-2"
							:to="{
								name: 'QuizSubmissions',
								query: { quiz: quizDetails.doc!.name },
							}"
						>
							{{ __('Grade submissions') }}
						</router-link>
					</template>
				</Alert>

				<QuizQuestionList
					v-if="!isNew"
					:quizName="quizDetails.doc!.name"
					:rows="quizDetails.doc!.questions"
					:draft="draft"
					:typeRows="typeRows"
					:questionMeta="questionMeta"
					:editingNames="editingNames"
					:searchQuery="searchQuery"
					:locked="locked"
					:reorderDisabled="reorderDisabled"
					:persisting="persisting"
					@addBlank="addBlankQuestion"
					@edit="openCard"
					@done="closeCard"
					@dirtyChange="setCardDirty"
					@changed="applyQuestionChange"
					@deleted="removeQuestion"
					@duplicated="duplicateQuestion"
					@persistDraft="persistDraft"
					@discardDraft="discardDraft"
					@draftTypeChanged="onDraftTypeChanged"
				/>
			</template>
		</div>

		<div
			id="quiz-details-panel"
			class="order-first min-w-0 border-b lg:order-none lg:min-h-0 lg:overflow-y-auto lg:border-b-0 lg:border-s"
		>
			<QuestionBankPanel
				v-if="rightPanel === 'bank' && doc?.name"
				ref="bankPanel"
				:quizName="quizDetails.doc!.name"
				:initialType="hasOpenEnded ? 'Open Ended' : ''"
				:inQuizQuestionNames="questions.map((r) => r.question)"
				:allowedTypes="allowedQuestionTypesFor(typeRows)"
				@added="addQuestionsFromBank"
				@selection-change="bankSelectionCount = $event"
				@close="closeBank"
			/>
			<QuizSettingsPanel
				v-else
				:doc="doc"
				:questionCount="questions.length"
				:locked="locked"
				@named="createIfNamed"
			/>
		</div>
	</div>
</template>
<script setup lang="ts">
import {
	Alert,
	dialog,
	FormControl,
	Button,
	usePageMeta,
	toast,
	Badge,
} from 'frappe-ui'
import HeaderButton from '@/components/HeaderButton.vue'
import AssessmentShare from '@/components/Assessment/AssessmentShare.vue'
import EmptyStateLayout from '@/components/Layouts/EmptyStateLayout.vue'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import QuestionBankPanel from '@/components/Quiz/QuestionBankPanel.vue'
import QuizQuestionList from '@/components/Quiz/QuizQuestionList.vue'
import type { QuestionMeta } from '@/components/Quiz/QuizQuestionList.vue'
import QuizSettingsPanel from '@/components/Quiz/QuizSettingsPanel.vue'
import SkeletonLoader from '@/components/SkeletonLoader.vue'
import LoadError from '@/components/LoadError.vue'
import { firstLoadError } from '@/utils/loadError'
import { useLoadingAnnouncement } from '@/utils/a11y'
import Quiz from '@/components/Quiz.vue'
import {
	allowedQuestionTypesFor,
	nextQuestionUiType,
	toBackendType,
	toUiType,
} from '@/utils/quizQuestion'
import type { QuestionFields } from '@/utils/quizQuestion'
import type { FrappeError } from '@/data'
import type { QuizFormDoc, QuizFormRow, SessionUser } from '@/types'
import {
	computed,
	reactive,
	ref,
	onMounted,
	onUnmounted,
	inject,
	watch,
} from 'vue'
import {
	useKeyboardShortcuts,
	saveShortcut,
} from '@/composables/useKeyboardShortcuts'
import { sessionStore } from '@/stores/session'
import { useDebounceFn } from '@vueuse/core'

import { onBeforeRouteLeave, useRouter } from 'vue-router'
import type { RouteLocationRaw } from 'vue-router'
import { sanitizeOnWrite } from '@/utils/sanitizeOnWrite'
import { getLmsRoute } from '@/utils/basePath'
import { resourceErrorMessage } from '@/utils/resource'
import { can, useCan } from '@/data/can'
import { useFrappe, useFrappeGetDoc, useFrappeMutation } from '@/data'

const { brand } = sessionStore()
const { call } = useFrappe()
const rightPanel = ref<'settings' | 'bank'>('settings')
const bankOpen = computed(() => rightPanel.value === 'bank')

// The toolbar drives the panel through its exposed method. `close` is the single way out.
const bankPanel = ref<InstanceType<typeof QuestionBankPanel> | null>(null)
// The panel is v-if'd, so the count has to be dropped with it, or Add questions
// comes back live over an empty selection.
const bankSelectionCount = ref(0)

const openBank = () => {
	bankSelectionCount.value = 0
	rightPanel.value = 'bank'
}

const closeBank = () => {
	bankSelectionCount.value = 0
	rightPanel.value = 'settings'
}

const addSelectedFromBank = () => bankPanel.value?.addSelected()

// The draft lives here, never in doc.questions, which a load and a save replace wholesale.
const draft = ref<QuizFormRow | null>(null)

// Not a sentinel. QuestionCard derives its DOM ids from row.name, so a draft needs one.
const DRAFT_ROW_NAME = 'new-question'

// Real rows only, and a Set, because closing card B must not close card A.
const editingNames = reactive(new Set<string>())

// An open card's edits live in its own object, so the badge and leave guard read them here.
const dirtyCardNames = reactive(new Set<string>())

// Opens asked for mid-save wait for the response, which would unmount the new
// editor. Keyed by row name: a locally added row's synthetic name is replaced
// by the save before the flush.
const pendingCardOpens = new Map<string, string | null>()
// Local rows get frappe's unsaved-child name for keying only. savedQuestions() strips it.
let newRowCount = 0
const newRowName = () => `new-lms-quiz-question-${++newRowCount}`

const searchQuery = ref('')
const questionMeta = ref<Record<string, QuestionMeta>>({})
const user = inject<SessionUser>('$user')!
const router = useRouter()
const readOnlyMode = window.read_only_mode

const deleteQuiz = () => {
	dialog.confirm({
		title: __('Delete this quiz?'),
		message: __(
			'Deleting this quiz permanently removes it and its submissions. This action cannot be undone. Are you sure you want to continue?'
		),
		actions: [
			{
				label: __('Delete'),
				theme: 'red',
				variant: 'solid',
				onClick({ close }) {
					return call
						.post('frappe.client.delete', {
							doctype: 'LMS Quiz',
							name: quizDetails.doc!.name,
						})
						.then(() => {
							quizDetails.doc = null
							toast.success(__('Quiz deleted successfully'))
							router.push({ name: 'Quizzes' })
						})
						.catch((err: FrappeError) => {
							toast.error(err.messages?.[0] || __('Could not delete the quiz'))
						})
						.finally(close)
				},
			},
		],
	})
}

const props = withDefaults(defineProps<{ quizID?: string }>(), { quizID: '' })

// A quiz takes its docname from its title, so nothing is written until the author
// has given it one. Until then the fields edit this object and no doc exists.
const isNew = computed(() => !props.quizID)

// Placing a quiz in a lesson grants use only, so a non-author opens it read-only.
const { data: canWrite } = useCan('LMS Quiz', 'write', () => props.quizID)
const locked = computed(() => readOnlyMode || canWrite.value !== true)
const { data: canCreate } = useCan('LMS Quiz', 'create')
watch(
	canCreate,
	(allowed) => {
		if (!isNew.value || allowed !== false) return
		toast.warning(__('You do not have permission to create quizzes.'))
		router.push({ name: 'Quizzes' })
	},
	{ immediate: true }
)
const notAuthor = computed(() => !readOnlyMode && canWrite.value === false)
const newQuiz = reactive<QuizFormDoc>({ title: '', passing_percentage: 100 })
// What the insert sent. Until the server copy loads, typing still lands in newQuiz,
// and the fields changed since then are carried onto that copy.
const sentOnCreate = ref<QuizFormDoc | null>(null)
const doc = computed(() =>
	isNew.value || (sentOnCreate.value && !quizDetails.doc)
		? newQuiz
		: quizDetails.doc
)

const questions = computed(() => quizDetails.doc?.questions || [])

// idx is renumbered by position, because append() keeps whatever idx it is handed.
// An invented name is stripped, or _init_child updates a child row that does not exist.
const savedQuestions = () =>
	questions.value.map(({ name, ...rest }, position) => {
		const row: Partial<QuizFormRow> & { idx: number } = {
			...rest,
			idx: position + 1,
		}
		if (name && !name.startsWith('new-')) row.name = name
		return row
	})

// A save replaces doc wholesale and unmounts every open editor, so a save waits for them.
const canSave = computed(
	() =>
		!locked.value &&
		quizDetails.isDirty &&
		!draft.value &&
		editingNames.size === 0
)

// After a delete, doc is null while originalDoc is not, so isDirty alone would prompt.
// The draft counts on its own, because it lives outside the doc and may not have dirtied it.
const hasUnsavedWork = computed(
	() =>
		!!quizDetails.doc &&
		(quizDetails.isDirty || !!draft.value || dirtyCardNames.size > 0)
)

const openCard = (row: QuizFormRow) => {
	if (saveInFlight) pendingCardOpens.set(row.name, row.question)
	else editingNames.add(row.name)
}

// One place for the per-card lifecycle, so a row is never in one set and not the others.
const closeCard = (name: string) => {
	editingNames.delete(name)
	pendingCardOpens.delete(name)
	dirtyCardNames.delete(name)
}

const setCardDirty = (row: QuizFormRow, isDirty: boolean) => {
	if (isDirty) dirtyCardNames.add(row.name)
	else dirtyCardNames.delete(row.name)
}

// Runs once the save settles, landed or failed, because a failure must not eat the click.
const flushPendingCardOpens = () => {
	for (const [name, question] of pendingCardOpens) {
		// The row may have been deleted mid-request, and a name addressing nothing locks the page.
		const row =
			questions.value.find((r) => r.name === name) ??
			(question && questions.value.find((r) => r.question === question))
		if (row) editingNames.add(row.name)
	}
	pendingCardOpens.clear()
}

// Reorder is locked while any card is open, or a drop reindexes underneath it.
const reorderDisabled = computed(() => editingNames.size > 0 || !!draft.value)

// True for the round trip that turns a draft into a question, so a double click cannot insert twice.
const persisting = ref(false)

// The mixing rule covers the whole quiz, so an open draft counts before it is persisted.
const typeRows = computed(() =>
	draft.value ? [...questions.value, draft.value] : questions.value
)

const hasOpenEnded = computed(() =>
	typeRows.value.some((row) => toUiType(row) === 'open_ended')
)

// Session-scoped, keyed on props.quizID, computed rather than read once: this
// page is patched, not remounted, when the insert replaces /quizzes/new.
// sessionStorage throws when site data is blocked.
const noticeDismissalKey = computed(
	() => `lms:quiz:${props.quizID}:open-ended-notice-dismissed`
)

const readNoticeDismissal = (key: string): boolean => {
	try {
		return sessionStorage.getItem(key) === 'true'
	} catch {
		return false
	}
}

const openEndedNoticeDismissed = ref(
	readNoticeDismissal(noticeDismissalKey.value)
)

// The key changes once, when the insert names the quiz, and this page is patched
// rather than remounted, so the flag has to be re-read against the real quiz.
watch(noticeDismissalKey, (key) => {
	openEndedNoticeDismissed.value = readNoticeDismissal(key)
})

const dismissOpenEndedNotice = () => {
	openEndedNoticeDismissed.value = true
	try {
		sessionStorage.setItem(noticeDismissalKey.value, 'true')
	} catch {
		// Hidden either way. A storage failure costs the memory of it, not the dismissal.
	}
}

// Once the quiz has no open-ended question, a later one gets a fresh banner.
const forgetOpenEndedDismissal = () => {
	openEndedNoticeDismissed.value = false
	try {
		sessionStorage.removeItem(noticeDismissalKey.value)
	} catch {
		// Nothing to undo: the ref above is what the render reads.
	}
}

const showOpenEndedNotice = computed(
	() => hasOpenEnded.value && !openEndedNoticeDismissed.value
)

// Preview swaps in the same <Quiz> a learner sees, which reads the saved quiz off the server.
// Anything the form is still holding is saved first, or the preview is a version behind.
const previewing = ref(false)
const previewLabel = computed(() =>
	previewing.value ? __('Close preview') : __('Preview')
)
const togglePreview = async () => {
	if (previewing.value) {
		previewing.value = false
		return
	}
	// closeCard only drops the row from the parent's sets; the card's Close
	// reverts `working`, so closing or unmounting a card with edits discards them.
	// Preview may not do that for the author.
	if (dirtyCardNames.size) return
	// The preview reads the SAVED quiz, and submitQuiz refuses while a card is open,
	// so close them first rather than previewing a version the author cannot see.
	for (const name of Array.from(editingNames)) closeCard(name)
	await submitQuiz({ notify: false })
	// A save that failed leaves the doc dirty, and submitQuiz resolves either way, so
	// without this the preview opens on last-saved content. Its own error toast is the
	// message; an open draft is held off by the button's own disabled state.
	if (hasUnsavedWork.value) return
	// v-if, not v-show: <Quiz> fetches on mount, so a hidden instance would go stale.
	previewing.value = true
}

// The learner-facing page, the link an author shares.
const copyQuizLink = async () => {
	const link = `${window.location.origin}${getLmsRoute(
		`quiz/${encodeURIComponent(quizDetails.doc!.name)}`
	)}`
	try {
		await copyText(link)
		toast.success(__('Link copied'))
	} catch {
		toast.error(__('Could not copy the link: {0}').format(link))
	}
}

// navigator.clipboard exists only on HTTPS or localhost, so a site served over
// plain http (a bench on a LAN hostname) falls back to the older copy command.
const copyText = async (text: string) => {
	if (navigator.clipboard?.writeText) {
		await navigator.clipboard.writeText(text)
		return
	}
	const field = document.createElement('textarea')
	field.value = text
	field.setAttribute('readonly', '')
	field.style.position = 'fixed'
	field.style.opacity = '0'
	document.body.appendChild(field)
	field.select()
	const copied = document.execCommand('copy')
	field.remove()
	if (!copied) throw new Error('copy failed')
}

// The cross-quiz list with this quiz's filter applied, not the per-quiz page: the
// filters are right there, so the author can widen the view without going back.
const goToSubmissions = () =>
	router.push({
		name: 'QuizSubmissions',
		query: { quiz: quizDetails.doc!.name },
	})

const refreshQuestionMeta = () => {
	const names = (quizDetails.doc?.questions || []).map((q) => q.question)
	if (names.length)
		call
			.post('lms.lms.quizzes.questions.get_question_meta', {
				questions: JSON.stringify(names),
			})
			.then(({ message }) => (questionMeta.value = message || {}))
	else questionMeta.value = {}
}

// Edited in place and local until Save. A reload would drop rows the server has not seen.
const localRow = ({
	question,
	marks,
	type,
	multiple,
	question_detail,
}: Omit<QuizFormRow, 'name'>): QuizFormRow => ({
	name: newRowName(),
	question,
	marks: marks ?? 1,
	type,
	multiple,
	question_detail,
})

const removeQuestion = (row: QuizFormRow) => {
	const position = questions.value.indexOf(row)
	if (position === -1) return
	quizDetails.doc!.questions.splice(position, 1)
	// Or the deleted row's name sits in the sets forever and locks reorder and Save.
	closeCard(row.name)
	refreshQuestionMeta()
}

// Directly after its source. A copy eight rows down reads as a different question.
const duplicateQuestion = (
	row: QuizFormRow,
	payload: Omit<QuizFormRow, 'name'>
) => {
	const position = questions.value.indexOf(row)
	if (position === -1) return
	quizDetails.doc!.questions.splice(position + 1, 0, localRow(payload))
	refreshQuestionMeta()
}

// Written in place so the row reads true with no refetch. Undefined is skipped, never assigned.
const applyQuestionChange = (
	row: QuizFormRow,
	changes: Partial<QuizFormRow> = {}
) => {
	for (const field of ['marks', 'question_detail', 'type', 'multiple'] as const)
		if (changes[field] !== undefined)
			Object.assign(row, { [field]: changes[field] })
	refreshQuestionMeta()
}

const addQuestionsFromBank = (added: Omit<QuizFormRow, 'name'>[] = []) => {
	for (const payload of added)
		quizDetails.doc!.questions.push(localRow(payload))
	refreshQuestionMeta()
}

// Writes nothing. The draft is local until the card asks to be persisted.
const addBlankQuestion = () => {
	if (!quizDetails.doc) return
	if (draft.value) return
	draft.value = {
		name: DRAFT_ROW_NAME,
		question: null,
		marks: 1,
		type: toBackendType(nextQuestionUiType(questions.value)).type,
		question_detail: '',
	}
}

// The card owns the type while open, and this mirror keeps hasOpenEnded right meanwhile.
const onDraftTypeChanged = ({
	type,
	multiple,
}: Pick<QuizFormRow, 'type' | 'multiple'>) => {
	if (!draft.value) return
	draft.value.type = type
	draft.value.multiple = multiple
}

// Writes the bank record only. The quiz's own row stays local until the next save.
const persistDraft = async ({
	question_doc,
	marks,
}: {
	question_doc: QuestionFields
	marks: number
}) => {
	if (persisting.value) return
	persisting.value = true
	try {
		const { message: created } = await call.post<{ message: { name: string } }>(
			'frappe.client.insert',
			{ doc: { doctype: 'LMS Question', ...question_doc } }
		)
		quizDetails.doc!.questions.push(
			localRow({
				question: created.name,
				marks,
				type: draft.value?.type,
				multiple: draft.value?.multiple,
				question_detail: question_doc.question ?? undefined,
			})
		)
		// Cleared only once the insert lands, so a failure leaves the typing on screen.
		draft.value = null
		refreshQuestionMeta()
	} catch (err) {
		toast.error((err as FrappeError).messages?.[0] || String(err))
	} finally {
		persisting.value = false
	}
}

const discardDraft = () => {
	draft.value = null
}

// The question set is local, so leaving throws it away. This covers in-app navigation.
let leavingWithoutSaving = false

onBeforeRouteLeave((to) => {
	if (leavingWithoutSaving || !hasUnsavedWork.value) return true

	// Cancel first, then re-issue from the button.
	dialog.confirm({
		title: __('Leave without saving?'),
		message: __(
			'The questions you have added, removed or reordered are not saved yet. Leaving this page discards them.'
		),
		actions: [
			{
				label: __('Discard changes'),
				theme: 'red',
				variant: 'solid',
				onClick({ close }) {
					leavingWithoutSaving = true
					close()
					router.push(to).catch(() => {
						leavingWithoutSaving = false
					})
				},
			},
			{
				label: __('Keep editing'),
				onClick({ close }) {
					close()
				},
			},
		],
	})
	return false
})

// The browser writes the text. Both calls are needed for the prompt to appear at all.
const warnOnUnload = (event: BeforeUnloadEvent) => {
	if (!hasUnsavedWork.value) return
	event.preventDefault()
	event.returnValue = ''
}

onMounted(() => {
	window.addEventListener('beforeunload', warnOnUnload)
	if (!user.data?.can_author_assessments) {
		router.push({ name: 'Courses' })
		return
	}
	canOpen.value = true
})

// Removed by identity, or the warning follows the author onto every later page.
onUnmounted(() => {
	window.removeEventListener('beforeunload', warnOnUnload)
	// Or a tick armed on the way out persists the changes the author chose to discard.
	autosaveStopped = true
	autosaveGeneration += 1
})

// ignoreTyping: false so Cmd/Ctrl+S saves even while the cursor is in a field.
useKeyboardShortcuts({
	ignoreTyping: false,
	shortcuts: [saveShortcut(() => submitQuiz())],
})

// Created on the title's blur, not on a keystroke: the docname comes from the title.
const creating = ref(false)

const createIfNamed = async () => {
	if (!isNew.value || creating.value) return
	newQuiz.title = sanitizeOnWrite(newQuiz.title.trim())
	if (!newQuiz.title) return
	creating.value = true
	try {
		const sent = { ...newQuiz }
		const { message: created } = await call.post('frappe.client.insert', {
			doc: { doctype: 'LMS Quiz', ...sent },
		})
		sentOnCreate.value = sent
		// The page is not remounted by this: the quizID watch above picks the quiz up.
		router.replace({ name: 'QuizForm', params: { quizID: created.name } })
	} catch (error) {
		creating.value = false
		toast.error(resourceErrorMessage(error, __('Error creating quiz')))
	}
}

const carryTypingSinceCreate = () => {
	const sent = sentOnCreate.value
	if (!sent || !quizDetails.doc) return
	sentOnCreate.value = null
	for (const [key, value] of Object.entries(newQuiz))
		if (value !== sent[key as keyof QuizFormDoc])
			Object.assign(quizDetails.doc, { [key]: value })
}

// A working copy the form edits in place; the SDK's cached doc stays as the server sent it.
const quizDetails: {
	doc: (QuizFormDoc & { name: string; questions: QuizFormRow[] }) | null
	originalDoc: QuizFormDoc | null
	isDirty: boolean
} = reactive({
	doc: null,
	originalDoc: null,
	isDirty: computed(
		(): boolean =>
			JSON.stringify(quizDetails.doc) !==
			JSON.stringify(quizDetails.originalDoc)
	),
})
const setQuizDoc = (data: unknown) => {
	quizDetails.doc = JSON.parse(JSON.stringify(data))
	quizDetails.originalDoc = JSON.parse(JSON.stringify(data))
}

// Opened once the page has checked the user may edit quizzes. /quizzes/new and
// /quizzes/:quizID patch this page rather than remount it, so the key follows the param.
const canOpen = ref(false)
const quizRead = useFrappeGetDoc('LMS Quiz', () =>
	canOpen.value && props.quizID ? props.quizID : null
)
watch(
	quizRead.data,
	(data) => {
		if (!data) return
		setQuizDoc(data)
		carryTypingSinceCreate()
		refreshQuestionMeta()
	},
	{ immediate: true }
)
const loadQuiz = () => quizRead.mutate()

const isQuizPending = computed(
	() => quizRead.isValidating.value && !quizDetails.doc && !sentOnCreate.value
)

const loadError = computed(() =>
	firstLoadError({ doc: quizDetails.doc, error: quizRead.error.value })
)

const loadingAnnouncement = useLoadingAnnouncement(
	() => isQuizPending.value,
	() => (quizDetails.doc ? __('Quiz loaded') : '')
)

// Restores the doc when the server refuses it, as the old document resource did.
const saveQuiz = (values: object) => {
	const previous = JSON.stringify(quizDetails.doc)
	Object.assign(quizDetails.doc!, values)
	return call
		.post('frappe.client.set_value', {
			doctype: 'LMS Quiz',
			name: quizDetails.doc!.name,
			fieldname: values,
		})
		.then(
			(body) => {
				setQuizDoc(body.message)
				return body
			},
			(error) => {
				quizDetails.doc = JSON.parse(previous)
				throw error
			}
		)
}

const validateTitle = () => {
	quizDetails.doc!.title = sanitizeOnWrite(quizDetails.doc!.title.trim())
}

// total_marks is stored but decided by the questions, so it is recomputed here.
watch(
	() => quizDetails.doc?.questions,
	() => {
		if (!quizDetails.doc) return
		quizDetails.doc.total_marks = calculateTotalMarks()
	},
	{ deep: true }
)

// Below quizDetails, because watch reads its source at once and doc is not declared yet.
watch(hasOpenEnded, (present) => {
	if (!present) forgetOpenEndedDismissal()
})

watch(
	() => quizDetails.doc?.enable_proctoring,
	(enabled) => {
		if (enabled) {
			if (!quizDetails.doc!.max_violations) {
				quizDetails.doc!.max_violations = 3
			}
		}
	}
)

// Resolves to whether the quiz reached the server, which is what lets autosave re-arm.
let saveInFlight: Promise<boolean> | null = null

// One id for every save failure, so a quiz the server keeps rejecting says so once
// rather than stacking a toast per attempt. A save that lands clears it.
const SAVE_FAILED_TOAST = 'quiz-save-failed'

const saveQuizMutation = useFrappeMutation({ run: saveQuiz })

const submitQuiz = ({ notify = true } = {}): Promise<boolean> => {
	// Nothing to save once the quiz is deleted, and no side effect may re-insert it.
	if (!quizDetails.doc) return Promise.resolve(false)
	if (saveInFlight) return saveInFlight
	if (!canSave.value) return Promise.resolve(false)
	validateTitle()
	let saved = false
	const values = {
		...quizDetails.doc,
		questions: savedQuestions(),
		total_marks: calculateTotalMarks(),
	}
	// The Share dialog owns general access; the cached copy may be stale.
	delete values.general_access
	saveInFlight = saveQuizMutation
		.run(values, {
			onSuccess() {
				saved = true
				rejectedSnapshot = null
				toast.dismiss(SAVE_FAILED_TOAST)
				// Silent for an autosave. The failure below still speaks either way.
				if (notify) toast.success(__('Quiz updated successfully'))
			},
			onError(err) {
				// saveQuiz has already restored the doc by now, so this is the
				// content the retry guard measures a later edit against.
				rejectedSnapshot = JSON.stringify(quizDetails.doc)
				// The server message is the actionable half, so the warning wraps around it.
				// It stays up until dismissed, because nobody is watching an autosave fail.
				toast.error(
					__('{0} Your changes are not saved.').format(
						err.messages?.[0] || err
					),
					{ id: SAVE_FAILED_TOAST, duration: Infinity }
				)
			},
		})
		.then(() => saved)
		.finally(() => {
			saveInFlight = null
			// The doc is already replaced, so nothing is left to unmount these cards.
			flushPendingCardOpens()
		})
	return saveInFlight
}

// One gate, canSave, because replacing the doc under an open card is the thing to avoid.
const AUTOSAVE_DELAY = 1200

// Neither debounce here has a cancel, so an armed tick carries the generation it was armed in.
let autosaveGeneration = 0
let autosaveStopped = false

// The doc as the server last rejected it. saveQuiz REPLACES the doc object on a
// failure, tripping the same deep watcher an edit does, so the save re-fires every 1.2s.
let rejectedSnapshot: string | null = null

const autosave = useDebounceFn((generation: number) => {
	if (autosaveStopped) return
	if (generation !== autosaveGeneration) return
	// Two responses in flight would race to replace doc, and the loser would win.
	if (saveInFlight || !canSave.value) return
	submitQuiz({ notify: false }).then((saved) => {
		// Only after a save that landed, or a failure retries for as long as the page is open.
		if (saved) armAutosave()
	})
}, AUTOSAVE_DELAY)

const armAutosave = () => {
	autosaveGeneration += 1
	if (autosaveStopped || !canSave.value) return
	if (
		rejectedSnapshot !== null &&
		JSON.stringify(quizDetails.doc) === rejectedSnapshot
	)
		return
	autosave(autosaveGeneration)
}

// canSave is a source, not just a read, so opening a card disarms an armed tick.
watch([() => quizDetails.doc, canSave], () => armAutosave(), {
	deep: true,
})

// Mirrors LMS Quiz.calculate_total_marks. The limit only counts while shuffle
// is on (validate_limit zeroes it otherwise), and the server sums the first N
// rather than multiplying the first row's marks.
const calculateTotalMarks = () => {
	const rows = savedQuestions()
	const limit = quizDetails.doc?.shuffle_questions
		? Number(quizDetails.doc?.limit_questions_to) || 0
		: 0
	const counted = limit ? rows.slice(0, limit) : rows
	return counted.reduce((total, row) => total + (Number(row.marks) || 0), 0)
}

// A new quiz's title changes on every keystroke, so its heading stays fixed.
const pageTitle = computed(() =>
	isNew.value ? __('New Quiz') : doc.value?.title || __('Quiz')
)

const breadcrumbs = computed(() => {
	const crumbs: { label: string; route?: RouteLocationRaw }[] = [
		{
			label: __('Quizzes'),
			route: {
				name: 'Quizzes',
			},
		},
	]

	if (isNew.value) {
		crumbs.push({ label: __('New Quiz') })
	} else if (doc.value?.title) {
		crumbs.push({
			label: doc.value.title,
			route: { name: 'QuizForm', params: { quizID: props.quizID } },
		})
	}
	return crumbs
})

usePageMeta(() => {
	return {
		title: doc.value?.title,
		icon: brand.favicon,
	}
})
</script>

<style scoped>
.manual-grading-alert > :deep([data-slot='dismiss']) {
	top: 0.625rem;
	right: auto;
	inset-inline-end: 0.625rem;
}
</style>
