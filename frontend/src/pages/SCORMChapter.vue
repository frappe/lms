<template>
	<PageHeader :breadcrumbs="breadcrumbs" />
	<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
	<div
		v-if="isPlaybackPending"
		class="flex items-center justify-center h-[calc(100vh-3.00rem)]"
	>
		<LoadingIndicator class="size-5 text-ink-gray-5" />
	</div>
	<div v-else-if="isLocked" class="sm:border-e">
		<LockedLessonNotice
			:redirect="!!currentLessonNumber"
			@done="goToCurrentLesson()"
		/>
	</div>
	<div v-else-if="launchFile" class="relative">
		<iframe
			ref="frame"
			:src="safeUrl(launchFile)"
			:sandbox="PACKAGE_SANDBOX"
			referrerpolicy="no-referrer"
			:title="playbackData?.title || __('Lesson content')"
			class="w-full h-[calc(100vh-3.00rem)]"
			@load="frameLoading = false"
		/>
		<!-- A large package takes a while to start; until it does the frame is empty. -->
		<div
			v-if="frameLoading"
			class="absolute inset-0 flex items-center justify-center bg-surface-base"
		>
			<LoadingIndicator class="size-5 text-ink-gray-5" />
		</div>
	</div>
	<div v-else-if="hasNoLesson" class="text-center pt-10 px-5 md:px-0 pb-10">
		{{ __('This chapter has no lesson to play yet.') }}
	</div>
	<div v-else-if="isNotEntitled" class="text-center pt-10 px-5 md:px-0 pb-10">
		<div class="mb-4">
			{{
				__(
					'You are not enrolled in this course. Please enroll to access this lesson.'
				)
			}}
		</div>
		<Button variant="solid" :loading="enrolling" @click="enrollStudent()">
			{{ __('Start Learning') }}
		</Button>
	</div>
	<div
		v-else-if="isProcessing"
		class="flex flex-col items-center gap-3 pt-10 px-5 md:px-0 pb-10 text-ink-gray-7"
	>
		<template v-if="hasStoppedPolling">
			{{
				__(
					'The SCORM package is still processing. Reload the page to check again.'
				)
			}}
		</template>
		<template v-else>
			<LoadingIndicator class="size-5 text-ink-gray-5" />
			{{ __('Processing the SCORM package…') }}
		</template>
	</div>
	<div v-else-if="isFailed" class="text-center pt-10 px-5 md:px-0 pb-10">
		<div>{{ __('This SCORM package could not be opened.') }}</div>
		<div v-if="playbackData.error" class="mt-2 text-p-sm text-ink-red-5">
			{{ playbackData.error }}
		</div>
	</div>
	<div v-else-if="hasNoPackage" class="text-center pt-10 px-5 md:px-0 pb-10">
		{{ __('This lesson has no content to play yet.') }}
	</div>
</template>
<script setup>
import { Button, LoadingIndicator, toast, usePageMeta } from 'frappe-ui'
import {
	computed,
	onBeforeMount,
	onBeforeUnmount,
	reactive,
	ref,
	watch,
} from 'vue'
import {
	useFrappe,
	useFrappeGetCall,
	useFrappePostCall,
	useFrappeMutation,
} from '@/data'

import { useRouter } from 'vue-router'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import LockedLessonNotice from '@/components/LockedLessonNotice.vue'
import { useSidebar } from '@/stores/sidebar'
import { sessionStore } from '../stores/session'
import { safeUrl } from '@/utils/safeUrl'
import { useLoadingAnnouncement } from '@/utils/a11y'

const router = useRouter()
const { brand } = sessionStore()
const sidebarStore = useSidebar()

const props = defineProps({
	courseName: {
		type: String,
		required: true,
	},
	chapterName: {
		type: String,
		required: true,
	},
})

onBeforeMount(() => {
	sidebarStore.isSidebarCollapsed = true
	window.addEventListener('message', onPackageMessage)
})

onBeforeUnmount(() => {
	window.removeEventListener('message', onPackageMessage)
	clearTimeout(processingTimeout)
	flushProgress()
})

