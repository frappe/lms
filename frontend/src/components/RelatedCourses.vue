<template>
	<div v-if="relatedCourses?.length" class="mt-10">
		<div class="flex items-center justify-between mb-6">
			<div class="text-3xl-semibold text-ink-gray-9">
				{{ __('Related courses') }}
			</div>
		</div>
		<div
			class="grid grid-cols-1 @2xl:grid-cols-2 @4xl:grid-cols-3 @6xl:grid-cols-4 gap-5"
		>
			<CourseCard
				v-for="course in relatedCourses"
				:key="course.name"
				:course="course"
				:to="{ name: 'CourseDetail', params: { courseName: course.name } }"
				external
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useFrappeGetCall } from '@/data'
import CourseCard from '@/components/CourseCard.vue'
import type { LMSCourse } from '@/types/lms/LMSCourse'

const props = defineProps<{
	courseName: string
}>()

const relatedCall = useFrappeGetCall<{ message: LMSCourse[] }>(
	() =>
		props.courseName
			? 'lms.lms.doctype.lms_course.lms_course.get_related_courses'
			: null,
	() => ({ course: props.courseName }),
	undefined,
	{ persist: true }
)
const relatedCourses = computed(() => relatedCall.data.value?.message)
</script>
