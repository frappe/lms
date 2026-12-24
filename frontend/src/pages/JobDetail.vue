<template>
	<NotFound v-if="(job.data.value || job.error.value) && !jobData" />
	<div v-else>
		<PageHeader :breadcrumbs="breadcrumbs" :loading="isPending">
			<template #actions>
				<div
					v-if="user.data?.name && !readOnlyMode"
					class="flex items-center gap-2"
				>
					<HeaderButton
						v-if="canManageJob && applicantCount > 0"
						:route="{
							name: 'JobApplications',
							params: { job: jobData?.name },
						}"
						:label="__('View Applications')"
						icon="lucide-square-user-round"
						variant="subtle"
					/>
					<HeaderButton
						v-if="canManageJob"
						:route="{
							name: 'JobForm',
							params: { jobName: jobData?.name },
						}"
						:label="__('Edit')"
						icon="lucide-pencil"
						variant="subtle"
					/>
					<HeaderButton
						:label="__('Visit Website')"
						icon="lucide-square-arrow-out-up-right"
						variant="subtle"
						@click="redirectToWebsite(jobData?.company_website)"
					/>
					<div
						v-if="!jobApplication.data && !jobApplication.error"
						class="h-7 w-7 rounded-4 bg-surface-gray-2 motion-safe:animate-pulse sm:w-20"
						aria-hidden="true"
						data-testid="apply-skeleton"
					/>
					<HeaderButton
						v-else-if="
							!jobApplication.data.message && jobData?.status === 'Open'
						"
						:label="__('Apply')"
						icon="lucide-send-horizonal"
						variant="solid"
						@click="openApplicationModal()"
					/>
					<Badge
						v-else-if="jobApplication.data.message"
						variant="subtle"
						theme="green"
						size="lg"
					>
						<template #prefix>
							<span class="lucide-check size-4" />
						</template>
						{{ __('You have applied') }}
					</Badge>
				</div>
				<HeaderButton
					v-else-if="!readOnlyMode"
					:label="__('Login to apply')"
					icon="lucide-log-in"
					variant="subtle"
					@click="redirectToLogin()"
				/>
			</template>
		</PageHeader>
		<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
		<SkeletonLoader
			v-if="isPending"
			:lines="10"
			class="mx-auto max-w-3xl p-4 pt-9"
		/>
		<div v-else-if="jobData" class="max-w-3xl mx-auto pt-5">
			<div class="p-4">
				<div class="space-y-5 mb-12">
					<div class="flex">
						<a
							:href="safeUrl(jobData.company_website)"
							v-external
							:aria-label="jobData.company_name"
							class="me-4"
						>
							<Avatar
								:image="safeUrl(jobData.company_logo)"
								:label="jobData.company_name"
								size="2xl"
								shape="square"
								class="cursor-pointer"
							/>
						</a>
						<div class="">
							<h1 class="text-xl text-ink-gray-9 font-semibold mb-1">
								{{ jobData.job_title }}
							</h1>
							<div class="text-sm text-ink-gray-6 font-semibold">
								{{ jobData.company_name }} - {{ jobData.location }},
								{{ __(jobData.country) }}
							</div>
						</div>
					</div>

					<div class="flex items-center gap-x-2">
						<Badge size="lg">
							<template #prefix>
								<span class="lucide-calendar-days size-3 text-ink-gray-7" />
							</template>
							{{ serverTime(jobData.creation).fromNow() }}
						</Badge>
						<Badge size="lg">
							<template #prefix>
								<span class="lucide-clipboard-type size-3 text-ink-gray-7" />
							</template>
							{{ __(jobData.type) }}
						</Badge>
						<Badge v-if="jobData?.work_mode" size="lg">
							<template #prefix>
								<span
									class="lucide-briefcase-business size-3 text-ink-gray-7"
								/>
							</template>
							{{ __(jobData.work_mode) }}
						</Badge>
						<Badge v-if="applicantCount" size="lg">
							<template #prefix>
								<span class="lucide-square-user-round size-3 text-ink-gray-7" />
							</template>
							{{
								applicantCount == 1
									? __('1 applicant')
									: __('{0} applicants').format(applicantCount)
							}}
						</Badge>
					</div>
				</div>

				<div class="flex items-center justify-between">
					<div class="bg-surface-gray-2 h-px m-1 w-1/2"></div>
					<div>
						<span class="lucide-file-text size-3 text-ink-gray-5" />
					</div>
					<div class="bg-surface-gray-2 h-px m-1 w-1/2"></div>
				</div>

				<p
					v-safe-html:rich="jobData.description"
					class="ProseMirror prose prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm max-w-none !whitespace-normal mt-12"
				></p>
			</div>
			<JobApplicationModal
				v-model="showApplicationModal"
				:application="jobApplication"
				:job="jobData.name"
			/>
		</div>
	</div>
