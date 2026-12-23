<template>
	<div class="flex flex-1 min-h-0">
		<div class="relative flex min-w-0 flex-1 flex-col overflow-hidden">
			<Transition
				enter-active-class="transition-opacity duration-200 delay-200"
				enter-from-class="opacity-0"
				leave-active-class="transition-opacity duration-100"
				leave-to-class="opacity-0"
			>
				<Button
					v-if="panelAvailable && !chaptersOpen"
					variant="subtle"
					class="absolute end-5 top-4 z-10"
					data-testid="show-chapters"
					@click="openChaptersPanel()"
				>
					<template #prefix>
						<span class="lucide-panel-right-open size-4" />
					</template>
					{{ __('Chapters') }}
				</Button>
			</Transition>
			<div class="overflow-y-auto h-full">
				<SkeletonLoader
					v-if="outline.loading && !outline.data"
					variant="editor-content"
				/>
				<CourseEditorEmptyState
					v-else-if="!selected && outline.data"
					:courseName="props.course.data.name"
					:chapters="outline.data"
					:isMobile="isMobile"
					@create-chapter="openChapterForm"
					@add-lesson="onAddLesson"
				/>
				<!-- A lesson the plan made shows read only; its plan changes it. -->
				<AIPlanLessonView
					v-else-if="selected && madeByPlan"
					:key="`plan-${selected.name}`"
					:courseName="props.course.data.name"
					:lessonName="selected.name"
					@saved="outline.reload()"
					@notPlanned="notPlanned.add(selected.name)"
				/>
				<!-- Nothing while the outline is missing after a failed fetch: a
				     lesson can't be resolved, and the empty state would lie. -->
				<LessonForm
					v-else-if="selected"
					ref="lessonFormRef"
					:key="`edit-${selected.formKey}-${lessonRevision}`"
					:courseName="props.course.data.name"
					:chapterNumber="selected.chapterNumber"
					:lessonNumber="selected.lessonNumber"
					:draftChapter="selected.draftChapter || ''"
					@saved="onLessonSaved"
					@created="onLessonCreated"
				/>
			</div>
		</div>

		<!-- Slides like the app sidebar: its width animates, the content keeps
		     its own width so it doesn't reflow while the panel moves. -->
		<aside
			v-if="panelAvailable"
			class="hidden min-h-0 shrink-0 overflow-hidden transition-[width] duration-200 ease-flow @2xl:flex"
			:class="chaptersOpen ? 'w-[30%] border-s' : 'w-0'"
			:inert="!chaptersOpen || undefined"
			data-testid="chapters-panel"
		>
			<div class="flex min-h-0 w-full min-w-72 flex-col">
				<CourseChaptersHeader
					collapsible
					class="shrink-0 px-5 pt-4"
					:count="outline.data?.length"
					@add-chapter="openAddChapter"
					@upload-scorm="openScormUpload"
					@hide="foldChaptersPanel"
				/>
				<div class="min-h-0 flex-1 overflow-y-auto">
					<ListSkeleton
						v-if="outline.loading && !outline.data"
						icon
						:rows="8"
						class="p-3"
					/>
					<CourseOutline
						v-else-if="props.course?.data"
						:courseName="props.course.data.name"
						:allowEdit="true"
						:inlineSelect="true"
						:selectedLessonNumber="selected?.number"
						@select-lesson="onSelectLesson"
						@lesson-deleted="onLessonDeleted"
						@chapter-deleted="onChapterDeleted"
						@add-lesson="onAddLesson"
					/>
				</div>
			</div>
		</aside>

		<BottomSheet v-if="isCompact" v-model:open="showChapters">
			<CourseChaptersHeader
				class="sticky top-0 z-10 bg-surface-base px-5 pb-3 pt-1"
				:count="outline.data?.length"
				@add-chapter="openAddChapter"
				@upload-scorm="openScormUpload"
			/>
			<!-- Dragging a lesson must reorder it, not swipe the sheet shut. -->
			<div data-no-sheet-drag class="px-2 pb-4">
				<CourseOutline
					v-if="props.course?.data"
					:courseName="props.course.data.name"
					:allowEdit="true"
					:inlineSelect="true"
					:selectedLessonNumber="selected?.number"
					@select-lesson="onSelectLesson"
					@lesson-deleted="onLessonDeleted"
					@chapter-deleted="onChapterDeleted"
					@add-lesson="onAddLesson"
				/>
			</div>
		</BottomSheet>

		<ScormUploadDialog
			v-if="props.course?.data"
			v-model:open="showScormUpload"
			:courseName="props.course.data.name"
			@added="reloadOutline()"
		/>

		<VideoStatistics
			v-model="showStats"
			:lessonName="statsLessonName"
			:lessonTitle="statsLessonTitle"
		/>
	</div>
