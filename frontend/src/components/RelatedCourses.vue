<template>
	<div v-if="relatedCourses.data?.length" class="mt-10">
		<div class="flex items-center justify-between mb-6">
			<div class="text-3xl-semibold text-ink-gray-9">
				{{ __('Related courses') }}
			</div>
		</div>
		<div
			class="grid grid-cols-1 @2xl:grid-cols-2 @4xl:grid-cols-3 @6xl:grid-cols-4 gap-5"
		>
			<CourseCard
				v-for="course in relatedCourses.data"
				:key="course.name"
				:course="course"
				:to="{ name: 'CourseDetail', params: { courseName: course.name } }"
				external
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { createResource } from 'frappe-ui'
import { watch } from 'vue'
import CourseCard from '@/components/CourseCard.vue'
import type { LMSCourse } from '@/types/lms/LMSCourse'
import type { Resource } from '@/types'

const props = defineProps<{
	courseName: string
}>()

const relatedCourses = createResource({
	url: 'lms.lms.doctype.lms_course.lms_course.get_related_courses',
	method: 'GET',
	cache: ['related_courses', props.courseName],
	makeParams() {
		return {
			course: props.courseName,
		}
	},
	auto: Boolean(props.courseName),
}) as Resource<LMSCourse[] | null>

watch(
	() => props.courseName,
	() => {
		if (props.courseName) relatedCourses.reload()
	}
)
</script>
