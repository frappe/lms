<template>
	<div v-if="lessonData" :class="{ 'flex grow flex-col': isCompact }">
		<StudentViewBar
			v-if="isStudentView"
			v-model="studentMode"
			doctype="LMS Course"
			:name="courseName"
			@exit="router.push(editorRoute)"
			@change="reloadAsStudent()"
		/>
		<PageHeader :breadcrumbs="nav.breadcrumbs">
			<template #actions>
				<AILessonHeaderActions
					v-if="isAILesson && !isMobile"
					:lessonTotal="nav.lessonTotal"
					:hasPrev="nav.hasPrev"
					:hasNext="nav.hasNext"
					:canGoNext="nav.canGoNext"
					:isNextLocked="nav.isNextLocked"
					:outlineReady="nav.outlineReady"
					:prevTooltip="nav.prevTooltip"
					:nextTooltip="nav.nextTooltip"
					:courseRoute="nav.courseRoute"
					:canZen="canGoZen"
					:showChaptersButton="isCompact || !chaptersOpen"
					@prev="nav.goPrev()"
					@next="nav.goNext()"
					@zen="goFullScreen()"
					@chapters="isCompact ? (showChapters = true) : openChapters()"
				/>
				<CertificationLinks :courseName="courseName" />
			</template>
		</PageHeader>

		<MobilePager
			v-if="isMobile && nav.lessonTotal"
			:lessonIndex="nav.lessonIndex"
			:lessonTotal="nav.lessonTotal"
			:hasPrev="nav.hasPrev"
			:canGoNext="nav.canGoNext"
			:isNextLocked="nav.isNextLocked"
			:isAILesson="isAILesson"
			:endStepDue="endStepDue"
			@prev="nav.goPrev()"
			@next="nav.goNext()"
			@chapters="showChapters = true"
		/>

		<div class="flex">
			<div v-if="isPreviewLocked" class="min-w-0 flex-1 sm:border-e">
				<PreviewLocked
					:lesson="lessonData"
					:icon="nav.lessonIcon"
					:index="nav.lessonIndex"
					:total="nav.lessonTotal"
					:courseName="courseName"
					:isStudentView="isStudentView"
					:signedIn="Boolean(user.data)"
					@startAsStudent="studentMode = 'enrolled'"
				/>
			</div>
			<div v-else-if="lessonData.locked" class="min-w-0 flex-1 sm:border-e">
				<LockedLessonNotice
					:redirect="!!lessonData.redirect_to"
					:notFound="!!lessonData.not_found"
					@done="nav.goToCurrentLesson()"
				/>
			</div>
			<div
				v-else
				ref="lessonContainer"
				class="bg-surface-base min-w-0 flex-1"
				:class="{ 'overflow-y-auto': zenModeEnabled }"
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
						<LessonHeader
							v-if="!hidesTitle || zenModeEnabled"
							:lesson="lessonData"
							:icon="nav.lessonIcon"
							:index="nav.lessonIndex"
							:total="nav.lessonTotal"
							:courseName="courseName"
							:courseQuery="nav.previewQuery"
							:fillsPage="fillsPage"
							:hidesTitle="hidesTitle"
							:zenModeEnabled="zenModeEnabled"
							:progressLabel="progressLabel"
							:showTools="!zenModeEnabled && !isMobile && !isAILesson"
							:canZen="canGoZen"
							:showChaptersButton="!chaptersOpen && !isCompact"
							:canUseDiscussions="community.canUseDiscussions"
							:hasNextButton="nav.hasNextButton"
							:isNextLocked="nav.isNextLocked"
							@zen="goFullScreen()"
							@chapters="openChapters()"
							@discussions="community.showDiscussionsInZenMode()"
							@switch="nav.switchLesson"
						/>
						<LessonBody
							:lesson="lessonData"
							:showInstructorNotes="showInstructorNotes"
							:contentUnreadable="contentUnreadable"
							:fillsPage="fillsPage"
							:isAILesson="isAILesson"
							:endStepNotice="
								endStepDue && nav.isLastLesson ? endStepNotice : undefined
							"
							@select="toggleInlineMenu"
							@openEndSteps="openEndSteps()"
						/>
						<div
							v-if="!zenModeEnabled && !(isAILesson && nav.lessonTotal)"
							class="mt-10 flex items-center"
							data-testid="lesson-nav"
						>
							<LessonNavButtons
								:hasPrev="!!lessonData.prev"
								:hasNext="nav.hasNextButton"
								:nextLocked="nav.isNextLocked"
								:courseName="courseName"
								:courseQuery="nav.previewQuery"
								@switch="nav.switchLesson"
							/>
						</div>
					</div>
					<LessonTabs
						ref="discussionsContainer"
						v-model:currentTab="community.currentTab"
						v-model:notes="community.notes"
						:tabs="community.tabs"
						:lessonName="lessonData.name"
						:showDiscussions="community.showDiscussions"
						:narrowColumn="narrowColumn"
						@updateNotes="community.updateNotes"
					/>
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
					:courseTitle="lessonData.course_title"
					:progress="lessonProgress"
					:withProgress="Boolean(user.data)"
					:selectedLessonNumber="`${chapterNumber}-${lessonNumber}`"
					:completedLesson="completedLesson"
				/>
			</aside>
		</div>

		<ChaptersSheet
			v-if="isCompact"
			v-model:open="showChapters"
			:showButton="!isAILesson"
			:courseName="courseName"
			:courseTitle="lessonData.course_title"
			:progress="lessonProgress"
			:withProgress="Boolean(user.data)"
			:selectedLessonNumber="`${chapterNumber}-${lessonNumber}`"
			:completedLesson="completedLesson"
		/>
	</div>
	<LessonPageSkeleton v-else :chaptersOpen="chaptersOpen" />
	<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
	<InlineLessonMenu
		v-if="lessonData?.name && community.canCreateNotes"
		v-model="showInlineMenu"
		:lesson="lessonData.name"
		v-model:notes="community.notes"
		@updateNotes="community.updateNotes"
	/>
