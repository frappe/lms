<template>
	<div v-if="lesson.data" :class="{ 'flex grow flex-col': isCompact }">
		<StudentViewBar
			v-if="isStudentView"
			v-model="studentMode"
			doctype="LMS Course"
			:name="courseName"
			@exit="router.push(editorRoute)"
			@change="reloadAsStudent()"
		/>
		<PageHeader :breadcrumbs="breadcrumbs">
			<template #actions>
				<template v-if="isAILesson && !isMobile">
					<!-- A lesson with Lumi or a role-play fills the page, so moving between lessons
					     sits up here instead of under it. -->
					<div v-if="lessonTotal" class="flex items-center gap-2">
						<Tooltip :text="prevTooltip">
							<span class="inline-flex" tabindex="-1">
								<Button variant="subtle" :disabled="!hasPrev" @click="goPrev()">
									<template #prefix>
										<span
											class="lucide-chevron-left size-4 rtl:rotate-180"
											aria-hidden="true"
										/>
									</template>
									{{ __('Previous') }}
								</Button>
							</span>
						</Tooltip>
						<Button
							v-if="outlineReady && !hasNext"
							variant="subtle"
							:route="courseRoute"
							data-testid="header-back-to-course"
						>
							{{ __('Back to course') }}
						</Button>
						<Tooltip v-else :text="nextTooltip">
							<span class="inline-flex" tabindex="-1">
								<Button
									variant="subtle"
									:aria-label="
										isNextLocked
											? __('Complete this lesson to move to the next')
											: undefined
									"
									:disabled="!canGoNext || !hasNext"
									@click="goNext()"
								>
									{{ __('Next') }}
									<template #suffix>
										<span
											v-if="isNextLocked"
											class="lucide-lock size-4"
											aria-hidden="true"
										/>
										<span
											v-else
											class="lucide-chevron-right size-4 rtl:rotate-180"
											aria-hidden="true"
										/>
									</template>
								</Button>
							</span>
						</Tooltip>
					</div>
					<Button v-if="canGoZen()" @click="goFullScreen()">
						<template #prefix>
							<span class="lucide-maximize-2 size-4" aria-hidden="true" />
						</template>
						{{ __('Zen mode') }}
					</Button>
					<!-- On a narrow screen the chapters open as a sheet, so no floating button sits
					     over the chat's message box. -->
					<Button
						v-if="isCompact || !chaptersOpen"
						variant="subtle"
						@click="isCompact ? (showChapters = true) : openChapters()"
					>
						<template #prefix>
							<span class="lucide-panel-right-open size-4" />
						</template>
						{{ __('Chapters') }}
					</Button>
				</template>
				<CertificationLinks :courseName="courseName" />
			</template>
		</PageHeader>

		<div
			v-if="isMobile && lessonTotal"
			class="flex items-center gap-2 border-b bg-surface-base px-5 py-2.5"
		>
			<Button
				variant="subtle"
				class="!size-9"
				:label="__('Previous lesson')"
				:disabled="!hasPrev"
				@click="goPrev()"
			>
				<template #icon>
					<span class="lucide-chevron-left size-4 rtl:rotate-180" />
				</template>
			</Button>
			<!-- An AI lesson fills the screen, so its chapters open from here, not a floating button. -->
			<button
				v-if="isAILesson"
				type="button"
				class="mx-auto flex min-w-0 items-center gap-1.5 rounded-5 px-2 py-1 text-p-xs font-medium tabular-nums text-ink-gray-6 hover:bg-surface-gray-2"
				:aria-label="
					__('Chapters, lesson {0} of {1}').format(lessonIndex, lessonTotal)
				"
				@click="showChapters = true"
			>
				<span class="lucide-layers size-3.5" aria-hidden="true" />
				{{ lessonIndex }} / {{ lessonTotal }}
				<span
					v-if="endStepDue"
					class="size-2 rounded-full bg-surface-amber-7"
					aria-hidden="true"
				/>
			</button>
			<div
				v-else
				class="min-w-0 flex-1 text-center text-p-xs font-medium tabular-nums text-ink-gray-6"
			>
				{{ lessonIndex }} / {{ lessonTotal }}
			</div>
			<Button
				variant="subtle"
				class="!size-9"
				:label="
					isNextLocked
						? __('Complete this lesson to move to the next')
						: __('Next lesson')
				"
				:disabled="!canGoNext"
				@click="goNext()"
			>
				<template #icon>
					<span v-if="isNextLocked" class="lucide-lock size-4" />
					<span v-else class="lucide-chevron-right size-4 rtl:rotate-180" />
				</template>
			</Button>
		</div>

		<div class="flex">
			<div v-if="isPreviewLocked" class="min-w-0 flex-1 sm:border-e">
				<div class="mx-auto flex max-w-6xl flex-col gap-6 px-5 pt-5">
					<LessonTitle
						:title="lesson.data.title"
						:icon="lessonIcon"
						:index="lessonIndex"
						:total="lessonTotal"
					/>
					<div
						class="flex flex-col items-center gap-1 rounded-6 border border-outline-gray-2 px-5 py-10 text-center"
						data-testid="preview-locked"
					>
						<span
							class="lucide-lock-keyhole mb-2 size-5 text-ink-gray-6"
							aria-hidden="true"
						/>
						<span class="text-p-base-medium text-ink-gray-9">
							{{ __('This lesson is locked') }}
						</span>
						<span class="text-p-sm text-ink-gray-6">
							{{
								lesson.data.disable_self_learning
									? __('Contact the Administrator to enroll for this course.')
									: __('Enroll in the course to open it.')
							}}
						</span>
						<Button
							v-if="isStudentView"
							class="mt-3"
							variant="solid"
							@click="studentMode = 'enrolled'"
						>
							{{ __('Start learning') }}
						</Button>
						<Button
							v-else-if="user.data && !lesson.data.disable_self_learning"
							class="mt-3"
							variant="solid"
							:loading="enrollment.loading"
							@click="enrollStudent()"
						>
							{{ __('Start learning') }}
						</Button>
						<Button
							v-else-if="!user.data"
							class="mt-3"
							@click="redirectToLogin(getLmsRoute(`courses/${courseName}`))"
						>
							<template #prefix>
								<span class="lucide-log-in size-4" />
							</template>
							{{ __('Login') }}
						</Button>
					</div>
				</div>
			</div>
			<div v-else-if="lesson.data.locked" class="min-w-0 flex-1 sm:border-e">
				<LockedLessonNotice
					:redirect="!!lesson.data.redirect_to"
					:notFound="!!lesson.data.not_found"
					@done="goToCurrentLesson()"
				/>
			</div>
			<div
				v-else
				ref="lessonContainer"
				class="bg-surface-base min-w-0 flex-1"
				:class="{
					'overflow-y-auto': zenModeEnabled,
				}"
			>
				<div
					class="sm:border-e pt-5 pb-10 h-full"
					:class="{
						'w-full md:w-3/5 mx-auto border-none !pt-10':
							zenModeEnabled && !fillsPage,
						'w-full max-w-4xl mx-auto border-none': zenModeEnabled && fillsPage,
						'!pb-0 !pt-0': fillsPage,
					}"
					:style="zenFillStyle"
				>
					<!-- A scenario or the Finish of an AI course reads in one narrow column, as a skill's
					     step did; a check is as wide as any lesson, Lumi and role-play fill the page,
					     at any width: capped, on a wide screen they sat in a box inset from the edges. -->
					<div
						class="mx-auto px-5"
						:class="
							narrowColumn ? 'max-w-2xl pt-3' : fillsPage ? '' : 'max-w-6xl'
						"
					>
						<!-- A lesson with Lumi or a role-play names itself in its own strip, as skills did. -->
						<div
							v-if="!hidesTitle || zenModeEnabled"
							class="flex justify-between"
							:class="
								fillsPage
									? 'h-[3.25rem] items-center gap-3 px-1'
									: 'flex-col space-y-3 md:space-y-0 @2xl:flex-row md:items-end'
							"
						>
							<!-- In Zen mode a lesson with Lumi or a role-play keeps one slim bar over its strip. -->
							<span
								v-if="fillsPage"
								class="min-w-0 truncate text-sm text-ink-gray-6"
								data-testid="zen-course-title"
							>
								{{ lesson.data.course_title }}
							</span>
							<div v-if="!hidesTitle" class="flex min-w-0 flex-col">
								<LessonTitle
									:title="lesson.data.title"
									:icon="lessonIcon"
									:index="lessonIndex"
									:total="lessonTotal"
								/>

								<div
									v-if="zenModeEnabled"
									tabindex="0"
									class="relative flex items-center gap-x-2 text-sm text-ink-gray-7 group w-fit mt-2"
								>
									<span>
										{{ lesson.data.chapter_title }} -
										{{ lesson.data.course_title }}
									</span>
									<span class="lucide-info size-3" aria-hidden="true" />
									<span class="sr-only">{{ progressLabel }}</span>
									<div
										class="hidden group-hover:block group-focus-within:block [@media(hover:none)]:block [@media(hover:none)]:static [@media(hover:none)]:mt-0 rounded-4 bg-surface-gray-10 px-2 py-1 text-xs text-ink-base shadow-xl absolute start-0 top-full mt-2"
										aria-hidden="true"
									>
										{{ progressLabel }}
									</div>
								</div>
							</div>

							<!-- An AI course's lessons have Zen mode in the page header, as skills had. -->
							<div
								v-if="!zenModeEnabled && !isMobile && !isAILesson"
								class="flex items-center gap-x-2 mt-2 md:mt-0"
							>
								<Tooltip v-if="canGoZen()" :text="__('Zen Mode')">
									<Button @click="goFullScreen()" :label="__('Zen Mode')">
										<template #icon>
											<span class="lucide-focus size-4" />
										</template>
									</Button>
								</Tooltip>
								<Button
									v-if="!chaptersOpen && !isCompact"
									variant="subtle"
									data-testid="show-chapters"
									@click="openChapters()"
								>
									<template #prefix>
										<span class="lucide-panel-right-open size-4" />
									</template>
									{{ __('Chapters') }}
								</Button>
							</div>

							<div
								v-if="zenModeEnabled"
								class="flex shrink-0 items-center gap-x-2"
								:class="fillsPage ? 'ms-auto' : 'mt-2 md:mt-0'"
							>
								<Button
									v-if="canUseDiscussions"
									@click="showDiscussionsInZenMode()"
									:label="__('Toggle discussions')"
								>
									<template #icon>
										<span class="lucide-message-circle-question size-4" />
									</template>
								</Button>
								<LessonNavButtons
									:hasPrev="!!lesson.data.prev"
									:hasNext="hasNextButton"
									:nextLocked="isNextLocked"
									:courseName="courseName"
									:courseQuery="previewQuery"
									@switch="switchLesson"
								/>
							</div>
						</div>

						<div
							v-if="
								hasInstructorNotesToRender(lesson.data.instructor_content) &&
								allowInstructorContent()
							"
							class="bg-surface-gray-2 p-3 rounded-5 mt-6"
						>
							<h2 class="text-ink-gray-6 font-medium">
								{{ __('Instructor Notes') }}
							</h2>
							<div
								id="instructor-content"
								class="ProseMirror prose prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm max-w-none !whitespace-normal"
							></div>
						</div>
						<div
							v-else-if="lesson.data.instructor_notes"
							class="ProseMirror prose prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm max-w-none !whitespace-normal mt-8"
						>
							<LessonContent
								:key="lesson.data.name"
								:content="lesson.data.instructor_notes"
							/>
						</div>
						<div
							v-if="contentUnreadable"
							class="flex items-center gap-3 rounded-6 bg-surface-amber-2 p-3 mt-8"
						>
							<div
								class="grid size-7 shrink-0 place-items-center text-ink-amber-5"
							>
								<span class="lucide-circle-alert size-4" aria-hidden="true" />
							</div>
							<div class="flex min-w-0 flex-1 flex-col">
								<span class="text-p-sm-medium text-ink-gray-8">
									{{ __('This lesson could not be displayed') }}
								</span>
								<span class="text-p-sm text-ink-gray-6">
									{{
										__(
											'Its content is stored in a form we cannot read. Reload the page, and tell your instructor if it keeps happening.'
										)
									}}
								</span>
							</div>
						</div>
						<div
							v-else-if="lesson.data.content"
							@mouseup="toggleInlineMenu"
							class="ProseMirror prose prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm max-w-none !whitespace-normal mt-8"
							:class="{
								'lumi-lesson': fillsPage,
								'ai-lesson': isAILesson,
							}"
						>
							<div id="editor"></div>
						</div>
						<div
							v-else
							class="ProseMirror prose prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm max-w-none !whitespace-normal mt-8"
						>
							<LessonContent
								v-if="lesson.data?.body"
								:key="lesson.data.name"
								:content="lesson.data.body"
								:youtube="lesson.data.youtube"
								:quizId="lesson.data.quiz_id"
							/>
						</div>
						<button
							v-if="endStepDue && isLastLesson"
							type="button"
							class="mt-6 flex w-full items-center gap-2.5 rounded-6 bg-surface-amber-1 px-3 py-2.5 text-start text-p-sm text-ink-gray-8 hover:bg-surface-amber-2"
							data-testid="end-step-notice"
							@click="openEndSteps()"
						>
							<span
								class="size-2 shrink-0 rounded-full bg-surface-amber-7"
								aria-hidden="true"
							/>
							<span class="flex-1">{{ endStepNotice }}</span>
							<span
								class="lucide-arrow-right size-4 shrink-0 text-ink-gray-6 rtl:rotate-180"
								aria-hidden="true"
							/>
						</button>
						<div
							v-if="!zenModeEnabled && !(isAILesson && lessonTotal)"
							class="mt-10 flex items-center"
							data-testid="lesson-nav"
						>
							<LessonNavButtons
								:hasPrev="!!lesson.data.prev"
								:hasNext="hasNextButton"
								:nextLocked="isNextLocked"
								:courseName="courseName"
								:courseQuery="previewQuery"
								@switch="switchLesson"
							/>
						</div>
					</div>
					<div
						v-if="lesson.data && tabs.length"
						class="mt-10 pb-20 pt-5 border-t px-5"
						:class="{ 'narrow-column': narrowColumn }"
						ref="discussionsContainer"
					>
						<TabButtons
							v-if="tabs.length > 1"
							:options="tabs"
							v-model="currentTab"
							class="w-fit mb-10"
						/>
						<Notes
							v-if="currentTab === 'Notes'"
							:lesson="lesson.data?.name"
							v-model:notes="notes"
							@updateNotes="updateNotes"
						/>
						<Discussions
							v-else-if="showDiscussions"
							:title="__('Questions')"
							:doctype="'Course Lesson'"
							:docname="lesson.data.name"
							:key="lesson.data.name"
							:emptyStateText="
								__('Ask a question to get help from the community.')
							"
						/>
					</div>
				</div>
			</div>
			<!-- Slides like the app sidebar; folded, it is inert. -->
			<aside
				v-if="!isCompact"
				class="sticky top-[var(--sticky-stack-h)] hidden h-[calc(100dvh-var(--sticky-stack-h))] shrink-0 self-start overflow-hidden transition-[width] duration-200 ease-flow @2xl:block"
				:class="chaptersOpen ? 'w-[30%]' : 'w-0'"
				:inert="!chaptersOpen || undefined"
				data-testid="chapters-panel"
			>
				<StudentLessonSidebar
					class="min-w-72"
					collapsible
					@hide="foldChapters()"
					:courseName="courseName"
					:courseTitle="lesson.data.course_title"
					:progress="lessonProgress"
					:withProgress="Boolean(user.data)"
					:selectedLessonNumber="`${chapterNumber}-${lessonNumber}`"
					:completedLesson="completedLesson"
				/>
			</aside>
		</div>

		<div
			v-if="isCompact && !isAILesson"
			class="pointer-events-none sticky bottom-4 z-10 mt-auto flex justify-end px-4 pt-4"
		>
			<Button
				variant="outline"
				class="pointer-events-auto !h-11 !rounded-full !px-4 !shadow-lg"
				@click="showChapters = true"
			>
				<template #prefix>
					<span class="lucide-layers size-4" />
				</template>
				{{ __('Chapters') }}
			</Button>
		</div>

		<BottomSheet v-if="isCompact" v-model="showChapters">
			<template #header>
				<div class="min-w-0 truncate text-p-lg-semibold text-ink-gray-9">
					{{ lesson.data.course_title }}
				</div>
			</template>
			<StudentLessonSidebar
				:courseName="courseName"
				:progress="lessonProgress"
				:withProgress="Boolean(user.data)"
				:selectedLessonNumber="`${chapterNumber}-${lessonNumber}`"
				:completedLesson="completedLesson"
				:hideHeader="true"
				@select-lesson="showChapters = false"
			/>
		</BottomSheet>
	</div>
	<LessonPageSkeleton v-else :chaptersOpen="chaptersOpen" />
	<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
	<InlineLessonMenu
		v-if="lesson.data?.name && canCreateNotes"
		v-model="showInlineMenu"
		:lesson="lesson.data?.name"
		v-model:notes="notes"
		@updateNotes="updateNotes"
	/>
