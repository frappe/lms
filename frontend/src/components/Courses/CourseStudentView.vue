<template>
	<div class="flex min-h-full shrink-0 flex-col">
		<StudentViewBar
			v-model="mode"
			doctype="LMS Course"
			:name="course.data?.name ?? ''"
			@exit="emit('exit')"
			@change="onChange"
		/>
		<PageHeader :breadcrumbs="breadcrumbs" />
		<CourseOverview
			:key="version"
			:course="course"
			:preview="opening ? 'not-enrolled' : mode"
			@enroll="enroll"
		/>
	</div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { toast } from 'frappe-ui'
import { useFrappe } from '@/data'
import { useRoute, useRouter } from 'vue-router'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import { openFirstLesson } from '@/utils/firstLesson'
import StudentViewBar from '@/components/StudentViewBar.vue'
import CourseOverview from '@/pages/Courses/CourseOverview.vue'
import { resourceErrorMessage } from '@/utils/resource'
import type { Breadcrumb, CourseDetails, Resource } from '@/types'

const { call } = useFrappe()

type PreviewMode = 'not-enrolled' | 'enrolled'

/** The course page as a learner sees it, before and after enrolling. */
const props = defineProps<{
	course: Resource<CourseDetails | null>
	breadcrumbs: Breadcrumb[]
}>()
const emit = defineEmits<{ exit: [] }>()

const mode = defineModel<PreviewMode>({ default: 'not-enrolled' })

// Remounts the overview so its outline and progress refetch.
const version = ref(0)

function refresh(): void {
	props.course.reload()
	version.value++
}

// Enroll Now opens the first lesson once enrolled, as it does for a learner. Switching the bar
// to Enrolled only shows the course as an enrolled learner sees it.
// The page stays as it is until the lesson opens. Switched to Enrolled first, it showed a Start
// Learning button for a lesson that was about to open by itself.
const router = useRouter()
let enrolling = false
// Exit, or any other way out, while Enroll Now is still working: the lesson must not open after.
let left = false
onBeforeUnmount(() => (left = true))

// Back from the first lesson returns to this page, which must then show as enrolled, so the
// bar is switched before the lesson opens. Until it has opened, the course is still drawn as
// not enrolled: drawn as enrolled, it showed a Start Learning button on the way.
const opening = ref(false)
const route = useRoute()

/** Resolves once the address says Enrolled, or shortly after: the lesson opens either way. */
function addressSaysEnrolled(): Promise<void> {
	return new Promise((resolve) => {
		const settle = () => {
			stop()
			clearTimeout(giveUp)
			resolve()
		}
		const stop = watch(() => route.query.studentView, settle)
		const giveUp = setTimeout(settle, 1000)
	})
}

// `done` stops the button's loading when no lesson opens: the page stays, so it must settle.
async function enroll(done?: () => void): Promise<void> {
	if (enrolling) return
	enrolling = true
	let opened = false
	try {
		await call.post('lms.lms.student_view.enroll_self', {
			doctype: 'LMS Course',
			name: props.course.data?.name,
		})
		// A course with no lessons has nothing to open, and shows as enrolled instead.
		opening.value = Boolean(props.course.data?.lessons)
		if (left) return
		const switched = opening.value ? addressSaysEnrolled() : null
		mode.value = 'enrolled'
		await switched
		if (left) return
		opened = openFirstLesson(router, props.course.data, 'enrolled')
	} catch (error) {
		toast.error(resourceErrorMessage(error))
	} finally {
		enrolling = false
		if (!opened) {
			opening.value = false
			done?.()
		}
	}
}

// While the lesson opens the page is left alone: a refresh would draw it as enrolled.
function onChange(): void {
	if (!opening.value) refresh()
}
</script>