</template>

<script setup>
import {
	computed,
	defineAsyncComponent,
	onBeforeUnmount,
	onMounted,
	reactive,
	ref,
	watch,
} from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { BottomSheet, Button } from 'frappe-ui'
import { useFrappeGetCall, useFrappeCache } from '@/data'
import { useSidebar } from '@/stores/sidebar'
import { useSettings } from '@/stores/settings'
import { useScreenSize } from '@/utils/composables'
import CourseOutline from '@/components/CourseOutline.vue'
import CourseEditorEmptyState from '@/components/CourseEditorEmptyState.vue'
import CourseChaptersHeader from '@/components/Courses/CourseChaptersHeader.vue'
import { useFoldablePanel } from '@/composables/useFoldablePanel'
import ScormUploadDialog from '@/components/Modals/ScormUploadDialog.vue'
import { openFormRoute } from '@/composables/useFormRoute'
import {
	useCourseFlowChanges,
	useFlowChanges,
} from '@/composables/useFlowChanges'
import { setFormSource } from '@/composables/formTracking'
import { useTelemetry } from '@framework/ui/telemetry/index'
import SkeletonLoader from '@/components/SkeletonLoader.vue'
import ListSkeleton from '@/components/Skeletons/ListSkeleton.vue'
import LessonForm from '@/pages/LessonForm.vue'
import { PLAN_LESSON_ICONS } from '@/utils/planLesson'
import VideoStatistics from '@/components/Modals/VideoStatistics.vue'
import {
	SELECTION_PARAMS,
	isLessonInChapter,
	resolveTarget,
	selectionQuery,
	targetFromQuery,
} from '@/utils/courseOutline'

// Only an AI course needs it, and it brings the quiz player with it.
const AIPlanLessonView = defineAsyncComponent(() =>
	import('@/components/Courses/AIPlanLessonView.vue')
)

const props = defineProps({
	course: { type: Object, required: true },
})

// Read-only for the parent: the open lesson is derived below.
const selectedModel = defineModel('selected', { default: null })
const route = useRoute()
const router = useRouter()
const { isMobile, isCompact } = useScreenSize()
const { capture } = useTelemetry()
const showChapters = ref(false)

// Collapse the app sidebar while the lesson editor is open to give the
// editing surface room, then restore it on leaving the tab. Mirrors the
// student-facing Lesson.vue pattern.
const sidebarStore = useSidebar()
onMounted(() => {
	sidebarStore.isSidebarCollapsed = true
})
onBeforeUnmount(() => {
	sidebarStore.isSidebarCollapsed = false
})

const STORAGE_KEY = 'lms-course-editor-last-lesson'

function getStoredLesson(courseName) {
	if (!courseName) return null
	try {
		const raw = localStorage.getItem(STORAGE_KEY)
		if (!raw) return null
		const map = JSON.parse(raw)
		return map?.[courseName] || null
	} catch {
		return null
	}
}

function storeLesson(courseName, number) {
	if (!courseName) return
	try {
		const raw = localStorage.getItem(STORAGE_KEY)
		const map = raw ? JSON.parse(raw) : {}
		map[courseName] = number
		localStorage.setItem(STORAGE_KEY, JSON.stringify(map))
	} catch {
		/* ignore */
	}
}