</template>
<script setup lang="ts">
import { completesByItsWork } from '@/utils/lessonKind'
import {
	Button,
	call,
	createListResource,
	createResource,
	TabButtons,
	Tooltip,
	usePageMeta,
	toast,
} from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'
import {
	computed,
	watch,
	watchEffect,
	inject,
	ref,
	onMounted,
	onBeforeUnmount,
	nextTick,
} from 'vue'
import { useRouter, useRoute } from 'vue-router'
import type { RouteLocationRaw } from 'vue-router'
import {
	getEditorTools,
	enablePlyr,
	highlightText,
	sanitizeEditorJs,
} from '@/utils'
import { sessionStore } from '@/stores/session'
import { useSidebar } from '@/stores/sidebar'
import { useSettings } from '@/stores/settings'
import { useScreenSize } from '@/utils/composables'
import {
	resolveDwellSeconds,
	isVideoComplete,
	shouldStartDwellTimer,
	shouldAttachVideoFallback,
} from '@/utils/lessonProgress'
import EditorJS from '@editorjs/editorjs'
import LessonContent from '@/components/LessonContent.vue'
import ProgressBar from '@/components/ProgressBar.vue'
import Discussions from '@/components/Discussions.vue'
import CertificationLinks from '@/components/CertificationLinks.vue'
import CourseOutline from '@/components/CourseOutline.vue'
import { useFoldablePanel } from '@/composables/useFoldablePanel'
import { useFlowChanges } from '@/composables/useFlowChanges'
import LockedLessonNotice from '@/components/LockedLessonNotice.vue'
import LessonNavButtons from '@/components/LessonNavButtons.vue'
import { lessonNav } from '@/utils/lessonNav'
import LessonTitle from '@/components/LessonTitle.vue'
import StudentLessonSidebar from '@/components/StudentLessonSidebar.vue'
import { useCourseEndSteps } from '@/composables/useCourseEndSteps'
import StudentViewBar from '@/components/StudentViewBar.vue'
import BottomSheet from '@/components/BottomSheet.vue'
import LessonPageSkeleton from '@/components/Skeletons/LessonPageSkeleton.vue'
import { useLoadingAnnouncement } from '@/utils/a11y'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import Notes from '@/components/Notes/Notes.vue'
import InlineLessonMenu from '@/components/Notes/InlineLessonMenu.vue'
import { parseStoredEditorJs } from '@/utils/lessonForm'
import { isLessonSelection } from '@/utils/lessonSelection'
import { keepSelectAllInField } from '@/utils/selectAllInField'
import { textDirection } from '@/utils/textDirection'
import { getLmsRoute } from '@/utils/basePath'
import { redirectToLogin } from '@/utils/login'
import {
	canReadDiscussions,
	hasDoctypePermission,
} from '@/utils/doctypePermissions'
import {
	provideStudentView,
	studentViewMode,
	studentViewQuery,
	type StudentViewMode,
} from '@/composables/useStudentView'
import type { UserResource } from '@/composables/useStudentView'
import type { Note, Notes as NotesResource, SessionUser } from '@/types'
import { isInstructorOf } from '@/utils/instructors'
import { allowSkipUpTo } from '@/utils/videoSkipGuard'
import {
	enableBunnyPlayers,
	isBunnyStreamSource,
} from '@/utils/bunnyStreamPlayer'
import {
	holdLessonCompletion,
	onLessonProgressMarked,
	releaseLessonCompletion,
} from '@/utils/markLessonProgress'
import type { MarkedLesson } from '@/utils/markLessonProgress'

