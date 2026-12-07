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
import { onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { toast } from 'frappe-ui'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import { studentViewQuery } from '@/composables/useStudentView'
import StudentViewBar from '@/components/StudentViewBar.vue'
import CourseOverview from '@/pages/Courses/CourseOverview.vue'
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
const router = useRouter()
const FIRST_LESSON_DELAY = 3000
let starting = false
let openFirstLesson: ReturnType<typeof setTimeout> | null = null

function enroll(): void {
	starting = true
	mode.value = 'enrolled'
}
// An enrollment that fails puts the bar back to Not enrolled: nothing is opening then.
watch(mode, (value) => {
	if (value !== 'enrolled') starting = false
})

function onChange(): void {
	refresh()
	if (!starting || mode.value !== 'enrolled') return
	starting = false
	toast.success(__('You are enrolled. Opening the first lesson.'))
	openFirstLesson = setTimeout(() => {
		router.push({
			name: 'Lesson',
			params: {
				courseName: props.course.data?.name,
				chapterNumber: 1,
				lessonNumber: 1,
			},
			query: studentViewQuery('enrolled'),
		})
	}, FIRST_LESSON_DELAY)
}

onBeforeUnmount(() => {
	if (openFirstLesson) clearTimeout(openFirstLesson)
})
</script>