// `launch_file` is permlevel 1, so the Course Chapter read this page used to make no
// longer carries it. The server answers instead, on the same rule that refuses the
// package bytes, so a URL arriving here is one this site will then serve.
const PROCESSING_MAX_POLLS = 8
let processingTimeout = null
let processingPolls = 0
const hasStoppedPolling = ref(false)
const playback = reactive(
	useFrappeGetCall(
		'lms.lms.doctype.course_chapter.course_chapter.get_scorm_playback',
		() => ({ chapter: props.chapterName }),
		undefined,
		{
			onSuccess: ({ message }) => pollWhileProcessing(message),
			// `/learn/:chapterName` also matches a lesson URL with no lesson number, so a
			// mistyped or tampered address resolves to a chapter that does not exist. Without
			// this the page renders nothing at all.
			onError: () => leaveForCourse(),
		}
	)
)
const playbackData = computed(() => playback.data?.message)

// Extraction runs in the background: ask again, less often each time, then stop.
function pollWhileProcessing(data) {
	clearTimeout(processingTimeout)
	if (data?.status !== 'Processing') {
		processingPolls = 0
		return
	}
	if (processingPolls >= PROCESSING_MAX_POLLS) {
		hasStoppedPolling.value = true
		return
	}
	const delay = Math.min(3000 * 2 ** processingPolls, 30000)
	processingPolls += 1
	processingTimeout = setTimeout(() => playback.mutate(), delay)
}

// Four states, and only the server tells them apart: locked, not entitled, no lesson,
// playing. The page renders what it is told and derives none of them itself.
// Nothing to show until the server answers; an error leaves for the course instead.
const isPlaybackPending = computed(() => !playbackData.value && !playback.error)

const loadingAnnouncement = useLoadingAnnouncement(
	() => isPlaybackPending.value,
	() => playbackData.value?.title || ''
)

const isLocked = computed(() => !!playbackData.value?.locked)

// delete_lesson drops the Lesson Reference and leaves the chapter standing. The server
// refuses the package, but that refusal is not a missing enrolment: offered as one it
// asks the course's own instructor to enrol in their own course.
const hasNoLesson = computed(
	() => !!playbackData.value && !playbackData.value.lesson
)

const isNotEntitled = computed(
	() =>
		!!playbackData.value && !hasNoLesson.value && !playbackData.value.can_access
)

// Sanitised here rather than at the binding, so a URL the allowlist rejects falls
// through to hasNoPackage instead of mounting an iframe with no src.
const launchFile = computed(() => safeUrl(playbackData.value?.launch_file))

const mayPlay = computed(
	() =>
		!!playbackData.value &&
		!isLocked.value &&
		!hasNoLesson.value &&
		!isNotEntitled.value &&
		!launchFile.value
)

const isProcessing = computed(
	() => mayPlay.value && playbackData.value.status === 'Processing'
)

const isFailed = computed(
	() => mayPlay.value && playbackData.value.status === 'Failed'
)

// A chapter the student may play whose package never finished uploading. Saying so
// beats the blank frame an empty iframe src leaves behind.
const hasNoPackage = computed(
	() => mayPlay.value && !isProcessing.value && !isFailed.value
)

const frameLoading = ref(true)
watch(launchFile, () => (frameLoading.value = true))

const leaveForCourse = () => {
	router.replace({
		name: 'CourseDetail',
		params: { courseName: props.courseName },
	})
}

// Fetched only to name the lesson to resume at when locked, or the one after this when
// the package asks to continue. Nothing here decides whether the package may play; the
// server already did.
const wantsNextLesson = ref(false)
const outline = useFrappeGetCall(
	() =>
		isLocked.value || wantsNextLesson.value
			? 'lms.lms.doctype.course_chapter.course_chapter.get_course_outline'
			: null,
	() => ({ course: props.courseName, progress: true }),
	undefined,
	{ persist: true }
)

const outlineLessons = computed(() =>
	(outline.data.value?.message ?? []).flatMap(
		(chapter) => chapter.lessons ?? []
	)
)

// The rule leaves exactly one incomplete lesson open: the one to resume at.
const currentLessonNumber = computed(
	() =>
		outlineLessons.value.find((lesson) => !lesson.locked && !lesson.is_complete)
			?.number
)

const nextLessonNumber = computed(() => {
	const lessons = outlineLessons.value
	const index = lessons.findIndex(
		(lesson) => lesson.name === playbackData.value?.lesson
	)
	return index < 0 ? undefined : lessons[index + 1]?.number
})
watch(
	() => wantsNextLesson.value && outline.data.value,
	(loaded) => {
		if (!loaded) return
		wantsNextLesson.value = false
		if (nextLessonNumber.value) goToLesson(nextLessonNumber.value)
		else leaveForCourse()
	}
)
const goToCurrentLesson = () => goToLesson(currentLessonNumber.value)
const goToLesson = (number) => {
	if (!number) return
	const [chapterNumber, lessonNumber] = number.split('-')
	router.replace({
		name: 'Lesson',
		params: {
			courseName: props.courseName,
			chapterNumber,
			lessonNumber,
		},
	})
}