interface LessonProgressEvent {
	course: string
	lesson: string
	progress: number
}

interface LessonSocket {
	on: (event: string, handler: (data: LessonProgressEvent) => void) => void
	off: (event: string, handler: (data: LessonProgressEvent) => void) => void
}

interface LessonPayload {
	locked?: boolean
	is_scorm_package?: boolean
	chapter_name?: string
	membership?: { progress?: number } | null
	content?: string | null
	instructor_content?: string | null
}

interface OutlineChapter {
	lessons?: {
		number: string
		title?: string
		locked?: boolean
		icon?: string | null
	}[]
}

interface PlayerEvent {
	detail?: { code?: number; message?: string }
}

// The subset of Plyr (and its YouTube/Vimeo `embed`) this page drives. The
// Bunny Stream adapter has the same shape.
interface LessonPlayer {
	source: string
	currentTime: number
	duration: number
	embed: { seekTo: (seconds: number, allowSeekAhead: boolean) => void }
	on: (event: string, handler: (event: PlayerEvent) => void) => void
	play: () => void
	pause: () => void
	_lmsEndedAttached?: boolean
}

interface WatchedVideo {
	source: string
	watch_time: number
}

type TrackedVideo = HTMLVideoElement & {
	_lmsErrorAttached?: boolean
	_lmsEndedAttached?: boolean
}

type LessonTab = { label: string; value: string }
type Crumb = { label: string; route: RouteLocationRaw }

const router = useRouter()
const route = useRoute()
const realUser = inject<UserResource & SessionUser>('$user')!
// A component's own provide() is invisible to its own inject(), so read the
// handles provideStudentView returns rather than calling useStudentView().
const { isStudentView, mockedUser } = provideStudentView(realUser, () =>
	Boolean(studentViewMode(route.query.studentView))
)

