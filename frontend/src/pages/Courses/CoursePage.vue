<template>
	<LoadError v-if="loadError" :error="loadError" @retry="retryLoad" />
	<CourseStudentView
		v-else-if="studentView"
		v-model="studentView"
		:course="course"
		:breadcrumbs="breadcrumbs"
		@exit="studentView = null"
	/>
	<TabbedDetailPage
		v-else
		:tabs="tabs"
		:breadcrumbs="breadcrumbs"
		:published="Boolean(course.data?.published)"
		:loading="!course.data"
		:doc="course"
		doc-prop="course"
	>
		<template #status>
			<template v-if="isAdmin">
				<Badge :theme="course.data?.published ? 'green' : 'amber'">
					{{ course.data?.published ? __('Published') : __('Draft') }}
				</Badge>
				<Badge v-if="isExampleCourse(courseName)" theme="gray">
					{{ __('Example') }}
				</Badge>
			</template>
			<Badge v-else-if="course.data?.published" theme="green">
				{{ __('Published') }}
			</Badge>
		</template>
		<template #actions="{ tab }">
			<!-- First, so an AI course's Publish stays at the end. -->
			<template v-if="tab?.key === 'editor' && editorSelected">
				<Tooltip
					v-if="isMobile && courseEditorRef?.hasVideoStatistics"
					:text="__('Video Statistics')"
				>
					<Button
						variant="ghost"
						:label="__('Video Statistics')"
						class="!size-9"
						@click="courseEditorRef?.openVideoStats()"
					>
						<template #icon>
							<span class="lucide-trending-up size-4" />
						</template>
					</Button>
				</Tooltip>
				<Tooltip v-if="studentViewRoute && isMobile" :text="__('Student View')">
					<Button
						variant="outline"
						class="!size-9"
						:label="__('Student View')"
						:route="studentViewRoute"
					>
						<template #icon>
							<span class="lucide-eye size-4" />
						</template>
					</Button>
				</Tooltip>
				<Button
					v-else-if="studentViewRoute"
					variant="outline"
					:route="studentViewRoute"
				>
					<template #prefix>
						<span class="lucide-eye size-4" />
					</template>
					{{ __('Student View') }}
				</Button>
			</template>
			<template v-if="builtWithAI">
				<!-- On the Content tab the open lesson's own Student View stands in for it. -->
				<HeaderButton
					v-if="!(tab?.key === 'editor' && editorSelected)"
					:label="__('Student view')"
					icon="lucide-eye"
					@click="openStudentView"
				/>
				<Button
					v-if="!course.data?.published && user?.data?.can_publish"
					variant="solid"
					:loading="publishing"
					@click="publishAI"
				>
					{{ __('Publish') }}
				</Button>
				<FormSaveButton
					v-if="isMobile && tab?.key === 'settings'"
					:form="form"
				/>
			</template>
			<template v-else-if="isFormTab(tab?.key)">
				<CourseHeaderActions
					:course="course"
					:actions="actions"
					:canPublish="Boolean(user?.data?.can_publish)"
					@studentView="openStudentView"
				/>
				<FormSaveButton v-if="isMobile" :form="form" />
			</template>
			<DashboardTabActions
				v-if="isMobile && hasDashboardActions(tab?.key)"
				@export="exportAnalytics"
				@enroll="openEnrollForm"
			/>
		</template>

		<template #solo>
			<CourseOverview v-if="course.data" :course="course" />
			<SkeletonLoader v-else variant="course-page" />
		</template>

		<template #loading="{ tab }">
			<div
				v-if="tab.key === 'editor'"
				class="flex min-h-0 flex-1"
				data-testid="tab-skeleton"
			>
				<SkeletonLoader variant="editor-content" class="min-w-0 flex-1" />
				<ListSkeleton
					icon
					:rows="8"
					class="hidden w-[30%] min-w-72 border-s p-3 @2xl:block"
				/>
			</div>
			<SkeletonLoader
				v-else
				:variant="TAB_SKELETONS[tab.key] || 'lines'"
				:class="{
					'flex-1': tab.key === 'settings',
					'p-5': !TAB_SKELETONS[tab.key],
				}"
				data-testid="tab-skeleton"
			/>
		</template>

		<template #tab-body-editor>
			<div
				v-if="isMobile && editorSelected"
				class="flex items-center gap-2 border-b bg-surface-base px-5 py-2.5"
			>
				<Button
					variant="subtle"
					class="!size-9"
					:label="__('Previous lesson')"
					:disabled="!courseEditorRef?.hasPrev"
					@click="courseEditorRef?.goPrev()"
				>
					<template #icon>
						<span class="lucide-chevron-left size-4 rtl:rotate-180" />
					</template>
				</Button>
				<div
					class="min-w-0 flex-1 text-center text-p-xs font-medium tabular-nums text-ink-gray-6"
				>
					<span v-if="courseEditorRef?.lessonTotal">
						{{ courseEditorRef?.lessonIndex }} /
						{{ courseEditorRef?.lessonTotal }}
					</span>
				</div>
				<Button
					variant="subtle"
					class="!size-9"
					:label="__('Next lesson')"
					:disabled="!courseEditorRef?.hasNext"
					@click="courseEditorRef?.goNext()"
				>
					<template #icon>
						<span class="lucide-chevron-right size-4 rtl:rotate-180" />
					</template>
				</Button>
			</div>
			<CourseEditor
				ref="courseEditorRef"
				:course="course"
				v-model:selected="editorSelected"
			/>
		</template>

		<template #tab-row-end="{ tab }">
			<div
				v-if="tab?.key === 'editor' && editorSelected && !isMobile"
				class="flex items-center gap-1"
			>
				<Tooltip
					v-if="courseEditorRef?.hasVideoStatistics"
					:text="__('Video Statistics')"
				>
					<Button
						variant="ghost"
						:label="__('Video Statistics')"
						@click="courseEditorRef?.openVideoStats()"
					>
						<template #icon>
							<span class="lucide-trending-up size-4" />
						</template>
					</Button>
				</Tooltip>
				<Tooltip :text="__('How to edit a lesson')">
					<Button
						variant="ghost"
						class="text-p-base-medium"
						:label="__('How to edit a lesson')"
						@click="showLessonHelp = true"
					>
						<template #icon>
							<span class="lucide-info size-4" />
						</template>
					</Button>
				</Tooltip>
			</div>
			<FormSaveButton v-if="isFormTab(tab?.key) && !isMobile" :form="form" />
			<DashboardTabActions
				v-if="!isMobile && hasDashboardActions(tab?.key)"
				@export="exportAnalytics"
				@enroll="openEnrollForm"
			/>
		</template>

		<template #overlay="{ tab }">
			<Button
				v-if="
					isCompact && tab?.key === 'editor' && courseEditorRef?.outlineVisible
				"
				variant="outline"
				size="md"
				class="absolute bottom-4 end-4 z-10 !h-11 !rounded-full !px-4 !shadow-lg"
				@click="courseEditorRef?.openChapters()"
			>
				<template #prefix>
					<span class="lucide-layers size-4" />
				</template>
				{{ __('Chapters') }}
			</Button>
		</template>
	</TabbedDetailPage>
	<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
	<LessonHelp v-model="showLessonHelp" />
	<ExportAnalyticsDialog
		v-if="exportMounted"
		v-model:open="showExport"
		kind="course"
		:name="courseName"
	/>
