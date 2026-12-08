<template>
	<PageHeader :breadcrumbs="breadcrumbs" />
	<PageBody :title="__('Certification')">
		<div class="px-5 pb-5">
			<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
			<div
				v-if="!certification.data && !certification.error"
				class="mb-4 flex items-center justify-between motion-safe:animate-pulse"
				aria-hidden="true"
				data-testid="certification-skeleton"
			>
				<SkeletonText
					text="text-lg-semibold"
					width="w-48"
					class="w-48"
					strong
				/>
				<div class="h-7 w-20 rounded-4 bg-surface-gray-2" />
			</div>
			<div v-else-if="certificate">
				<div class="text-ink-gray-9 text-sm">
					{{
						__(
							'You are already certified for this course. Click on the card below to open your certificate.'
						)
					}}
				</div>
				<button
					type="button"
					class="border p-3 w-fit min-w-60 rounded-5 space-y-2 hover:bg-surface-gray-1 cursor-pointer mt-5 text-start block"
					@click="openCertificate"
				>
					<div class="text-ink-gray-9 font-semibold">
						{{ courseTitle }}
					</div>
					<div class="text-sm-medium text-ink-gray-7">
						{{ __('Issued On') }}:
						{{ dayjs(certificate.issue_date).format('DD MMM YYYY') }}
					</div>
				</button>
			</div>
			<div v-else>
				<UpcomingEvaluations v-if="courses.length" :courses="courses" />
			</div>
		</div>
	</PageBody>
</template>
<script setup lang="ts">
import { computed, inject, watch } from 'vue'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import PageBody from '@/components/Layouts/pages/PageBody.vue'
import { createResource, toast, usePageMeta } from 'frappe-ui'
import type { FrappeResourceError } from 'frappe-ui'
import { useRouter } from 'vue-router'
import { sessionStore } from '../../stores/session'
import UpcomingEvaluations from '@/components/UpcomingEvaluations.vue'
import { openExternal } from '@/utils/openExternal'
import SkeletonText from '@/components/Skeletons/SkeletonText.vue'
import { useLoadingAnnouncement } from '@/utils/a11y'
import { resourceErrorMessage } from '@/utils/resource'
import type dayjsType from 'dayjs'
import type { CertificationInfo, Resource, SessionUser } from '@/types'

const { brand } = sessionStore()
const user = inject<SessionUser>('$user')!
const dayjs = inject<typeof dayjsType>('$dayjs')!
const router = useRouter()

const props = defineProps<{ courseName: string }>()

/* One call for the title, the evaluator, the enrollment and the certificate:
   LMS Student cannot read LMS Course, so fetching the title and evaluator
   through frappe.client.get_value 403s for the learner this page is for. */
const certification = createResource({
	url: 'lms.lms.doctype.lms_certificate.lms_certificate.get_certification_details',
	method: 'GET',
	makeParams() {
		return { course: props.courseName }
	},
	auto: false,
	onSuccess(data: CertificationInfo | null) {
		if (!data?.can_book_evaluation) {
			router.push({
				name: 'CourseDetail',
				params: { courseName: props.courseName },
			})
		}
	},
	onError(error: FrappeResourceError) {
		toast.error(
			resourceErrorMessage(error, __('Could not load this certification.'))
		)
	},
}) as Resource<CertificationInfo | null>

/* auto: user.data ? true : false evaluates once, at setup, so a load reaching
   here before userResource resolves locked auto false forever. Fetch once
   user.data arrives; a guest whose data never arrives never fires this route. */
if (user.data) {
	certification.fetch()
} else {
	const stopUserWatch = watch(
		() => user.data,
		(data) => {
			if (data) {
				certification.fetch()
				stopUserWatch()
			}
		}
	)
}

const loadingAnnouncement = useLoadingAnnouncement(
	() => !certification.data,
	() => (certification.data ? __('Certification loaded') : '')
)

const certificate = computed(() => certification.data?.certificate)
const courseTitle = computed(() => certification.data?.title)

/* UpcomingEvaluations takes the batch shape, where each row says whether it
   has an evaluator. A course evaluated on its own is a list of one. */
const courses = computed(() => {
	const details = certification.data
	if (!details?.title) return []
	return [
		{
			course: props.courseName,
			title: details.title,
			has_evaluator: Boolean(details.has_evaluator),
		},
	]
})

const openCertificate = () => {
	const cert = certificate.value
	if (!cert) return
	openExternal(
		`/api/method/frappe.utils.print_format.download_pdf?doctype=LMS+Certificate&name=${
			cert.name
		}&format=${encodeURIComponent(cert.template)}&no_letterhead=1`
	)
}

const breadcrumbs = computed(() => [
	{
		label: __('Courses'),
		route: { name: 'Courses' },
	},
	{
		label: courseTitle.value ?? '',
		route: { name: 'CourseDetail', params: { courseName: props.courseName } },
	},
	{
		label: __('Certification'),
	},
])

usePageMeta(() => {
	return {
		title: courseTitle.value ?? '',
		icon: brand.favicon,
	}
})
</script>