const studentMode = computed<StudentViewMode>({
	get: () => studentViewMode(route.query.studentView) ?? 'enrolled',
	set: (mode) =>
		router.replace({ query: { ...route.query, ...studentViewQuery(mode) } }),
})
// Shadows every user.data read below and in every child, so the page renders
// exactly what a student sees.
const user = mockedUser
const socket = inject<LessonSocket>('$socket')!
const allowDiscussions = ref(false)
// The learners of this course and the people who run it, as can_access_topic
// allows: previewing a lesson is not joining its community. Shared by the
// Community tab and the zen-mode toggle.
// A lesson of an AI course is a conversation or an exercise in itself: it has no discussions.
const canUseDiscussions = computed(
	() =>
		!completesByItsWork(lesson.data?.icon) &&
		canReadDiscussions(user) &&
		Boolean(lesson.data?.membership || isAdmin.value)
)
const showDiscussions = computed(
	() => allowDiscussions.value && canUseDiscussions.value
)
// Notes belong to an enrolment: a learner previewing a lesson has none to keep.
// A lesson of an AI course fills the page with its conversation or exercise: no notes under it.
const canReadNotes = computed(
	() =>
		!completesByItsWork(lesson.data?.icon) &&
		Boolean(lesson.data?.membership) &&
		hasDoctypePermission(user, 'LMS Lesson Note')
)
const canCreateNotes = computed(
	() =>
		Boolean(lesson.data?.membership) &&
		hasDoctypePermission(user, 'LMS Lesson Note', 'create')
)
const editor = ref<EditorJS | null>(null)
const instructorEditor = ref<EditorJS | null>(null)
const lessonProgress = ref(0)
const lessonContainer = ref<HTMLElement | null>(null)
const zenModeEnabled = ref(false)
const hasQuiz = ref(false)
const discussionsContainer = ref<HTMLElement | null>(null)
const timer = ref(0)
const { brand } = sessionStore()
const sidebarStore = useSidebar()
const plyrSources = ref<LessonPlayer[]>([])
const showInlineMenu = ref(false)
const currentTab = ref<string | undefined>(undefined)
const completedLesson = ref<string | null>(null)
const settingsStore = useSettings()
const { isMobile, isCompact } = useScreenSize()
const showChapters = ref(false)
const {
	isOpen: chaptersOpen,
	fold: foldChapters,
	open: openChapters,
} = useFoldablePanel()
let timerInterval: ReturnType<typeof setInterval> | undefined

const props = defineProps<{
	courseName: string
	chapterNumber: string
	lessonNumber: string
}>()

let collapsedByLesson = false
const isCourseAdmin = () =>
	Boolean(user.data?.is_moderator || user.data?.is_instructor)

onMounted(() => {
	startTimer()
	// Keep the app sidebar open for admins/instructors so they can navigate
	// while reviewing; only collapse it for students to maximise reading space.
	if (!isCourseAdmin()) {
		sidebarStore.isSidebarCollapsed = true
		collapsedByLesson = true
	}
	document.addEventListener('fullscreenchange', attachFullscreenEvent)
	socket.on('update_lesson_progress', onLessonProgress)
	// The page follows results, not the sidebar: on a phone the sidebar's sheet is closed.
	stopFollowingResults = endSteps.followResults(
		socket,
		() => isAICourse.value && Boolean(user.data?.name)
	)
	stopListeningForMarkedLessons = onLessonProgressMarked(onLessonMarked)
})

let stopListeningForMarkedLessons: (() => void) | undefined
let stopFollowingResults: (() => void) | undefined

// A quiz or an assignment marks its lesson through markLessonProgress(), so
// this unlocks the next lesson even where realtime is unavailable.
const onLessonMarked = (marked: MarkedLesson): void => {
	if (marked.course !== props.courseName) return
	if (
		marked.completed &&
		marked.chapterNumber === props.chapterNumber &&
		marked.lessonNumber === props.lessonNumber
	)
		completedLesson.value = lesson.data?.name ?? null
	outline.reload()
}

const onLessonProgress = (data: LessonProgressEvent): void => {
	if (data.course !== props.courseName) return
	lessonProgress.value = data.progress
	// A quiz or an assignment completes its lesson by calling
	// mark_lesson_progress directly, never touching this page's progress
	// resource, so this event is the only signal that they unlocked the next
	// lesson. The server now addresses it to the completing member alone.
	// Skip the ones the progress resource already reloaded for.
	if (data.lesson !== completedLesson.value) outline.reload()
}

const attachFullscreenEvent = () => {
	if (document.fullscreenElement) {
		zenModeEnabled.value = true
		allowDiscussions.value = false
	} else {
		zenModeEnabled.value = false
		if (!hasQuiz.value) {
			allowDiscussions.value = true
		}
	}
}

onBeforeUnmount(() => {
	document.removeEventListener('fullscreenchange', attachFullscreenEvent)
	// Without this the handler outlives the page, and every revisit adds another
	// one — so a single progress event fires one outline reload per past visit.
	socket.off('update_lesson_progress', onLessonProgress)
	stopFollowingResults?.()
	stopListeningForMarkedLessons?.()
	if (collapsedByLesson) sidebarStore.isSidebarCollapsed = false
	releaseLessonCompletion()
	trackVideoWatchDuration()
})

const lesson = createResource({
	url: 'lms.lms.utils.get_lesson',
	makeParams(values?: { chapter: string; lesson: string }) {
		return {
			course: props.courseName,
			chapter: values ? values.chapter : props.chapterNumber,
			lesson: values ? values.lesson : props.lessonNumber,
			student_view: studentViewMode(route.query.studentView),
		}
	},
	auto: true,
})

const loadingAnnouncement = useLoadingAnnouncement(
	() => !lesson.data,
	() => (lesson.data?.title ? __('{0} loaded').format(lesson.data.title) : '')
)

// The stored body would not parse, so there is nothing to render and nothing
// the student can do about it. Say so rather than show a lesson with no body.
const contentUnreadable = ref(false)

// A single stored block is EditorJS's empty default, so notes only count from
// two up. Unreadable notes render nothing at all.
const hasInstructorNotesToRender = (
	instructorContent: string | null | undefined
): instructorContent is string =>
	(parseStoredEditorJs(instructorContent)?.blocks?.length ?? 0) > 1

const setupLesson = (data: LessonPayload): void => {
	// The lesson reloads in place too, say when Student view switches to Enrolled. Its old
	// editor goes first: left running, its blocks' apps keep patching nodes no longer on the
	// page, and a lesson with Lumi or a role-play shows a chat that no longer updates.
	destroyEditors()
	if (Object.keys(data).length === 0) {
		router.push({
			name: 'CourseDetail',
			params: { courseName: props.courseName },
		})
		return
	}
	if (data.locked) {
		return
	}
	if (data.is_scorm_package) {
		router.push({
			name: 'SCORMChapter',
			params: {
				courseName: props.courseName,
				chapterName: data.chapter_name,
			},
		})
	}
	lessonProgress.value = data.membership?.progress ?? 0
	contentUnreadable.value = false
	if (data.content) {
		editor.value = renderEditor('editor', data.content)
		contentUnreadable.value = !editor.value
	}
	if (hasInstructorNotesToRender(data.instructor_content))
		instructorEditor.value = renderEditor(
			'instructor-content',
			data.instructor_content
		)
	editor.value?.isReady.then(() => {
		checkIfDiscussionsAllowed()
	})
	checkQuiz()
}