</template>
<script setup lang="ts">
import {
	computed,
	inject,
	nextTick,
	onBeforeUnmount,
	onMounted,
	reactive,
	ref,
	watch,
} from 'vue'
import type { RouteLocationRaw } from 'vue-router'
import { useRoute, useRouter } from 'vue-router'
import type { Socket } from 'socket.io-client'
import { usePageMeta } from 'frappe-ui'
import { sessionStore } from '@/stores/session'
import { useSidebar } from '@/stores/sidebar'
import { useScreenSize } from '@/utils/composables'
import { useLoadingAnnouncement } from '@/utils/a11y'
import { isLessonSelection } from '@/utils/lessonSelection'
import { useFoldablePanel } from '@/composables/useFoldablePanel'
import {
	provideStudentView,
	studentViewMode,
	studentViewQuery,
} from '@/composables/useStudentView'
import type {
	StudentViewMode,
	UserResource,
} from '@/composables/useStudentView'
import { useLessonPage } from '@/composables/lesson/useLessonPage'
import { useLessonProgress } from '@/composables/lesson/useLessonProgress'
import { useLessonNavigation } from '@/composables/lesson/useLessonNavigation'
import {
	hasInstructorNotesToRender,
	useLessonEditors,
} from '@/composables/lesson/useLessonEditors'
import { useLessonLayout } from '@/composables/lesson/useLessonLayout'
import { useLessonTabs } from '@/composables/lesson/useLessonTabs'
import { useLessonEndSteps } from '@/composables/lesson/useLessonEndSteps'
import { useZenMode } from '@/composables/lesson/useZenMode'
import type { LessonPayload, LessonProps } from '@/composables/lesson/types'
import type { SessionUser } from '@/types'
import CertificationLinks from '@/components/CertificationLinks.vue'
import LessonNavButtons from '@/components/LessonNavButtons.vue'
import LockedLessonNotice from '@/components/LockedLessonNotice.vue'
import StudentLessonSidebar from '@/components/StudentLessonSidebar.vue'
import StudentViewBar from '@/components/StudentViewBar.vue'
import LessonPageSkeleton from '@/components/Skeletons/LessonPageSkeleton.vue'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import InlineLessonMenu from '@/components/Notes/InlineLessonMenu.vue'
import AILessonHeaderActions from '@/components/LessonPage/AILessonHeaderActions.vue'
import ChaptersSheet from '@/components/LessonPage/ChaptersSheet.vue'
import LessonBody from '@/components/LessonPage/LessonBody.vue'
import LessonTabs from '@/components/LessonPage/LessonTabs.vue'
import LessonHeader from '@/components/LessonPage/LessonHeader.vue'
import MobilePager from '@/components/LessonPage/MobilePager.vue'
import PreviewLocked from '@/components/LessonPage/PreviewLocked.vue'

const props = defineProps<LessonProps>()

const router = useRouter()
const route = useRoute()
const realUser = inject<UserResource & SessionUser>('$user')!
// A component's own provide() is invisible to its own inject(), so read the
// handles provideStudentView returns rather than calling useStudentView().
const { isStudentView, mockedUser: user } = provideStudentView(realUser, () =>
	Boolean(studentViewMode(route.query.studentView))
)
const studentMode = computed<StudentViewMode>({
	get: () => studentViewMode(route.query.studentView) ?? 'enrolled',
	set: (mode) =>
		router.replace({ query: { ...route.query, ...studentViewQuery(mode) } }),
})

const { brand } = sessionStore()
const sidebarStore = useSidebar()
const { isMobile, isCompact } = useScreenSize()
const showChapters = ref(false)
const {
	isOpen: chaptersOpen,
	fold: foldChapters,
	open: openChapters,
} = useFoldablePanel()
const showInlineMenu = ref(false)
const lessonContainer = ref<HTMLElement | null>(null)

