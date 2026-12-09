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
			:preview="mode"
			@enroll="enroll"
		/>
	</div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { call, toast } from 'frappe-ui'
import { useRouter } from 'vue-router'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import { openFirstLesson } from '@/utils/firstLesson'
import StudentViewBar from '@/components/StudentViewBar.vue'
import CourseOverview from '@/pages/Courses/CourseOverview.vue'
import { resourceErrorMessage } from '@/utils/resource'
import type { Breadcrumb, CourseDetails, Resource } from '@/types'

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

// `done` stops the button's loading when no lesson opens: the page stays, so it must settle.
async function enroll(done?: () => void): Promise<void> {
	if (enrolling) return
	enrolling = true
	let opened = false
	try {
		await call('lms.lms.student_view.enroll_self', {
			doctype: 'LMS Course',
			name: props.course.data?.name,
		})
		// A course with no lessons has nothing to open, and shows as enrolled instead.
		opened = openFirstLesson(router, props.course.data, 'enrolled')
		if (!opened) mode.value = 'enrolled'
	} catch (error) {
		toast.error(resourceErrorMessage(error))
	} finally {
		enrolling = false
		if (!opened) done?.()
	}
}

const onChange = refresh
</script>