const checkQuiz = () => {
	if (!editor.value && lesson.body) {
		const quizRegex = /\{\{ Quiz\(".*"\) \}\}/
		hasQuiz.value = quizRegex.test(lesson.body)
		if (!hasQuiz.value && !zenModeEnabled) {
			allowDiscussions.value = true
		} else {
			allowDiscussions.value = false
		}
	}
}

// Returns null when the stored payload will not parse. Throwing aborts
// setupLesson mid-way and takes the timer, video sources and notes with it.
const openLinksInNewTab = (holder: string): void => {
	const root = document.getElementById(holder)
	if (!root) return
	root.querySelectorAll('a').forEach((a) => {
		a.setAttribute('target', '_blank')
		a.setAttribute('rel', 'noopener noreferrer')
	})
}

const renderEditor = (holder: string, content: string): EditorJS | null => {
	const data = parseStoredEditorJs(content)
	if (!data) return null
	// A fresh child per editor, so a late destroy() of the previous one cannot
	// empty it. Attached after render: the holder is under v-if="lesson.data".
	const host = document.createElement('div')
	host.addEventListener('keydown', keepSelectAllInField, true)
	nextTick(() => document.getElementById(holder)?.replaceChildren(host))
	return new EditorJS({
		holder: host,
		tools: getEditorTools(
			false,
			{},
			{
				studentView: isStudentView.value,
				lesson: lesson.data?.name,
				course: props.courseName,
				// A getter: the outline that numbers the lesson loads after the editor.
				stepLabel: () =>
					lessonTotal.value
						? __('Lesson {0} of {1}').format(
								lessonIndex.value,
								lessonTotal.value
						  )
						: '',
			}
		),
		data: sanitizeEditorJs(data),
		readOnly: true,
		defaultBlock: 'embed',
		i18n: {
			direction: textDirection(),
		},
		onReady: () => openLinksInNewTab(holder),
	})
}

// Video-ended fires markProgress + trackVideoWatchDuration in parallel,
// and trackVideoWatchDuration's getPlyrSourceDetails calls markProgress
// again. Without an in-flight guard the two save_progress requests race
// and the second one fails with TimestampMismatchError on LMS Enrollment.
let progressSubmitting = false
const markProgress = () => {
	releaseLessonCompletion()
	if (progressSubmitting) return
	// Only enrolled students record progress; a moderator previewing has no
	// membership row so save_progress would no-op server-side but still
	// flip the in-memory `completedLesson` and show a green tick that
	// vanishes on refresh.
	if (
		!user.data ||
		!lesson.data ||
		!lesson.data.membership ||
		lesson.data.progress
	)
		return
	progressSubmitting = true
	// Taken before sending: the realtime event of this very save can land first
	// and raise lessonProgress before the response is compared with it.
	const progressBefore = lessonProgress.value
	progress.submit(
		{},
		{
			onSuccess(data: number) {
				progressSubmitting = false
				// save_progress declines without an error while a quiz or an
				// assignment still holds the lesson back, e.g. when the dwell timer
				// runs out first. Only a completion raises the course progress, and
				// counting a declined save as one would drop the event that later
				// reports the real one.
				if (data > progressBefore) completedLesson.value = lesson.data?.name
			},
			onError(err: unknown) {
				progressSubmitting = false
				console.error(err)
			},
		}
	)
}

const progress = createResource({
	url: 'lms.lms.doctype.course_lesson.course_lesson.save_progress',
	makeParams() {
		return {
			lesson: lesson.data.name,
			course: props.courseName,
		}
	},
	onSuccess(data: number) {
		lessonProgress.value = data
		// Reload here rather than waiting on the socket, so this page's own
		// completion unlocks the next lesson even where realtime is unavailable.
		outline.reload()
	},
})

const notes = createListResource({
	doctype: 'LMS Lesson Note',
	filters: {
		lesson: lesson.data?.name,
		member: user.data?.name,
	},
	fields: ['name', 'color', 'highlighted_text', 'note'],
	// Every highlight, not the default page of 20.
	pageLength: 10000,
	onSuccess(data: Note[]) {
		data.forEach((note) => {
			setTimeout(() => {
				highlightText(note)
			}, 500)
		})
	},
})

const breadcrumbs = computed(() => {
	const crumbs: Crumb[] = [{ label: __('Courses'), route: { name: 'Courses' } }]
	crumbs.push({
		label: lesson?.data?.course_title,
		route: {
			name: 'CourseDetail',
			params: { courseName: props.courseName },
			query: previewQuery.value,
		},
	})
	crumbs.push({
		label: lesson?.data?.title,
		route: {
			name: 'Lesson',
			params: {
				courseName: props.courseName,
				chapterNumber: props.chapterNumber,
				lessonNumber: props.lessonNumber,
			},
			query: previewQuery.value,
		},
	})
	return crumbs
})

const outline = createResource({
	url: 'lms.lms.utils.get_course_outline',
	cache: [
		'course_outline_student',
		props.courseName,
		'progress',
		studentViewMode(route.query.studentView),
	],
	makeParams() {
		return {
			course: props.courseName,
			progress: true,
			student_view: studentViewMode(route.query.studentView),
		}
	},
	auto: false,
})
outline.fetch()

// The server answers student view as a learner in that mode: switching modes,
// enrolling or resetting progress changes the locks and the lesson itself.
const reloadAsStudent = (): void => {
	lesson.reload()
	outline.reload()
}
watch(() => studentViewMode(route.query.studentView), reloadAsStudent)

useFlowChanges({
	doctypes: ['Course Lesson'],
	name: () => lesson.data?.name,
	reload: () => lesson.reload(),
})
useFlowChanges({
	doctypes: ['LMS Course', 'Course Chapter', 'Course Lesson'],
	reload: () => outline.reload(),
})

watch(
	() => props.courseName,
	() => outline.reload()
)

const lessonNumbers = computed<string[]>(() =>
	(outline.data ?? []).flatMap(
		(c: OutlineChapter) => c.lessons?.map((l) => l.number) ?? []
	)
)
const currentIndex = computed(() =>
	lessonNumbers.value.indexOf(`${props.chapterNumber}-${props.lessonNumber}`)
)
const lessonTotal = computed(() => lessonNumbers.value.length)

// A lesson of an AI course is laid out as a skill's step was: Zen mode in the page header, and a
// lesson with Lumi or a role-play fills the page under its own strip.
const isAILesson = computed(() => completesByItsWork(lesson.data?.icon))
const fillsPage = computed(() =>
	['icon-lumi', 'icon-roleplay'].includes(lesson.data?.icon)
)
// Finish says how it went in its own heading, as a skill's last step did.
const hidesTitle = computed(
	() => fillsPage.value || lesson.data?.icon === 'icon-finish'
)
// A scenario or the Finish reads in one narrow column, as a skill's step did. A check is a quiz,
// as wide as a quiz in any other lesson.
const narrowColumn = computed(
	() =>
		isAILesson.value &&
		!fillsPage.value &&
		lesson.data?.icon !== 'icon-check' &&
		!zenModeEnabled.value
)
// In Zen mode the bar over a lesson that fills the page is all that sits above it, so the
// lesson takes the rest of the screen and its message box stays in view.
const zenFillStyle = computed(() =>
	zenModeEnabled.value && fillsPage.value
		? { '--sticky-stack-h': '3.25rem' }
		: undefined
)
const progressLabel = computed(() =>
	__('{0}% completed').format(Math.ceil(lesson.data?.membership?.progress ?? 0))
)
const lessonIndex = computed(() =>
	currentIndex.value >= 0 ? currentIndex.value + 1 : 0
)
const hasPrev = computed(() => currentIndex.value > 0)
const hasNext = computed(
	() => currentIndex.value >= 0 && currentIndex.value < lessonTotal.value - 1
)
const outlineLessons = computed(() =>
	(outline.data ?? []).flatMap((c: OutlineChapter) => c.lessons ?? [])
)
// A preview-locked lesson carries no content, so its kind comes from the outline.
const lessonIcon = computed(
	() => lesson.data?.icon ?? outlineLessons.value[currentIndex.value]?.icon
)
const nextLessonLocked = computed(
	() => !!outlineLessons.value[currentIndex.value + 1]?.locked
)
const outlineReady = computed(() => Array.isArray(outline.data))
const isLastLesson = computed(
	() => outlineReady.value && lessonTotal.value > 0 && !hasNext.value
)
const courseRoute = computed(() => ({
	name: 'CourseDetail',
	params: { courseName: props.courseName },
	query: previewQuery.value,
}))

