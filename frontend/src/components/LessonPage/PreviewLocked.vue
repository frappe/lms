<template>
	<div class="mx-auto flex max-w-6xl flex-col gap-6 px-5 pt-5">
		<LessonTitle
			:title="lesson.title"
			:icon="icon"
			:index="index"
			:total="total"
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
					lesson.disable_self_learning
						? __('Contact the Administrator to enroll for this course.')
						: __('Enroll in the course to open it.')
				}}
			</span>
			<Button
				v-if="isStudentView"
				class="mt-3"
				variant="solid"
				@click="emit('startAsStudent')"
			>
				{{ __('Start learning') }}
			</Button>
			<Button
				v-else-if="lesson.paid_course"
				class="mt-3"
				variant="solid"
				@click="router.push({ name: 'CourseDetail', params: { courseName } })"
			>
				{{ __('Buy this course') }}
			</Button>
			<Button
				v-else-if="signedIn && !lesson.disable_self_learning"
				class="mt-3"
				variant="solid"
				:loading="enrolling"
				@click="enrollStudent()"
			>
				{{ __('Start learning') }}
			</Button>
			<Button
				v-else-if="!signedIn"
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
</template>
<script setup lang="ts">
import { Button, toast } from 'frappe-ui'
import { useRouter } from 'vue-router'
import { useFrappeMutation, useFrappePostCall } from '@/data'
import type { FrappeError } from '@/data'
import LessonTitle from '@/components/LessonTitle.vue'
import { getLmsRoute } from '@/utils/basePath'
import { redirectToLogin } from '@/utils/login'

const props = defineProps<{
	lesson: Record<string, any>
	icon?: string | null
	index: number
	total: number
	courseName: string
	isStudentView: boolean
	signedIn: boolean
}>()
const emit = defineEmits<{ (e: 'startAsStudent'): void }>()

const router = useRouter()
const { call: enrollInCourse, loading: enrolling } = useFrappePostCall(
	'lms.lms.enrollments.courses.enroll_in_course'
)
const enrollInCourseMutation = useFrappeMutation({ run: enrollInCourse })

const enrollStudent = () => {
	if (enrolling.value) return
	enrollInCourseMutation.run(
		{ course: props.courseName },
		{
			onSuccess() {
				window.location.reload()
			},
			onError(err: FrappeError) {
				toast.error(__(err.messages?.[0] || err.message))
				console.error(err)
			},
		}
	)
}
</script>