</template>
<script setup lang="ts">
import { useExamples } from '@/composables/useExamples'
import {
	computed,
	inject,
	markRaw,
	onBeforeUnmount,
	provide,
	reactive,
	ref,
	watch,
} from 'vue'
import type { ComputedRef } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { Router } from 'vue-router'
import { Badge, Button, toast, Tooltip, usePageMeta } from 'frappe-ui'
import { can, useFrappe, useFrappeQuery } from '@/data'
import LoadError from '@/components/LoadError.vue'
import { firstLoadError } from '@/utils/loadError'
import { courseDetailsQuery } from '@/data/queries/courses'
import { sessionStore } from '@/stores/session'
import {
	COURSE_BUSY,
	UNTITLED_COURSE,
	moveToRenamedCourse,
} from '@/utils/courseRename'
import { useScreenSize } from '@/utils/composables'
import TabbedDetailPage from '@/components/Layouts/pages/TabbedDetailPage.vue'
import {
	studentViewMode,
	studentViewQuery,
	type StudentViewMode,
} from '@/composables/useStudentView'
import type { DetailTab } from '@/components/Layouts/pages/TabbedDetailPage.vue'
import CourseOverview from '@/pages/Courses/CourseOverview.vue'
import SkeletonLoader from '@/components/SkeletonLoader.vue'
import ListSkeleton from '@/components/Skeletons/ListSkeleton.vue'
import CourseDashboard from '@/pages/Courses/CourseDashboard.vue'
import CourseEditor from '@/pages/Courses/CourseEditor.vue'
import CourseForm from '@/pages/Courses/CourseForm.vue'
import AICoursePlan from '@/components/Courses/AICoursePlan.vue'
import AICourseSettings from '@/components/Courses/AICourseSettings.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import LessonHelp from '@/components/LessonHelp.vue'
import ExportAnalyticsDialog from '@/components/Dashboard/ExportAnalyticsDialog.vue'
import DashboardTabActions from '@/components/Dashboard/DashboardTabActions.vue'
import CourseHeaderActions from '@/components/Courses/CourseHeaderActions.vue'
import FormSaveButton from '@/components/InlineEdit/FormSaveButton.vue'
import CourseStudentView from '@/components/Courses/CourseStudentView.vue'
import { openFormRoute } from '@/composables/useFormRoute'
import { takeFromServer } from '@/utils/courseForm'
import { provideDashboardState } from '@/composables/dashboard/useDashboard'
import { useCourseForm } from '@/composables/useCourseForm'
import { unsavedChangesOf } from '@/composables/useRecordForm'
import {
	confirmUnsavedChanges,
	useUnsavedChangesGuard,
} from '@/composables/useDirtyGuard'
import {
	COURSE_ACTIONS,
	useCourseActions,
} from '@/composables/useCourseActions'
import {
	saveShortcut,
	useKeyboardShortcuts,
} from '@/composables/useKeyboardShortcuts'
import type { CourseDetails, CourseRecord, SessionUser } from '@/types'
import { useLoadingAnnouncement } from '@/utils/a11y'
import { resourceErrorMessage } from '@/utils/resource'

