<template>
	<div class="border-2 rounded-5 min-w-80 max-w-sm">
		<VideoPreview
			:video-link="course.data?.video_link"
			:fallback-image="course.data?.image"
		/>
		<div class="p-5">
			<div class="text-3xl-semibold text-ink-gray-9 mb-4">
				{{ priceLabel }}
			</div>
			<div v-if="!readOnlyMode">
				<div v-if="course.data?.membership" class="space-y-2 mb-8">
					<ProgressBar :progress="progress" :label="__('Course progress')" />
					<div v-if="lessonCounts.total" class="text-p-sm text-ink-gray-7">
						{{ lessonsCompletedLabel }}
					</div>
					<Button
						variant="solid"
						size="md"
						class="w-full"
						:route="{
							name: 'Lesson',
							params: {
								courseName: course.data?.name,
								chapterNumber: course?.data?.current_lesson
									? course?.data?.current_lesson.split('-')[0]
									: 1,
								lessonNumber: course?.data?.current_lesson
									? course?.data?.current_lesson.split('-')[1]
									: 1,
							},
						}"
					>
						<template #prefix>
							<span class="lucide-book-text size-4" />
						</template>
						<span>
							{{ progress ? __('Continue Learning') : __('Start Learning') }}
						</span>
					</Button>
					<CertificationLinks :courseName="course.data.name" class="w-full" />
				</div>
				<Button
					v-else-if="course.data?.paid_course && !isAdmin"
					variant="solid"
					size="md"
					class="w-full mb-8 text-p-base-medium"
					:route="{
						name: 'Billing',
						params: {
							type: 'course',
							name: course.data.name,
						},
					}"
				>
					<template #prefix>
						<span class="lucide-credit-card size-4" />
					</template>
					<span>
						{{ __('Buy this course') }}
					</span>
				</Button>
				<Alert
					v-else-if="course.data?.disable_self_learning && !isAdmin"
					class="mb-4"
					:icon="false"
					:description="
						__('Contact the Administrator to enroll for this course')
					"
				/>
				<Button
					v-else-if="!isAdmin"
					:loading="enrolling"
					@click="enrollStudent()"
					variant="solid"
					class="w-full mb-8"
					size="md"
				>
					<template #prefix>
						<span class="lucide-book-text size-4" />
					</template>
					<span>
						{{ __('Enroll Now') }}
					</span>
				</Button>
				<Button
					v-if="canGetCertificate"
					:loading="certificate.loading"
					@click="fetchCertificate()"
					variant="subtle"
					class="w-full mt-2"
					size="md"
				>
					<template #prefix>
						<span class="lucide-graduation-cap size-4" />
					</template>
					{{ __('Get Certificate') }}
				</Button>
			</div>
<<<<<<< HEAD
			<section v-if="hasCourseStats" class="space-y-3">
				<div class="text-base text-ink-gray-9 mb-1">
					{{ __('This course includes:') }}
				</div>
				<div
					v-if="enrolledLabel"
					class="flex items-center gap-3 text-ink-gray-8"
				>
					<span class="lucide-users size-4 shrink-0 text-ink-gray-7" />
					<span>{{ __('{0} enrolled').format(enrolledLabel) }}</span>
				</div>
				<div
					v-if="course.data?.video_link"
					class="flex items-center gap-3 text-ink-gray-8"
				>
					<span class="lucide-monitor-play size-4 shrink-0 text-ink-gray-7" />
					<span>{{ __('On demand course video') }}</span>
				</div>
				<div
					v-if="course.data?.lessons"
					class="flex items-center gap-3 text-ink-gray-8"
				>
					<span class="lucide-book-open size-4 shrink-0 text-ink-gray-7" />
					<span>
						{{
							course.data?.lessons === 1
								? __('1 lesson')
								: __('{0} lessons').format(course.data?.lessons ?? 0)
						}}
					</span>
				</div>
				<div
					v-if="(course.data?.quiz_count || 0) > 0"
					class="flex items-center gap-3 text-ink-gray-8"
				>
					<span class="lucide-help-circle size-4 shrink-0 text-ink-gray-7" />
					<span>
						{{
							course.data?.quiz_count === 1
								? __('1 quiz topic')
								: __('{0} quiz topics').format(course.data?.quiz_count ?? 0)
						}}
					</span>
				</div>
				<div
					v-if="course.data?.enable_certification"
					class="flex items-center gap-3 text-ink-gray-8"
				>
					<span class="lucide-award size-4 shrink-0 text-ink-gray-7" />
					<span>{{ __('Certificate of completion') }}</span>
				</div>
			</section>
=======
			<CourseIncludes
				:enrollments="course.data?.enrollments"
				:lessons="course.data?.lessons"
				:quizzes="course.data?.quiz_count"
				:hasVideo="Boolean(course.data?.video_link)"
				:certificate="certificateKind"
				:evaluated="Boolean(course.data?.evaluation)"
			/>
>>>>>>> b4696e9 (feat(certificates): award a course certificate with or without a 1-on-1 evaluation, free or paid)
		</div>
	</div>