// An AI course closes with steps in the lesson sidebar; the last lesson points to one that waits.
const isAICourse = computed(() =>
	outlineLessons.value.some((row) => completesByItsWork(row.icon))
)
const endSteps = useCourseEndSteps(() => props.courseName)
watch(
	[isAICourse, lessonProgress, () => user.data?.name],
	([ai, , member]) => {
		if (ai && member) endSteps.load()
	},
	{ immediate: true }
)
const endStepDue = computed(
	() => isAICourse.value && endSteps.stepsDue.value > 0
)
// Names every step that waits on the learner, so taking one never reads as the last.
const endStepNotice = computed(() => {
	const passMark = endSteps.summary.value?.passing_score
	if (!endSteps.scoreShort.value)
		return __('One step left. Confirm you understand.')
	if (!endSteps.acknowledgementDue.value)
		return __('One step left. Score {0}% or more.').format(passMark)
	return __('Two steps left. Score {0}%, then confirm.').format(passMark)
})
const openEndSteps = (): void => {
	if (isCompact.value) showChapters.value = true
	else openChapters()
}
// The header arrows of an AI lesson name the lesson they lead to.
const prevTooltip = computed(() =>
	hasPrev.value
		? __('Previous: {0}').format(
				outlineLessons.value[currentIndex.value - 1]?.title || ''
		  )
		: __('This is the first lesson')
)
const nextTooltip = computed(() => {
	if (isNextLocked.value) return __('Complete this lesson to move to the next')
	return hasNext.value
		? __('Next: {0}').format(
				outlineLessons.value[currentIndex.value + 1]?.title || ''
		  )
		: __('This is the last lesson')
})
// Next used to be outline-independent (v-if="lesson.data.next"). Keep that
// behaviour until the outline resolves, and if it never does: an unresolved,
// errored or rate-limited outline would otherwise hide Next AND the Back to
// Course fallback, leaving no forward affordance at all — on ungated courses too.
const canGoNext = computed(() => {
	if (!outlineReady.value) return !!lesson.data?.next
	return hasNext.value && !nextLessonLocked.value
})
// Sequential courses keep a locked Next in place, disabled, instead of hiding it.
const isNextLocked = computed(
	() => outlineReady.value && hasNext.value && nextLessonLocked.value
)
const hasNextButton = computed(
	() => !!lesson.data?.next && (canGoNext.value || isNextLocked.value)
)

const goToLessonNumber = (
	number: string,
	{ replace = false }: { replace?: boolean } = {}
): void => {
	trackVideoWatchDuration()
	const [chapterNumber, lessonNumber] = number.split('-')
	const target = {
		name: 'Lesson',
		params: {
			courseName: props.courseName,
			chapterNumber,
			lessonNumber,
		},
		query: previewQuery.value,
	}
	if (replace) router.replace(target)
	else router.push(target)
}

const goToCurrentLesson = () => {
	if (lesson.data?.redirect_to)
		goToLessonNumber(lesson.data.redirect_to, { replace: true })
}

const goPrev = () => {
	if (hasPrev.value)
		goToLessonNumber(lessonNumbers.value[currentIndex.value - 1])
}

// An AI lesson's block is an app of its own: it asks for the next lesson, or a lesson by its
// number from the Finish summary, through window events.
const onBlockNext = () => goNext()
const onBlockOpen = (event: Event) => {
	const number = (event as CustomEvent<string>).detail
	if (number) goToLessonNumber(number)
}
onMounted(() => {
	window.addEventListener('lms:lesson-next', onBlockNext)
	window.addEventListener('lms:lesson-open', onBlockOpen)
})
onBeforeUnmount(() => {
	window.removeEventListener('lms:lesson-next', onBlockNext)
	window.removeEventListener('lms:lesson-open', onBlockOpen)
	lessonNav.offered = false
})

const goNext = () => {
	// The mobile pager is driven by the outline, so it needs the outline-derived
	// index too — canGoNext alone can be true before the outline resolves.
	if (canGoNext.value && hasNext.value)
		goToLessonNumber(lessonNumbers.value[currentIndex.value + 1])
}

const switchLesson = (direction: 'prev' | 'next'): void => {
	if (direction === 'next' && !canGoNext.value) return
	trackVideoWatchDuration()
	let target =
		direction === 'prev'
			? lesson.data.prev.split('.')
			: lesson.data.next.split('.')

	const [chapterNumber, lessonNumber] = target
	router.push({
		name: 'Lesson',
		params: {
			courseName: props.courseName,
			chapterNumber,
			lessonNumber,
		},
		query: previewQuery.value,
	})
}

watch(
	[() => route.params.chapterNumber, () => route.params.lessonNumber],
	async (
		[newChapterNumber, newLessonNumber],
		[oldChapterNumber, oldLessonNumber]
	) => {
		if (newChapterNumber || newLessonNumber) {
			plyrSources.value = []
			await nextTick()
			resetLessonState(newChapterNumber, newLessonNumber)
			updateNotes()
			checkIfDiscussionsAllowed()
			checkQuiz()
		}
	}
)

const resetLessonState = (
	newChapterNumber: string | string[],
	newLessonNumber: string | string[]
): void => {
	destroyEditors()
	allowDiscussions.value = false
	lesson.submit({
		chapter: newChapterNumber,
		lesson: newLessonNumber,
	})
	videoFallbackArmed = false
	releaseLessonCompletion()
	fallbackGeneration++
	clearInterval(timerInterval)
	timer.value = 0
}

const trackVideoWatchDuration = () => {
	if (!lesson.data?.membership) return
	let videoDetails = getVideoDetails()
	videoDetails = videoDetails.concat(getPlyrSourceDetails())
	call('lms.lms.api.track_video_watch_duration', {
		lesson: lesson.data.name,
		videos: videoDetails,
	})
}

const getVideoDetails = (): WatchedVideo[] => {
	const details: WatchedVideo[] = []
	const videos = document.querySelectorAll('video')
	if (videos.length > 0) {
		videos.forEach((video) => {
			if (isVideoComplete(video.currentTime, video.duration)) markProgress()
			details.push({
				// A `<source>` child leaves `src` empty.
				source: video.currentSrc || video.src,
				watch_time: video.currentTime,
			})
		})
	}
	return details
}

const getPlyrSourceDetails = (): WatchedVideo[] => {
	const details: WatchedVideo[] = []
	plyrSources.value.forEach((source) => {
		if (isVideoComplete(source.currentTime, source.duration)) markProgress()
		let src = cleanYouTubeUrl(source.source)
		details.push({
			source: src,
			watch_time: source.currentTime,
		})
	})
	return details
}