type Brand = { name?: string; logo?: string; favicon?: string }

const { brand } = sessionStore() as { brand: Brand }
const router: Router = useRouter()
const route = useRoute()
const user = inject<SessionUser>('$user')!
const { isMobile, isCompact } = useScreenSize()

const dashboardState = provideDashboardState()

interface EditorSelection {
	chapterNumber: string
	lessonNumber: string
	number: string
	title?: string
}

const editorSelected = ref<EditorSelection | null>(null)
const showLessonHelp = ref(false)

// A lesson just created has no position until the outline reload places it.
const studentViewRoute = computed(() =>
	editorSelected.value?.number
		? {
				name: 'Lesson',
				params: {
					courseName: props.courseName,
					chapterNumber: editorSelected.value.chapterNumber,
					lessonNumber: editorSelected.value.lessonNumber,
				},
				query: { studentView: 1 },
		  }
		: null
)

type CourseEditorApi = {
	saveSelectedLesson: () => void
	isDirty: ComputedRef<boolean>
	hasVideoStatistics: ComputedRef<boolean>
	openVideoStats: () => void
	outlineVisible: ComputedRef<boolean>
	lessonIndex: ComputedRef<number>
	lessonTotal: ComputedRef<number>
	hasPrev: ComputedRef<boolean>
	hasNext: ComputedRef<boolean>
	goPrev: () => void
	goNext: () => void
	openChapters: () => void
}
const courseEditorRef = ref<CourseEditorApi | null>(null)

// The enrollment form is a child route now, not a modal the dashboard tab owned,
// so the button navigates instead of reaching into the tab instance. Hash and
// query both travel: the hash names the tab this page returns to, and the query
// holds CourseEditor's open lesson.
function openEnrollForm() {
	openFormRoute(router, {
		name: 'NewCourseEnrollment',
		params: { courseName: props.courseName },
		hash: route.hash,
		query: { ...route.query },
	})
}

const showExport = ref(false)
// Mounted on first use: most visits to the dashboard never export.
const exportMounted = ref(false)

function exportAnalytics(): void {
	exportMounted.value = true
	showExport.value = true
}

const hasDashboardActions = (tab?: string): boolean =>
	tab === 'dashboard' && dashboardState.value === 'ready'