</template>
<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue'
import { Alert, Button, call, createResource, toast } from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'
import { resourceErrorMessage } from '@/utils/resource'
import { useRouter } from 'vue-router'
import CertificationLinks from '@/components/CertificationLinks.vue'
import ProgressBar from '@/components/ProgressBar.vue'
import VideoPreview from '@/components/VideoPreview.vue'
import { openExternal } from '@/utils/openExternal'
import { redirectToLogin } from '@/utils/login'
import type { CourseDetails, Resource, SessionUser } from '@/types'
import { isInstructorOf } from '@/utils/instructors'
import { certificateOffer } from '@/utils/courseForm'

const router = useRouter()
const user = inject<SessionUser>('$user')!
const readOnlyMode = (window as Window & { read_only_mode?: boolean })
	.read_only_mode

const props = withDefaults(
	defineProps<{
		course: Resource<CourseDetails | null>
	}>(),
	{}
)

const enrolling = ref(false)

function enrollStudent() {
	if (enrolling.value) return
	if (!user.data) {
		toast.warning(__('You need to login first to enroll for this course'))
		setTimeout(() => {
			redirectToLogin()
		}, 500)
		return
	}
	const courseName = props.course.data?.name
	if (!courseName) return
	enrolling.value = true
	call('frappe.client.insert', {
		doc: {
			doctype: 'LMS Enrollment',
			course: courseName,
			member: user.data.name,
		},
	})
		.then(() => {
			toast.success(__('You have been enrolled in this course'))
			setTimeout(() => {
				router.push({
					name: 'Lesson',
					params: {
						courseName,
						chapterNumber: 1,
						lessonNumber: 1,
					},
				})
			}, 1000)
		})
		.catch((err: FrappeResourceError) => {
			// Reset only on failure: success redirects after a delay.
			enrolling.value = false
			const msg = resourceErrorMessage(err, 'Error')
			toast.warning(__(msg))
			console.error(err)
		})
}

const is_instructor = (): boolean =>
	isInstructorOf(props.course.data?.instructors, user.data?.username)

const priceLabel = computed<string>(() => {
	if (props.course.data?.paid_course) return props.course.data?.price || ''
	return __('Free')
})

<<<<<<< HEAD
const enrolledLabel = computed<string>(() => {
	const n = props.course.data?.enrollments ?? 0
	if (!n) return ''
	if (n < 50) return String(n)
	const tier = n < 1000 ? 50 : 100
	return `${Math.floor(n / tier) * tier}+`
})
=======
const certificateKind = computed(() => certificateOffer(props.course.data))
>>>>>>> b4696e9 (feat(certificates): award a course certificate with or without a 1-on-1 evaluation, free or paid)

const hasCourseStats = computed<boolean>(() =>
	Boolean(
		enrolledLabel.value ||
			props.course.data?.video_link ||
			props.course.data?.lessons ||
			(props.course.data?.quiz_count ?? 0) > 0 ||
			props.course.data?.enable_certification
	)
)

const progress = computed<number>(
	() => props.course.data?.membership?.progress ?? 0
)

// The stored progress lags lesson edits, so count the outline's completed flags.
const outline = createResource({
	url: 'lms.lms.utils.get_course_outline',
	cache: ['course_outline_student', props.course.data?.name, 'progress'],
	makeParams() {
		return { course: props.course.data?.name, progress: true }
	},
}) as Resource<{ lessons?: { is_complete?: boolean }[] }[] | null>

watch(
	() => props.course.data?.membership && props.course.data.name,
	(name) => {
		if (name) outline.reload()
	},
	{ immediate: true }
)

const lessonCounts = computed(() => {
	const lessons = (outline.data || []).flatMap((c) => c.lessons || [])
	return {
		total: lessons.length,
		completed: lessons.filter((l) => l.is_complete).length,
	}
})

const lessonsCompletedLabel = computed<string>(() =>
	__('{0} of {1} lessons completed').format(
		lessonCounts.value.completed,
		lessonCounts.value.total
	)
)

// An evaluated certificate is booked from CertificationLinks instead.
const canGetCertificate = computed<boolean>(() => {
	const course = props.course.data
	const membership = course?.membership
	return Boolean(
		course?.enable_certification &&
			!course.evaluation &&
			(!course.paid_certificate || membership?.purchased_certificate) &&
			(membership?.progress ?? 0) >= 100
	)
})

const certificate = createResource({
	url: 'lms.lms.doctype.lms_certificate.lms_certificate.create_certificate',
	makeParams(values: { course?: string }) {
		return {
			course: values.course,
		}
	},
	onSuccess(data: { name: string; template: string }) {
		openExternal(
			`/api/method/frappe.utils.print_format.download_pdf?doctype=LMS+Certificate&name=${
				data.name
			}&format=${encodeURIComponent(data.template)}&no_letterhead=1`
		)
	},
}) as Resource<{ name: string; template: string } | null>

const fetchCertificate = () => {
	if (certificate.loading) return
	certificate.submit({
		course: props.course.data?.name,
		member: user.data?.name,
	})
}

const isAdmin = computed<boolean>(() => {
	return Boolean(user.data?.is_moderator) || is_instructor()
})
</script>