// What the editor is asked to open comes from the route or an action here.
// The selection is resolved from it against the outline, again on every
// outline change, so a target the outline doesn't have yet opens once it
// does. One watcher below writes the result back to the URL and the model.
let draftCount = 0
const nextDraftToken = () => `draft-${++draftCount}`
// A URL that names no lesson opens the course default: the stored lesson,
// else the first.
const targetFromRoute = () =>
	targetFromQuery(route.query, nextDraftToken) ?? { kind: 'default' }
const target = ref(targetFromRoute())

const selected = computed(() =>
	resolveTarget(
		target.value,
		outline.data,
		target.value?.kind === 'default'
			? getStoredLesson(props.course?.data?.name)
			: null
	)
)

// In a course built with AI, a lesson with Lumi, a role-play, a scenario or a drafted check.
// Lessons the plan view found it did not make, despite their icon.
const notPlanned = reactive(new Set())
const madeByPlan = computed(() => {
	const name = selected.value?.name
	if (!name || !props.course?.data?.built_with_ai || notPlanned.has(name))
		return false
	const lesson = (outline.data ?? [])
		.flatMap((chapter) => chapter.lessons ?? [])
		.find((l) => l.name === name)
	return PLAN_LESSON_ICONS.includes(lesson?.icon)
})

// "Add Lesson" opens an empty form; LessonForm creates the lesson once it has a
// title.
// `source` says which control asked, for the lesson_created event.
function onAddLesson({ chapter, source = 'outline' }) {
	target.value = {
		kind: 'draft',
		chapter: chapter.name,
		token: nextDraftToken(),
		source,
	}
	showChapters.value = false
}

// The created lesson keeps the draft's token as its form key, so the form
// isn't remounted and the title keeps its focus and caret. Until the outline
// reload brings the lesson in it has no position: another author may have
// added a lesson meanwhile, so a guessed number could name theirs.
function onLessonCreated({ name, chapter }) {
	const draft = target.value
	if (draft?.kind !== 'draft' || draft.chapter !== chapter) return
	capture('lesson_created', {
		course: props.course.data.name,
		chapter,
		source: draft.source,
	})
	target.value = { kind: 'lesson', name, token: draft.token, chapter }
	reloadOutline()
}

// Reflect an autosaved lesson title/preview-flag in every cached outline of
// the course, so the sidebar updates with no extra request. A brand new lesson
// needs a reload to pull in its outline row.
function onLessonSaved({ name, title, include_in_preview, isNew }) {
	if (isNew) {
		reloadOutline()
		return
	}
	const rename = (body) => {
		for (const chapter of body?.message ?? []) {
			const lesson = chapter.lessons?.find((l) => l.name === name)
			if (lesson) {
				lesson.title = title
				lesson.include_in_preview = include_in_preview ? 1 : 0
				break
			}
		}
		return body
	}
	for (const key of cache.getKeys(outlineKey())) cache.setData(key, rename)
}

// The outline reports a specific lesson/chapter delete. If the lesson open in the
// editor is the one removed, tell the form before clearing the target unmounts
// it, so its teardown flush doesn't set_value the now-deleted document.
// Keyed by docname (not a generic "selection went stale" signal, which is also
// true on a course switch or transient outline) and applied synchronously here,
// so it can't be mis-bound to whichever reload happens to land next.
function onLessonDeleted({ lesson }) {
	if (lessonFormRef.value?.lessonName?.() === lesson) {
		lessonFormRef.value?.markDeleted?.()
	}
	if (selected.value?.name === lesson) target.value = null
}
function onChapterDeleted({ chapter }) {
	// Deleting a chapter takes its lessons, and a draft in it must not create
	// its lesson on unmount. Resolve membership against the still-current
	// outline (the delete's reload hasn't applied yet).
	const open = target.value
	const inChapter =
		open?.chapter === chapter ||
		isLessonInChapter(outline.data, chapter, selected.value?.name)
	if (!inChapter) return
	lessonFormRef.value?.markDeleted?.()
	target.value = null
}