const props = defineProps<{
	courseName: string
}>()

const courseCall = useFrappeQuery(
	courseDetailsQuery(
		() => props.courseName,
		() => studentViewMode(route.query.studentView)
	)
)
// What the course's tabs and forms read; one owner, the call above.
const course: CourseRecord = reactive({
	data: computed(
		() => (courseCall.data.value?.message as CourseDetails | undefined) ?? null
	),
	error: courseCall.error,
	loading: courseCall.isValidating,
	reload: () => courseCall.mutate(),
})

// A course built with AI: its plan, its dashboard and its settings, as the AI drafted them. Also
// while the page checks whether a course that came back empty was renamed, so its AI tabs, and
// what is typed in them, stay until the page moves.
const checkingRename = ref(false)
const isAICourse = computed<boolean>(() =>
	Boolean(course.data?.built_with_ai && isAdmin.value)
)
const builtWithAI = computed<boolean>(
	() => isAICourse.value || checkingRename.value
)

const aiTabs = (): DetailTab[] => [
	{
		key: 'plan',
		label: __('Overview'),
		component: markRaw(AICoursePlan),
		icon: 'lucide-sparkles',
		flow: true,
	},
	{
		key: 'editor',
		label: __('Content'),
		component: markRaw(CourseEditor),
		icon: 'lucide-book-open',
	},
	{
		key: 'dashboard',
		label: __('Dashboard'),
		component: markRaw(CourseDashboard),
		icon: 'lucide-trending-up',
	},
	{
		key: 'settings',
		label: __('Settings'),
		component: markRaw(AICourseSettings),
		icon: 'lucide-settings',
		flow: true,
	},
]

const { call } = useFrappe()
const publishing = ref(false)
async function publishAI(): Promise<void> {
	publishing.value = true
	try {
		await call.post('lms.lms.ai.api.publish_ai_course', {
			course: props.courseName,
		})
		toast.success(__('Published'))
		// The settings form's copy shows it published too.
		takeFromServer(form.resource, { published: 1 })
		course.reload()
	} catch (err) {
		toast.error(resourceErrorMessage(err))
	} finally {
		publishing.value = false
	}
}

const tabs = computed<DetailTab[]>(() =>
	builtWithAI.value
		? aiTabs()
		: [
				{
					key: 'overview',
					label: __('Overview'),
					component: markRaw(CourseOverview),
					icon: 'lucide-list',
					when: isAdmin.value,
					flow: true,
					rendersHeading: true,
				},
				{
					key: 'editor',
					label: __('Content'),
					component: markRaw(CourseEditor),
					icon: 'lucide-book-open',
					when: isAdmin.value,
				},
				{
					key: 'dashboard',
					label: __('Dashboard'),
					component: markRaw(CourseDashboard),
					icon: 'lucide-trending-up',
					when: isAdmin.value,
				},
				{
					key: 'settings',
					label: __('Settings'),
					component: markRaw(CourseForm),
					icon: 'lucide-sliders-horizontal',
					when: isAdmin.value,
					flow: true,
				},
		  ]
)

watch([() => course.data, () => course.error], async () => {
	// An AI course seen here that comes back empty may have been renamed: the page follows it
	// there. Otherwise, such as for an editor who removed themselves, it leaves as before.
	if (
		wasBuiltWithAI.value &&
		UNTITLED_COURSE.test(props.courseName) &&
		!isAICourse.value
	) {
		checkingRename.value = true
		const now = await currentCourseName().catch(() => null)
		if (now?.name && now.name !== props.courseName)
			return moveToRenamedCourse(props.courseName, now.name, form)
		checkingRename.value = false
	}
	if (
		!isAdmin.value &&
		!course.data?.membership &&
		!course.data?.published &&
		!course.data?.upcoming
	) {
		router.push({
			name: 'Courses',
		})
	}
})

const isAdmin = computed<boolean>(() => Boolean(course.data?.can_edit))

const form = useCourseForm(props.courseName, course, () => isAdmin.value)