</template>
<script setup>
import { Avatar, Badge, usePageMeta } from 'frappe-ui'
import { useFrappeGetCall } from '@/data'
import { useFlowChanges } from '@/composables/useFlowChanges'
import { inject, reactive, ref, computed } from 'vue'
import { sessionStore } from '../stores/session'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import JobApplicationModal from '@/components/Modals/JobApplicationModal.vue'
import { safeUrl } from '@/utils/safeUrl'
import { openExternal } from '@/utils/openExternal'
import { redirectToLogin } from '@/utils/login'
import { serverTime } from '@/utils/dayjs'
import { useLoadingAnnouncement } from '@/utils/a11y'
import NotFound from '@/pages/NotFound.vue'
import SkeletonLoader from '@/components/SkeletonLoader.vue'

const user = inject('$user')
const { brand } = sessionStore()
const showApplicationModal = ref(false)
const readOnlyMode = window.read_only_mode

const props = defineProps({
	job: {
		type: String,
		required: true,
	},
})

const job = useFrappeGetCall(
	'lms.job.doctype.job_opportunity.job_opportunity.get_job_details',
	{ job: props.job },
	undefined,
	{ persist: true }
)
const jobData = computed(() => job.data.value?.message)
useFlowChanges({
	doctypes: ['Job Opportunity'],
	name: () => props.job,
	reload: () => job.mutate(),
})

// Asked once both the job and a signed-in user are known.
const jobApplication = reactive(
	useFrappeGetCall(
		() =>
			jobData.value?.name && user.data?.name
				? 'lms.job.doctype.lms_job_application.lms_job_application.has_applied'
				: null,
		() => ({ job: jobData.value?.name })
	)
)

const isPending = job.isLoading

const loadingAnnouncement = useLoadingAnnouncement(
	() => job.isValidating.value,
	() => (jobData.value ? __('Job loaded') : '')
)

const applicantCount = computed(() => jobData.value?.applicants || 0)

const breadcrumbs = computed(() => [
	{
		label: __('Jobs'),
		route: { name: 'Jobs' },
	},
	{
		label: jobData.value?.job_title,
		route: { name: 'JobDetail', params: { job: jobData.value?.name } },
	},
])

const openApplicationModal = () => {
	showApplicationModal.value = true
}

// A company_website is a plain Data field, so it often arrives without a
// scheme. Left as typed it opens a path under /lms; the allowlist would reject
// it outright. Naming https keeps the link working either way.
const redirectToWebsite = (url) => {
	openExternal(/^https?:\/\//i.test(url ?? '') ? url : `https://${url}`)
}

const canManageJob = computed(() => {
	if (!user.data?.name || !jobData.value) return false
	return (
		user.data.name === jobData.value.owner || user.data?.can_manage_all_records
	)
})

usePageMeta(() => {
	return {
		title: jobData.value?.job_title,
		icon: brand.favicon,
	}
})
</script>
<style>
p {
	margin-bottom: 0.5rem !important;
	line-height: 1.5;
}
p span {
	line-height: 1.5;
}
</style>