function onSelectLesson({ chapterNumber, lessonNumber }) {
	target.value = { kind: 'number', number: `${chapterNumber}-${lessonNumber}` }
	// On mobile the outline lives in a sheet; dismiss it once a lesson is picked.
	showChapters.value = false
}

const OUTLINE_METHOD =
	'lms.lms.doctype.course_chapter.course_chapter.get_course_outline'
const courseName = computed(() => props.course?.data?.name)
// Fires once the parent's course resolves; a switched course drops the old
// outline so the default can't resolve against it.
const outlineCall = useFrappeGetCall(
	() => (courseName.value ? OUTLINE_METHOD : null),
	() => ({ course: courseName.value, progress: false }),
	undefined,
	{ keepPreviousData: false, persist: true }
)
const outline = reactive({
	data: computed(() => outlineCall.data.value?.message),
	loading: outlineCall.isValidating,
})

// Every cached outline of this course, so CourseOutline's sidebar follows too.
const cache = useFrappeCache()
const outlineKey = () => [OUTLINE_METHOD, { course: courseName.value }]
const reloadOutline = () => cache.invalidate(outlineKey())

useCourseFlowChanges(props.course)
useFlowChanges({
	doctypes: ['Course Chapter', 'Course Lesson'],
	reload: reloadOutline,
})

// Our own URL writes come back through the route watcher; skip those, and
// take anything else as a new target.
const ownWrites = new Set()
const selectionKey = (query) =>
	JSON.stringify(SELECTION_PARAMS.map((key) => query[key] ?? null))

function writeSelectionToUrl(next) {
	if (!next) return
	const key = selectionKey(next)
	if (key === selectionKey(route.query)) return
	ownWrites.add(key)
	const query = Object.fromEntries(
		Object.entries(route.query).filter(
			([param]) => !SELECTION_PARAMS.includes(param)
		)
	)
	router.replace({
		query: { ...query, ...next },
		hash: route.hash || '#editor',
	})
}

watch(
	() => selectionKey(route.query),
	(key) => {
		if (!ownWrites.delete(key)) target.value = targetFromRoute()
	}
)

// Pin a position or the course default to its lesson once resolved, remember
// it, and write what is open back to the model and the URL.
watch(
	selected,
	(selection) => {
		selectedModel.value = selection
		const current = target.value
		if (selection?.name && selection.number) {
			if (current?.kind === 'number' || current?.kind === 'default') {
				target.value = { kind: 'lesson', name: selection.name }
			}
			storeLesson(props.course?.data?.name, selection.number)
		}
		writeSelectionToUrl(selectionQuery(target.value, selection))
	},
	{ immediate: true }
)

watch(
	() => props.course?.data?.name,
	(name, previous) => {
		// A target belongs to its course: re-read it from the route on a switch.
		if (previous && name !== previous) target.value = targetFromRoute()
	},
	{ immediate: true }
)

// ?lessonMode is a dead param: student view used to be a mode of this editor
// and is now the lesson route. Send an old `preview` link to that route once
// a lesson number is resolvable, and strip any other value so it can't linger
// in the query that writeSelectionToUrl copies forward. One-shot: a redirect
// unmounts us, and the strip must not re-fire on its own replace.
let legacyLessonModeHandled = false
watch(
	[
		() => route.query.lessonMode,
		() => selected.value?.number,
		() => props.course?.data?.name,
	],
	([lessonMode, selectedNumber, courseName]) => {
		if (legacyLessonModeHandled || !lessonMode) return
		if (lessonMode !== 'preview') {
			legacyLessonModeHandled = true
			const { lessonMode: _dropped, ...query } = route.query
			router.replace({ query, hash: route.hash || '#editor' })
			return
		}
		const number = route.query.editLesson || selectedNumber
		if (!courseName || !number) return
		const [chapterNumber, lessonNumber] = String(number).split('-')
		if (!chapterNumber || !lessonNumber) return
		legacyLessonModeHandled = true
		router.replace({
			name: 'Lesson',
			params: { courseName, chapterNumber, lessonNumber },
			query: { studentView: 1 },
		})
	},
	{ immediate: true }
)