// An untitled course is renamed after its title when its plan lands. Whichever tab is open, the
// page then moves to the new address, with settings still being edited carried there. It asks
// only while the plan drafts or material is read, the only times a rename comes; the Plan tab
// says when it starts one.
let renameTimer: ReturnType<typeof setTimeout> | null = null
const currentCourseName = async () =>
	(
		await call.get<{ message: { name: string; busy: boolean } }>(
			'lms.lms.ai.api.current_course_name',
			{ course: props.courseName }
		)
	).message
// Once seen as an AI course: a reload by the old name after the rename finds nothing, and the page
// must still follow the course rather than fall back to a plain one.
const wasBuiltWithAI = ref(false)
const watchForRename = (delay = 5000) => {
	if (renameTimer) clearTimeout(renameTimer)
	renameTimer = null
	if (!wasBuiltWithAI.value || !UNTITLED_COURSE.test(props.courseName)) return
	renameTimer = setTimeout(async () => {
		let refused = false
		const now = await currentCourseName().catch(
			(err: { exc_type?: string }) => {
				// The server answered no, such as to someone no longer on the course: no use asking again.
				refused = Boolean(err?.exc_type)
				return null
			}
		)
		if (now?.name && now.name !== props.courseName)
			return moveToRenamedCourse(props.courseName, now.name, form)
		if (!refused && (!now || now.busy)) watchForRename()
	}, delay)
}
watch(
	isAICourse,
	(now) => {
		if (now) wasBuiltWithAI.value = true
		// The course came back empty by its name, from any reload: it was renamed, so ask at once.
		watchForRename(now ? 5000 : 0)
	},
	{ immediate: true }
)
const onCourseBusy = () => watchForRename()
window.addEventListener(COURSE_BUSY, onCourseBusy)
onBeforeUnmount(() => {
	if (renameTimer) clearTimeout(renameTimer)
	window.removeEventListener(COURSE_BUSY, onCourseBusy)
})
const { isExampleCourse } = useExamples(() => isAdmin.value)
useUnsavedChangesGuard({ ...unsavedChangesOf(form), param: 'courseName' })
const actions = useCourseActions(course)
provide(COURSE_ACTIONS, actions)

// The URL owns student view, so it survives hops to lessons and back.
const studentView = computed<StudentViewMode | null>({
	get: () => studentViewMode(route.query.studentView),
	set: (mode) =>
		router.replace({
			hash: route.hash,
			query: {
				...route.query,
				studentView: studentViewQuery(mode)?.studentView,
			},
		}),
})

// Student view shows the stored course, so unsaved edits are settled first.
async function openStudentView(): Promise<void> {
	const proceed = await confirmUnsavedChanges(unsavedChangesOf(form))
	if (proceed) studentView.value = 'not-enrolled'
}

const loadError = computed(
	() =>
		firstLoadError(course) ??
		firstLoadError({ doc: form.resource.doc, error: form.resource.error })
)
const retryLoad = (): void => {
	course.reload()
	form.resource.reload?.()
}

const isFormTab = (key?: string): boolean =>
	isAdmin.value &&
	can('LMS Course', 'write', props.courseName) &&
	(key === 'overview' || key === 'settings') &&
	!(builtWithAI.value && key === 'overview')

useKeyboardShortcuts({
	active: () =>
		!studentView.value && isFormTab(route.hash.slice(1) || 'overview'),
	ignoreTyping: false,
	shortcuts: [saveShortcut(() => form.submit())],
})

const breadcrumbs = computed(() => {
	const crumbs: {
		label: string
		route: { name: string; params?: Record<string, string> }
	}[] = [{ label: __('Courses'), route: { name: 'Courses' } }]
	if (course.data) {
		crumbs.push({
			label: course.data.title,
			route: { name: 'CourseDetail', params: { courseName: course.data.name } },
		})
	}
	return crumbs
})

const TAB_SKELETONS: Record<string, 'course-page' | 'form'> = {
	overview: 'course-page',
	settings: 'form',
}

const loadingAnnouncement = useLoadingAnnouncement(
	() => !course.data,
	() => (course.data ? __('{0} loaded').format(course.data.title) : '')
)

// CourseDetail hands this to the enrol form in its <router-view>, so enrolling
// refreshes the dashboard's Enrolled stat; key-less, the form cannot reach it.
defineExpose({ reloadCourse: () => course.reload() })

usePageMeta(() => {
	return {
		title: course.data?.title,
		icon: brand.favicon,
	}
})
</script>