// The shape Lesson.vue enrols with; get_scorm_playback says who may play.
const { call: enrollInCourse, loading: enrolling } = useFrappePostCall(
	'lms.lms.enrollments.courses.enroll_in_course'
)
const { call } = useFrappe()

// Every value the package sets goes to the server, which keeps what completion and
// resuming need and decides from it whether the lesson is complete. Status changes go
// at once; the rest is batched.
const STATUS_KEYS = new Set([
	'cmi.core.lesson_status',
	'cmi.completion_status',
	'cmi.success_status',
])
let pendingValues = {}
let saveTimeout = null
// Names this visit, so the server adds the time the package reports to the earlier visits'.
const session = `${Date.now()}-${Math.random().toString(36).slice(2)}`

const flushProgress = () => {
	clearTimeout(saveTimeout)
	if (!Object.keys(pendingValues).length || !playbackData.value?.lesson) return
	const values = pendingValues
	pendingValues = {}
	return call.post('lms.lms.lessons.completion.save_scorm_progress', {
		lesson: playbackData.value.lesson,
		values,
		session,
	})
}

const saveDataToLMS = (key, value) => {
	if (!key.startsWith('cmi.')) return
	pendingValues[key] = value
	clearTimeout(saveTimeout)
	if (STATUS_KEYS.has(key)) flushProgress()
	else saveTimeout = setTimeout(flushProgress, 1000)
}

const enrollInCourseMutation = useFrappeMutation({ run: enrollInCourse })

const enrollStudent = () => {
	if (enrolling.value) return
	enrollInCourseMutation.run(
		{ course: props.courseName },
		{
			onSuccess() {
				window.location.reload()
			},
			onError(err) {
				toast.error(__(err.messages?.[0] || err))
				console.error(err)
			},
		}
	)
}

// The package runs with an opaque origin, so it cannot reach this page or the
// session. The SCORM API lives in its own window (the server inlines it, with the
// learner's saved values) and posts here what the package sets.
const PACKAGE_SANDBOX =
	'allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads allow-pointer-lock allow-presentation'

const frame = ref(null)

const isFromPackage = (source) => {
	const packageWindow = frame.value?.contentWindow
	// A package may nest frames of its own; walk up to see whether this one sits
	// inside the player's iframe. parent is readable across origins.
	for (let win = source; win && packageWindow; win = win.parent) {
		if (win === packageWindow) return true
		if (win === win.parent) return false
	}
	return false
}

// SCORM 2004 acts on adl.nav.request when the package terminates, so it is kept until then.
// SCORM 1.2 has no navigation requests: its LMSFinish closes the package, so it leaves too.
let navRequest = null
const NAV_TO_COURSE = new Set(['exit', 'exitAll', 'suspendAll'])
const onPackageFinish = async () => {
	// Saved before leaving, so the next lesson's gate sees this one's result.
	await Promise.resolve(flushProgress()).catch(() => {})
	const request = navRequest
	navRequest = null
	if (request === null || NAV_TO_COURSE.has(request)) leaveForCourse()
	else if (request === 'continue') wantsNextLesson.value = true
}
const onPackageMessage = (event) => {
	const data = event.data
	if (event.origin !== 'null' || data?.source !== 'lms-scorm') return
	if (!isFromPackage(event.source)) return
	if (data.event === 'finish') return onPackageFinish()
	if (data.event === 'nav') {
		if (typeof data.value === 'string') navRequest = data.value
		return
	}
	if (typeof data.key !== 'string' || typeof data.value !== 'string') return
	saveDataToLMS(data.key, data.value)
}

const breadcrumbs = computed(() => {
	return [
		{
			label: __('Courses'),
			route: { name: 'Courses' },
		},
		{
			label: playbackData.value?.course_title,
			route: { name: 'CourseDetail', params: { courseName: props.courseName } },
		},
		{
			label: playbackData.value?.title,
		},
	]
})

usePageMeta(() => {
	return {
		title: playbackData.value?.title,
		icon: brand.favicon,
	}
})
</script>
