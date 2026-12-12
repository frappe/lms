<template>
	<EnrollStudentsForm
		:target="target"
		:refusal="refusal"
		:loading="loadingCourse"
		:failed="!course && Boolean(courseError)"
		@retry="reloadCourse()"
		@close="close"
		@enrolled="onEnrolled"
	/>
</template>
<script setup lang="ts">
import { computed, inject } from 'vue'
import { useRoute } from 'vue-router'
import EnrollStudentsForm from '@/components/Enrollment/EnrollStudentsForm.vue'
import { paidKindForCourse } from '@/components/Enrollment/enrollment'
import { useFormRoute } from '@/composables/useFormRoute'
import type {
	BulkEnrollResult,
	CourseDetails,
	EnrollTarget,
	SessionUser,
} from '@/types'
import { isInstructorOf } from '@/utils/instructors'
import { useFrappeGetCall, useSWRConfig } from '@/data'

const props = defineProps<{
	courseName: string
}>()

const user = inject<SessionUser>('$user')!
const route = useRoute()
const readOnlyMode = (window as Window & { read_only_mode?: boolean })
	.read_only_mode

// The course page keeps its active tab in route.hash and CourseEditor keeps the
// open lesson in route.query, so both have to travel back with us — closing to a
// hash-less CourseDetail would flip the parent to tab 0 behind the form. Same
// reasoning as ChapterForm.vue, the other form this page hosts.
const parent = {
	name: 'CourseDetail',
	params: { courseName: props.courseName },
	hash: route.hash,
	query: { ...route.query },
}
const { close } = useFormRoute(parent)

// Parent context a URL cannot carry: the Enroll button only existed on the
// Dashboard tab, which CourseDetail shows to moderators and to the course's own
// instructors — and instructor-ness is a walk over the course's instructors.
const {
	data: courseData,
	error: courseError,
	isValidating,
	mutate: reloadCourse,
} = useFrappeGetCall<{ message: CourseDetails | null }>(
	'lms.lms.doctype.lms_course.lms_course.get_course_details',
	() => ({ course: props.courseName })
)
const course = computed(() => courseData.value?.message)

const loadingCourse = computed(() => !course.value && isValidating.value)

const isInstructor = computed(() =>
	isInstructorOf(course.value?.instructors, user.data?.username)
)

// Copied from CourseDetail.vue's isAdmin(), which gated the Dashboard tab the
// Enroll button lived on. A URL does not go through a button.
//
// UX gate, not an authorization boundary — LMS Enrollment's before_insert hooks
// are, and purchased_certificate is a permlevel-1 field only Moderators write
// directly.
const refusal = computed(() => {
	if (readOnlyMode) return __('This site is in read-only mode.')
	if (!user.data?.is_moderator && !isInstructor.value)
		return __('You do not have permission to enroll students in this course.')
	return ''
})

const target = computed<EnrollTarget | null>(() => {
	const details = course.value
	if (!details?.name) return null
	return {
		doctype: 'LMS Course',
		name: props.courseName,
		paidKind: paidKindForCourse(details),
		priceLabel: details.price ?? null,
	}
})

// The list and counts this page inserted into live on the tab behind it. None
// are cached on a deep link, where that tab was never mounted — correct, since
// it fetches on mount.
const { mutate } = useSWRConfig()
const DASHBOARD_READS = [
	'lms.lms.dashboard.course.get_course_students?',
	'lms.lms.dashboard.course.get_course_dashboard_stats?',
]
const isThisCourseDashboard = (key: string): boolean =>
	DASHBOARD_READS.some((read) => key.startsWith(read)) &&
	new URLSearchParams(key.split('?')[1]).get('course') === props.courseName
const reloadStudents = (): void => {
	mutate(isThisCourseDashboard)
}

// The dashboard's Enrolled stat reads CourseDetail's course resource, so
// CourseDetail hands its reload down instead.
// Null on a deep link outside CourseDetail.
const reloadCourseDetails = inject<(() => void) | null>(
	'reloadCourseDetails',
	null
)

const onEnrolled = (result: BulkEnrollResult) => {
	reloadStudents()
	if (result.added.length) reloadCourseDetails?.()
}
</script>
