<template>
	<div class="">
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
							params: { job: job.data?.name },
						}"
						:label="__('View Applications')"
						icon="lucide-square-user-round"
						variant="subtle"
					/>
					<HeaderButton
						v-if="canManageJob"
						:route="{
							name: 'JobForm',
							params: { jobName: job.data?.name },
						}"
						:label="__('Edit')"
						icon="lucide-pencil"
						variant="subtle"
					/>
					<HeaderButton
						:label="__('Visit Website')"
						icon="lucide-square-arrow-out-up-right"
						variant="subtle"
						@click="redirectToWebsite(job.data?.company_website)"
					/>
					<div
						v-if="!jobApplication.fetched && !jobApplication.error"
						class="h-7 w-7 rounded-4 bg-surface-gray-2 motion-safe:animate-pulse sm:w-20"
						aria-hidden="true"
						data-testid="apply-skeleton"
					/>
					<HeaderButton
						v-else-if="!jobApplication.data"
						:label="__('Apply')"
						icon="lucide-send-horizonal"
						variant="solid"
						@click="openApplicationModal()"
					/>
					<Badge v-else variant="subtle" theme="green" size="lg">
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
		<div v-else-if="job.data" class="max-w-3xl mx-auto pt-5">
			<div class="p-4">
				<div class="space-y-5 mb-12">
					<div class="flex">
						<a
							:href="safeUrl(job.data.company_website)"
							v-external
							:aria-label="job.data.company_name"
							class="me-4"
						>
							<Avatar
								:image="safeUrl(job.data.company_logo)"
								:label="job.data.company_name"
								size="2xl"
								shape="square"
								class="cursor-pointer"
							/>
						</a>
						<div class="">
							<h1 class="text-xl text-ink-gray-9 font-semibold mb-1">
								{{ job.data.job_title }}
							</h1>
							<div class="text-sm text-ink-gray-6 font-semibold">
								{{ job.data.company_name }} - {{ job.data.location }},
								{{ __(job.data.country) }}
							</div>
						</div>
					</div>

					<div class="flex items-center gap-x-2">
						<Badge size="lg">
							<template #prefix>
								<span class="lucide-calendar-days size-3 text-ink-gray-7" />
							</template>
							{{ serverTime(job.data.creation).fromNow() }}
						</Badge>
						<Badge size="lg">
							<template #prefix>
								<span class="lucide-clipboard-type size-3 text-ink-gray-7" />
							</template>
							{{ __(job.data.type) }}
						</Badge>
						<Badge v-if="job.data?.work_mode" size="lg">
							<template #prefix>
								<span
									class="lucide-briefcase-business size-3 text-ink-gray-7"
								/>
							</template>
							{{ __(job.data.work_mode) }}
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
					v-safe-html:rich="job.data.description"
					class="ProseMirror prose prose-table:table-fixed prose-td:p-2 prose-th:p-2 prose-td:border prose-th:border prose-td:border-outline-gray-2 prose-th:border-outline-gray-2 prose-td:relative prose-th:relative prose-th:bg-surface-gray-2 prose-sm max-w-none !whitespace-normal mt-12"
				></p>
			</div>
			<JobApplicationModal
				v-model="showApplicationModal"
				v-model:application="jobApplication"
				:job="job.data.name"
			/>
		</div>
	</div>
</template>
<script setup>
import { Avatar, Badge, createResource, usePageMeta } from 'frappe-ui'
import { useFlowChanges } from '@/composables/useFlowChanges'
import { inject, ref, computed, watch, nextTick } from 'vue'
import { sessionStore } from '../stores/session'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import JobApplicationModal from '@/components/Modals/JobApplicationModal.vue'
import { safeUrl } from '@/utils/safeUrl'
import { openExternal } from '@/utils/openExternal'
import { redirectToLogin } from '@/utils/login'
import { serverTime } from '@/utils/dayjs'
import { useLoadingAnnouncement } from '@/utils/a11y'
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

const job = createResource({
	url: 'lms.job.doctype.job_opportunity.job_opportunity.get_job_details',
	method: 'GET',
	params: {
		job: props.job,
	},
	cache: ['job', props.job],
	auto: true,
})
useFlowChanges({
	doctypes: ['Job Opportunity'],
	name: () => props.job,
	reload: () => job.reload(),
})

const jobApplication = createResource({
	url: 'lms.job.doctype.lms_job_application.lms_job_application.has_applied',
	method: 'GET',
	makeParams: () => ({ job: job.data?.name }),
})

const isPending = computed(() => job.loading && !job.data)

const loadingAnnouncement = useLoadingAnnouncement(
	() => job.loading,
	() => (job.data ? __('Job loaded') : '')
)

const applicantCount = computed(() => job.data?.applicants || 0)

const breadcrumbs = computed(() => [
	{
		label: __('Jobs'),
		route: { name: 'Jobs' },
	},
	{
		label: job.data?.job_title,
		route: { name: 'JobDetail', params: { job: job.data?.name } },
	},
])

const stopWatch = watch(
	() => [job.data?.name, user.data?.name],
	([jobName, userName]) => {
		if (jobName && userName) {
			jobApplication.submit()
			nextTick(() => stopWatch())
		}
	},
	{ immediate: true }
)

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
	if (!user.data?.name || !job.data) return false
	return user.data.name === job.data.owner || user.data?.is_moderator
})

usePageMeta(() => {
	return {
		title: job.data?.job_title,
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