const cleanYouTubeUrl = (url: string): string => {
	if (!url) return url
	const urlObj = new URL(url)
	urlObj.searchParams.delete('t')
	return urlObj.toString()
}

watch(
	() => lesson.data,
	async (data: LessonPayload) => {
		// Settings drive which embeds render, dwell and enforcement; await
		// them so the first render and timer use the admin's values.
		if (settingsStore.settings?.promise) {
			try {
				await settingsStore.settings.promise
			} catch {}
		}
		setupLesson(data)
		startTimer()
		await getPlyrSource()
		updateNotes()
		const hasVideoListener =
			plyrSources.value.length > 0 || !!document.querySelector('video')
		const enforceVideo = Boolean(
			Number(settingsStore.settings?.data?.enforce_video_completion ?? 0)
		)
		// When the lesson has video AND enforcement is on, suppress dwell so
		// completion is gated on play-to-end. When enforcement is off, dwell
		// runs for every lesson type (including YouTube/Plyr), so admins can
		// set a short dwell to mark video lessons complete without a full
		// playthrough.
		// A quiz or assignment submit would otherwise complete the lesson before
		// the enforced video is watched; markProgress releases the hold.
		if (!shouldStartDwellTimer({ hasVideo: hasVideoListener, enforceVideo })) {
			clearInterval(timerInterval)
			holdLessonCompletion()
		} else {
			releaseLessonCompletion()
		}
		// After the hold, so a video resumed at its end can release it.
		updateVideoWatchDuration()
		if (
			shouldAttachVideoFallback({ hasVideo: hasVideoListener, enforceVideo })
		) {
			document.querySelectorAll<TrackedVideo>('video').forEach((video) => {
				if (video._lmsErrorAttached) return
				video._lmsErrorAttached = true
				const gen = fallbackGeneration
				video.addEventListener(
					'error',
					() => {
						if (gen !== fallbackGeneration) return
						fallbackToDwellTimer('html5-video-error')
					},
					{ once: true }
				)
			})
		}
	}
)

const getPlyrSource = async () => {
	await nextTick()
	if (plyrSources.value.length == 0) {
		plyrSources.value = [...(await enablePlyr()), ...enableBunnyPlayers()]
		const enforceVideo = Boolean(
			Number(settingsStore.settings?.data?.enforce_video_completion ?? 0)
		)
		if (
			shouldAttachVideoFallback({
				hasVideo: plyrSources.value.length > 0,
				enforceVideo,
			})
		) {
			plyrSources.value.forEach((player) => {
				let readyFired = false
				const gen = fallbackGeneration
				player.on('ready', () => {
					readyFired = true
				})
				player.on('error', (event) => {
					if (gen !== fallbackGeneration) return
					fallbackToDwellTimer(
						'plyr-error: ' + (event?.detail?.message || 'unknown')
					)
				})
				setTimeout(() => {
					if (!readyFired && gen === fallbackGeneration) {
						fallbackToDwellTimer('plyr-no-ready-15s')
					}
				}, 15000)
			})
		}
	}
}

const updateVideoWatchDuration = () => {
	if (lesson.data.videos && lesson.data.videos.length > 0) {
		lesson.data.videos.forEach((video: WatchedVideo) => {
			if (
				video.source.includes('youtube') ||
				video.source.includes('vimeo') ||
				isBunnyStreamSource(video.source)
			) {
				updatePlyrVideoTime(video)
			} else {
				updateVideoTime(video)
			}
		})
	}
	attachVideoEndedListeners()
}

const attachVideoEndedListeners = () => {
	const onVideoEnded = () => {
		markProgress()
		trackVideoWatchDuration()
	}

	document.querySelectorAll<TrackedVideo>('video').forEach((video) => {
		if (!video._lmsEndedAttached) {
			video.addEventListener('ended', onVideoEnded)
			video._lmsEndedAttached = true
		}
	})

	plyrSources.value.forEach((plyrSource) => {
		if (!plyrSource._lmsEndedAttached) {
			plyrSource.on('ended', onVideoEnded)
			plyrSource.on('statechange', (event) => {
				if (event.detail?.code === 0) onVideoEnded()
			})
			plyrSource._lmsEndedAttached = true
		}
	})
}

const updatePlyrVideoTime = (video: WatchedVideo): void => {
	plyrSources.value.forEach((plyrSource) => {
		let lastWatchedTime = 0
		let isSeeking = false

		plyrSource.on('ready', () => {
			if (plyrSource.source === video.source) {
				allowSkipUpTo(plyrSource, video.watch_time)
				plyrSource.embed.seekTo(video.watch_time, true)
				plyrSource.play()
				plyrSource.pause()
				completePlayerIfWatched(plyrSource, video.watch_time)
			}
		})
	})
}

// A video watched to the end on an earlier visit has nothing left to end, so
// resuming there counts as the ended event the enforced-video hold waits for.
const completeIfWatched = (watchTime: number, duration: number): void => {
	if (isVideoComplete(watchTime, duration)) markProgress()
}

// Bunny reports its duration only with timeupdate, so at ready it is still 0.
const completePlayerIfWatched = (
	player: LessonPlayer,
	watchTime: number
): void => {
	if (player.duration > 0) return completeIfWatched(watchTime, player.duration)
	let checked = false
	player.on('timeupdate', () => {
		if (checked || !(player.duration > 0)) return
		checked = true
		completeIfWatched(watchTime, player.duration)
	})
}

const updateVideoTime = (video: WatchedVideo): void => {
	const videos = document.querySelectorAll('video')
	if (videos.length > 0) {
		videos.forEach((vid) => {
			if (vid.src === video.source) {
				let watch_time = video.watch_time < vid.duration ? video.watch_time : 0
				allowSkipUpTo(vid, video.watch_time)
				if (vid.readyState >= 1) {
					vid.currentTime = watch_time
					completeIfWatched(video.watch_time, vid.duration)
				} else {
					vid.addEventListener('loadedmetadata', () => {
						vid.currentTime = watch_time
						completeIfWatched(video.watch_time, vid.duration)
					})
				}
			}
		})
	}
}

let videoFallbackArmed = false
let fallbackGeneration = 0
const fallbackToDwellTimer = (reason: string): void => {
	// The dwell fallback only matters for an enrolled learner tracking progress,
	// including an instructor enrolled through student view.
	if (!lesson.data?.membership) return
	if (videoFallbackArmed) return
	videoFallbackArmed = true
	releaseLessonCompletion()
	console.warn('[Lesson] video fallback engaged:', reason)
	toast.warning(
		__(
			'Video failed to load. This lesson will still be marked complete after you spend some time on it.'
		)
	)
	clearInterval(timerInterval)
	timer.value = 0
	startTimer()
}

const startTimer = () => {
	// A second lesson load before the first clears its timer would orphan it,
	// and the orphan ignores the video hold.
	clearInterval(timerInterval)
	if (!lesson.data?.membership) return
	if (completesByItsWork(lesson.data?.icon)) return
	const dwell = resolveDwellSeconds(
		settingsStore.settings?.data?.lesson_dwell_time
	)
	if (dwell === null) return
	timerInterval = setInterval(() => {
		timer.value++
		if (timer.value >= dwell) {
			clearInterval(timerInterval)
			markProgress()
		}
	}, 1000)
}

onBeforeUnmount(() => {
	clearInterval(timerInterval)
	destroyEditors()
})

// destroy() runs each block tool's destroy(), which unmounts the inline
// assessment apps. Waits for isReady: destroy() throws on a starting editor.
const destroyEditor = (instance: EditorJS | null): void => {
	instance?.isReady.then(() => instance.destroy()).catch(() => {})
}