const { lessonAt, lessonData, outlineData, reloadOutline, reloadAsStudent } =
	useLessonPage(props)
const {
	lessonProgress,
	completedLesson,
	trackVideoWatchDuration,
	...progress
} = useLessonProgress(props, { lessonData, user, reloadOutline })

const { zenModeEnabled, goFullScreen } = useZenMode(lessonContainer, () =>
	community.syncWithZenMode()
)
const { isAILesson, fillsPage, hidesTitle, narrowColumn, zenFillStyle } =
	useLessonLayout(lessonData, zenModeEnabled)
const nav = reactive(
	useLessonNavigation(props, {
		lessonData,
		outlineData,
		beforeLeave: trackVideoWatchDuration,
		offersBlockNav: () => !zenModeEnabled.value && isAILesson.value,
	})
)
const { endStepDue, endStepNotice } = useLessonEndSteps(props, {
	outlineLessons: () => nav.outlineLessons,
	lessonProgress,
	user,
	socket: inject<Socket>('$socket')!,
})
const { contentUnreadable, ...editors } = useLessonEditors({
	lessonData,
	courseName: () => props.courseName,
	isStudentView,
	stepLabel: () =>
		nav.lessonTotal
			? __('Lesson {0} of {1}').format(nav.lessonIndex, nav.lessonTotal)
			: '',
})

const canEditLesson = computed(() => Boolean(lessonData.value?.can_edit))
// Student view answers as a learner, even on a course the author teaches.
const isAdmin = computed(() => !isStudentView.value && canEditLesson.value)
const canGoZen = computed(() =>
	Boolean(lessonData.value?.membership || canEditLesson.value)
)
const showInstructorNotes = computed(
	() =>
		hasInstructorNotesToRender(lessonData.value?.instructor_content) &&
		!window.read_only_mode &&
		isAdmin.value
)
// A learner who has not enrolled sees only the lessons in the preview.
const isPreviewLocked = computed(() => Boolean(lessonData.value?.no_preview))

const tabsApi = useLessonTabs({ lessonData, user, isAdmin, zenModeEnabled })
const { discussionsContainer } = tabsApi
const community = reactive(tabsApi)

// The way back to this lesson in the course editor.
const editorRoute = computed<RouteLocationRaw>(() => ({
	name: 'CourseDetail',
	params: { courseName: props.courseName },
	hash: '#editor',
	query: { editLesson: `${props.chapterNumber}-${props.lessonNumber}` },
}))
// Course editors see a lesson in the editor; the learner page is student view.
watch(
	canEditLesson,
	(canEdit) => {
		if (canEdit && !isStudentView.value) router.replace(editorRoute.value)
	},
	{ immediate: true }
)

const progressLabel = computed(() =>
	__('{0}% completed').format(
		Math.ceil(lessonData.value?.membership?.progress ?? 0)
	)
)
const loadingAnnouncement = useLoadingAnnouncement(
	() => !lessonData.value,
	() =>
		lessonData.value?.title
			? __('{0} loaded').format(lessonData.value.title)
			: ''
)

const openEndSteps = (): void => {
	if (isCompact.value) showChapters.value = true
	else openChapters()
}

const toggleInlineMenu = async (): Promise<void> => {
	showInlineMenu.value = false
	await nextTick()
	if (isLessonSelection(window.getSelection())) showInlineMenu.value = true
}

const setupLesson = (data: LessonPayload): void => {
	editors.destroy()
	if (Object.keys(data).length === 0) {
		nav.goToCourse()
		return
	}
	if (data.locked) return
	if (data.is_scorm_package)
		router.push({
			name: 'SCORMChapter',
			params: { courseName: props.courseName, chapterName: data.chapter_name },
		})
	lessonProgress.value = data.membership?.progress ?? 0
	editors.render(data)?.then(community.checkIfDiscussionsAllowed)
}

watch(lessonData, async (data) => {
	setupLesson(data)
	await progress.startLesson()
	community.updateNotes()
})

watch(
	[() => route.params.chapterNumber, () => route.params.lessonNumber],
	async ([chapter, lesson]) => {
		if (!chapter && !lesson) return
		progress.reset()
		await nextTick()
		editors.destroy()
		community.allowDiscussions = false
		lessonAt.value = { chapter, lesson }
		community.checkIfDiscussionsAllowed()
	}
)

let collapsedByLesson = false
onMounted(() => {
	// Authors are sent on to the editor; the learner page collapses the sidebar for reading space.
	sidebarStore.isSidebarCollapsed = true
	collapsedByLesson = true
})
onBeforeUnmount(() => {
	if (collapsedByLesson) sidebarStore.isSidebarCollapsed = false
})

usePageMeta(() => ({ title: lessonData.value?.title, icon: brand.favicon }))
</script>
<style>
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