const lessonFormRef = ref(null)

// A fresh form shows Flow's change: rendering into the open editor would
// leave its mounted blocks behind.
const lessonRevision = ref(0)
useFlowChanges({
	doctypes: ['Course Lesson'],
	name: () => selected.value?.name,
	isDirty: () => Boolean(lessonFormRef.value?.isDirty),
	reload: () => lessonRevision.value++,
})

function saveSelectedLesson() {
	lessonFormRef.value?.saveLesson?.()
}

const isDirty = computed(() => Boolean(lessonFormRef.value?.isDirty))

// The phone's lesson stepper. Derived from the outline, which is already
// loaded, rather than from the LessonForm child. Otherwise the buttons
// flicker out on every hop while the child remounts and refetches.
const flatLessonNumbers = computed(() =>
	(outline.data ?? []).flatMap((c) => c.lessons?.map((l) => l.number) ?? [])
)
const selectedIndex = computed(() =>
	selected.value?.number
		? flatLessonNumbers.value.indexOf(selected.value.number)
		: -1
)
const hasPrev = computed(() => selectedIndex.value > 0)
const hasNext = computed(
	() =>
		selectedIndex.value >= 0 &&
		selectedIndex.value < flatLessonNumbers.value.length - 1
)
const lessonTotal = computed(() => flatLessonNumbers.value.length)
const lessonIndex = computed(() =>
	selectedIndex.value >= 0 ? selectedIndex.value + 1 : 0
)

function selectByNumber(number) {
	const [chapterNumber, lessonNumber] = number.split('-')
	onSelectLesson({ chapterNumber, lessonNumber })
}
function goPrev() {
	if (hasPrev.value)
		selectByNumber(flatLessonNumbers.value[selectedIndex.value - 1])
}
function goNext() {
	if (hasNext.value)
		selectByNumber(flatLessonNumbers.value[selectedIndex.value + 1])
}
function openChapters() {
	showChapters.value = true
}

const settingsStore = useSettings()
// Nothing is recorded while watch tracking is off, so there is nothing to show.
const hasVideoStatistics = computed(
	() =>
		Boolean(lessonFormRef.value?.lessonHasVideo?.()) &&
		Boolean(Number(settingsStore.settings.data?.track_video_watch_time))
)
const showStats = ref(false)
const statsLessonName = computed(() => lessonFormRef.value?.lessonName?.())
const statsLessonTitle = computed(() => lessonFormRef.value?.lessonTitle?.())
function openVideoStats() {
	showStats.value = true
}

// A course without chapters has nothing to list, so the editor is one empty
// state full-width rather than that plus a bare chapters panel. The panel
// stays while the outline loads, so a course with chapters doesn't flash.
const outlineVisible = computed(() => !outline.data || outline.data.length > 0)

const {
	isOpen: chaptersOpen,
	fold: foldChaptersPanel,
	open: openChaptersPanel,
} = useFoldablePanel()
const panelAvailable = computed(() => !isCompact.value && outlineVisible.value)

// Opened from here rather than through the outline: on a phone the outline
// lives in the chapters sheet, which isn't mounted while it is closed. The
// form reports `source` with its chapter_created event.
function openChapterForm(source = 'course_editor') {
	setFormSource(source)
	openFormRoute(router, {
		name: 'ChapterForm',
		params: { courseName: props.course.data.name, chapterName: 'new' },
		hash: route.hash,
		query: { ...route.query },
	})
}
const openAddChapter = () => openChapterForm('course_editor')

const showScormUpload = ref(false)
function openScormUpload() {
	showChapters.value = false
	showScormUpload.value = true
}

defineExpose({
	saveSelectedLesson,
	isDirty,
	hasVideoStatistics,
	openVideoStats,
	outlineVisible,
	lessonIndex,
	lessonTotal,
	hasPrev,
	hasNext,
	goPrev,
	goNext,
	openChapters,
})
</script>