const destroyEditors = (): void => {
	destroyEditor(editor.value)
	destroyEditor(instructorEditor.value)
	editor.value = null
	instructorEditor.value = null
}

const checkIfDiscussionsAllowed = () => {
	hasQuiz.value = false
	if (lesson.data?.content) {
		try {
			JSON.parse(lesson.data.content)?.blocks?.forEach(
				(block: { type: string }) => {
					if (block.type === 'quiz') {
						hasQuiz.value = true
					}
				}
			)
		} catch {
			// legacy markdown lessons
		}
	}

	if (!hasQuiz.value && !zenModeEnabled.value) {
		allowDiscussions.value = true
	} else {
		allowDiscussions.value = false
	}
}

// Student view answers as a learner, even on a course the author teaches.
const isAdmin = computed(() => {
	if (isStudentView.value) return false
	const isInstructor = isInstructorOf(
		lesson.data?.instructors,
		user.data?.username
	)
	return Boolean(user.data?.is_moderator) || isInstructor
})

// Student view is a mode, not a destination: every hop that stays on a lesson
// has to carry the flag, or Prev / Next / the sidebar silently drops the
// moderator back into their own identity mid-course.
// The way back to this lesson in the course editor.
const editorRoute = computed<RouteLocationRaw>(() => ({
	name: 'CourseDetail',
	params: { courseName: props.courseName },
	hash: '#editor',
	query: { editLesson: `${props.chapterNumber}-${props.lessonNumber}` },
}))

const previewQuery = computed(() =>
	studentViewQuery(studentViewMode(route.query.studentView))
)

// Reads the real user, not the student-view shadow, so the way back to the
// editor survives ?studentView=1.
const canEditLesson = computed(() => {
	const isInstructor = isInstructorOf(
		lesson.data?.instructors,
		realUser.data?.username
	)
	return Boolean(realUser.data?.is_moderator) || isInstructor
})

// A learner who has not enrolled sees only the lessons in the preview.
const isPreviewLocked = computed(() => Boolean(lesson.data?.no_preview))

// Course editors see a lesson in the editor; the learner page is student view.
watch(
	canEditLesson,
	(canEdit) => {
		if (canEdit && !isStudentView.value) router.replace(editorRoute.value)
	},
	{ immediate: true }
)

const allowInstructorContent = () => {
	if (window.read_only_mode) return false
	return isAdmin.value
}

const enrollment = createResource({
	url: 'frappe.client.insert',
	makeParams() {
		return {
			doc: {
				doctype: 'LMS Enrollment',
				course: props.courseName,
				member: user.data?.name,
			},
		}
	},
})

const enrollStudent = () => {
	if (enrollment.loading) return
	enrollment.submit(
		{},
		{
			onSuccess() {
				window.location.reload()
			},
			onError(err: FrappeResourceError) {
				toast.error(__(err.messages?.[0] || err.message))
				console.error(err)
			},
		}
	)
}

const toggleInlineMenu = async (): Promise<void> => {
	showInlineMenu.value = false
	await nextTick()
	if (isLessonSelection(window.getSelection())) {
		showInlineMenu.value = true
	}
}

const canGoZen = () => {
	if (
		user.data?.is_moderator ||
		user.data?.is_instructor ||
		user.data?.is_evaluator
	)
		return true
	if (lesson.data?.membership) return true
	return false
}

type VendorFullscreen = HTMLElement & {
	mozRequestFullScreen?: () => void
	webkitRequestFullscreen?: () => void
	msRequestFullscreen?: () => void
}

const goFullScreen = (): void => {
	const container = lessonContainer.value as VendorFullscreen | null
	if (!container) return
	if (container.requestFullscreen) {
		container.requestFullscreen()
	} else if (container.mozRequestFullScreen) {
		container.mozRequestFullScreen()
	} else if (container.webkitRequestFullscreen) {
		container.webkitRequestFullscreen()
	} else if (container.msRequestFullscreen) {
		container.msRequestFullscreen()
	}
}

const showDiscussionsInZenMode = () => {
	if (allowDiscussions.value) {
		allowDiscussions.value = false
	} else {
		allowDiscussions.value = true
		currentTab.value = 'Community'
		scrollDiscussionsIntoView()
	}
}

const scrollDiscussionsIntoView = () => {
	nextTick(() => {
		discussionsContainer.value?.scrollIntoView({
			behavior: 'smooth',
			block: 'center',
			inline: 'nearest',
		})
	})
}

const updateNotes = () => {
	if (!user.data || !canReadNotes.value) return
	notes.update({
		filters: {
			lesson: lesson.data?.name,
			member: user.data?.name,
		},
	})
	notes.reload()
}

// Built from the current lesson, not pushed on each change: a page opened
// straight on a quiz lesson never flips allowDiscussions, so pushed tabs never
// appeared, and tabs pushed on an earlier lesson stayed after moving on.
const tabs = computed<LessonTab[]>(() => [
	// Notes need an enrolment (see canReadNotes); admins don't keep them.
	...(!isAdmin.value && canReadNotes.value
		? [{ label: __('Notes'), value: 'Notes' }]
		: []),
	...(showDiscussions.value
		? [{ label: __('Community'), value: 'Community' }]
		: []),
])

watch(
	tabs,
	(options) => {
		if (!options.some((tab) => tab.value === currentTab.value)) {
			currentTab.value = options[0]?.value
		}
	},
	{ immediate: true }
)

usePageMeta(() => {
	return {
		title: lesson?.data?.title,
		icon: brand.favicon,
	}
})

// An AI lesson has no buttons under its content, so a quiz in it ends with its own.
watchEffect(() => {
	Object.assign(lessonNav, {
		offered: !zenModeEnabled.value && isAILesson.value && !!lessonTotal.value,
		hasPrev: !!lesson.data?.prev,
		hasNext: hasNextButton.value,
		nextLocked: isNextLocked.value,
		courseName: props.courseName,
		courseQuery: previewQuery.value,
		go: switchLesson,
		toCourse: () =>
			router.push({
				name: 'CourseDetail',
				params: { courseName: props.courseName },
				query: previewQuery.value,
			}),
	})
})
</script>
<style>
.avatar-group {
	display: inline-flex;
	align-items: center;
}

.avatar-group .avatar {
	transition: margin 0.1s ease-in-out;
}

.codex-editor__redactor {
	padding-bottom: 0px !important;
}

/* Media of any shape fits the viewport under the lesson headers. */
@media (min-width: 640px) {
	#editor :is(img, video, .plyr__video-wrapper) {
		max-height: calc(100dvh - 15rem);
		object-fit: contain;
	}
}

.codeBoxSelectItem:hover {
	opacity: 0.7;
}

.codeBoxSelectedItem {
	background-color: lightblue !important;
}

/* A lesson with Lumi starts right under the page header, as a skill did: no margin above
   the content, none around its block. */
.lumi-lesson {
	margin-top: 0 !important;
}
.lumi-lesson .not-prose {
	margin-block: 0 !important;
}
/* The check of an AI course: the lesson's title already names the quiz. */
.ai-lesson [data-quiz-heading] {
	display: none;
}
.ai-lesson [data-quiz-heading] + * {
	margin-top: 0 !important;
}
/* Notes under a narrow column line up with it: 42rem wide, its text 1.25rem in. */
.narrow-column {
	padding-inline: max(1.25rem, calc((100% - 42rem) / 2 + 1.25rem));
}
</style>
