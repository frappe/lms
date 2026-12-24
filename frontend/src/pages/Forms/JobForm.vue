<template>
	<div class="">
		<h1 class="sr-only">
			{{ jobName == 'new' ? __('New Job') : savedJob?.job_title }}
		</h1>
		<PageHeader :breadcrumbs="breadcrumbs">
			<template #actions>
				<Badge v-if="isDirty" theme="amber">
					{{ __('Not Saved') }}
				</Badge>
				<ShortcutTooltip :label="__('Save')" combo="Mod+S" :disabled="isMobile">
					<HeaderButton
						:label="__('Save')"
						variant="solid"
						:loading="isSaving"
						@click="saveJob()"
					/>
				</ShortcutTooltip>
			</template>
		</PageHeader>
		<span class="sr-only" role="status">{{ loadingAnnouncement }}</span>
		<SkeletonLoader v-if="isPending" variant="form" />
		<div v-else class="">
			<div class="grid grid-cols-1 gap-5 px-5 @4xl:grid-cols-[70%,30%]">
				<div class="space-y-5 pt-5">
					<h2 class="text-ink-gray-9 font-semibold">
						{{ __('Job Details') }}
					</h2>
					<div class="grid grid-cols-1 gap-5 @lg:grid-cols-3">
						<FormControl
							v-model="job.job_title"
							:label="__('Title')"
							:required="true"
						/>
						<FormControl
							v-model="job.type"
							:label="__('Type')"
							type="select"
							:options="jobTypes"
							:placeholder="__('Select option')"
							:required="true"
						/>
						<FormControl
							v-model="job.work_mode"
							:label="__('Work Mode')"
							type="select"
							:options="workModes"
							:placeholder="__('Select option')"
							:required="true"
						/>
					</div>
					<div class="mb-4 space-y-1.5">
						<InputLabel
							:id="descriptionLabelId"
							:label="__('Description')"
							:required="true"
						/>
						<RichTextEditor
							:ariaLabelledby="descriptionLabelId"
							:content="job.description"
							@change="(val) => (job.description = val)"
							:editable="true"
							:fixedMenu="true"
							minHeight="20rem"
							maxHeight="70vh"
						/>
					</div>
				</div>
				<div class="border-t lg:border-s lg:border-t-0 lg:h-[93vh]">
					<div v-if="jobName != 'new'" class="py-5 lg:p-5 space-y-5 border-b">
						<FormControl
							v-model="job.status"
							:label="__('Status')"
							type="select"
							:options="jobStatuses"
							:placeholder="__('Select option')"
							:required="true"
						/>
					</div>
					<div class="py-5 lg:p-5 space-y-5 border-b">
						<h2 class="text-ink-gray-9 font-semibold">
							{{ __('Location') }}
						</h2>
						<FormControl
							v-model="job.location"
							:label="__('City')"
							:required="true"
						/>
						<Link
							v-model="job.country"
							doctype="Country"
							:label="__('Country')"
							:required="true"
						/>
					</div>
					<div class="py-5 lg:p-5 space-y-5">
						<h2 class="text-ink-gray-9 font-semibold">
							{{ __('Company Details') }}
						</h2>
						<FormControl
							v-model="job.company_name"
							:label="__('Company Name')"
							class="mb-4"
							:required="true"
						/>
						<FormControl
							v-model="job.company_website"
							:label="__('Company Website')"
							:required="true"
						/>
						<FormControl
							v-model="job.company_email_address"
							:label="__('Company Email Address')"
							class="mb-4"
							:required="true"
						/>
						<Uploader
							v-model="job.company_logo"
							:label="__('Company Logo')"
							:required="true"
						/>
					</div>
				</div>
			</div>
		</div>
	</div>
</template>
<script setup>
import { Badge, FormControl, usePageMeta, toast } from 'frappe-ui'
import { useFrappeGetCall, useFrappePostCall, useFrappeMutation } from '@/data'
import { computed, inject, onMounted, reactive, ref, useId, watch } from 'vue'
import { sessionStore } from '@/stores/session'
import { useRouter } from 'vue-router'
import { sanitizeOnWrite } from '@/utils/sanitizeOnWrite'
import { useScreenSize } from '@/utils/composables'
import Link from '@/components/Controls/Link.vue'
import Uploader from '@/components/Controls/Uploader.vue'
import PageHeader from '@/components/Layouts/pages/PageHeader.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import ShortcutTooltip from '@/components/ShortcutTooltip.vue'
import {
	useKeyboardShortcuts,
	saveShortcut,
} from '@/composables/useKeyboardShortcuts'
import RichTextEditor from '@/components/RichTextEditor.vue'
import { InputLabel } from 'frappe-ui/experimental'

import { useLoadingAnnouncement } from '@/utils/a11y'
import SkeletonLoader from '@/components/SkeletonLoader.vue'

const user = inject('$user')
const router = useRouter()
const { brand } = sessionStore()
const { isMobile } = useScreenSize()
const descriptionLabelId = useId()
const isDirty = ref(false)
const originalJobData = ref(null)

const props = defineProps({
	jobName: {
		type: String,
		default: 'new',
	},
})

onMounted(() => {
	if (!user.data) {
		router.push({
			name: 'Jobs',
		})
	}
})

useKeyboardShortcuts({
	ignoreTyping: false,
	shortcuts: [saveShortcut(() => saveJob())],
})

const job = reactive({
	job_title: '',
	type: '',
	work_mode: '',
	location: '',
	country: '',
	status: 'Open',
	description: '',
	company_name: '',
	company_website: '',
	company_email_address: '',
	company_logo: '',
})

// Answers only the job's poster or a Moderator; anyone else goes back to Jobs.
const jobDetails = useFrappeGetCall(
	props.jobName != 'new'
		? 'lms.job.doctype.job_opportunity.job_opportunity.get_job_form'
		: null,
	{ job: props.jobName },
	undefined,
	{
		onError(err) {
			toast.error(err.messages?.[0] || err)
			router.push({ name: 'Jobs' })
		},
	}
)
const savedJob = computed(() => jobDetails.data.value?.message)

// The form edits a copy; the fetched job stays as the server sent it.
watch(
	savedJob,
	(data) => {
		if (!data) return
		Object.assign(job, data)
		originalJobData.value = JSON.parse(JSON.stringify(data))
	},
	{ immediate: true }
)

watch(
	job,
	() => {
		isDirty.value = Object.keys(job).some((key) => {
			return job[key] != originalJobData.value?.[key]
		})
	},
	{ deep: true }
)

const isPending = jobDetails.isLoading

const loadingAnnouncement = useLoadingAnnouncement(
	() => jobDetails.isValidating.value,
	() => (savedJob.value ? __('Job loaded') : '')
)

const { call: saveJobOpportunity, loading: isSaving } = useFrappePostCall(
	'lms.job.doctype.job_opportunity.job_opportunity.save_job_opportunity'
)

const JOB = 'lms.job.doctype.job_opportunity.job_opportunity'
const saveJobOpportunityMutation = useFrappeMutation({
	run: saveJobOpportunity,
	refreshes: [
		[`${JOB}.get_job_opportunities`],
		[`${JOB}.get_job_opportunities_count`],
		[`${JOB}.get_job_details`],
	],
})

const saveJob = () => {
	if (isSaving.value) return
	validateJobFields()
	return saveJobOpportunityMutation.run(
		{ job: props.jobName, details: { ...job } },
		{
			onSuccess({ message: name }) {
				router.push({ name: 'JobDetail', params: { job: name } })
			},
			onError(err) {
				toast.error(err.messages?.[0] || err)
				console.error(err)
			},
		}
	)
}

const validateJobFields = () => {
	Object.keys(job).forEach((key) => {
		if (typeof job[key] === 'string') {
			job[key] = sanitizeOnWrite(job[key])
		}
	})
}

const jobTypes = computed(() => {
	return [
		{ label: __('Full Time'), value: 'Full Time' },
		{ label: __('Part Time'), value: 'Part Time' },
		{ label: __('Contract'), value: 'Contract' },
		{ label: __('Freelance'), value: 'Freelance' },
	]
})

const workModes = computed(() => {
	return [
		{ label: __('On site'), value: 'On-site' },
		{ label: __('Hybrid'), value: 'Hybrid' },
		{ label: __('Remote'), value: 'Remote' },
	]
})

const jobStatuses = computed(() => {
	return [
		{ label: __('Open'), value: 'Open' },
		{ label: __('Closed'), value: 'Closed' },
	]
})

const breadcrumbs = computed(() => {
	let crumbs = [
		{
			label: __('Jobs'),
			route: { name: 'Jobs' },
		},
		{
			label: props.jobName == 'new' ? __('New Job') : savedJob.value?.job_title,
			route:
				props.jobName == 'new'
					? {}
					: { name: 'JobDetail', params: { job: props.jobName } },
		},
	]
	return crumbs
})

usePageMeta(() => {
	return {
		title: props.jobName == 'new' ? __('New Job') : savedJob.value?.job_title,
		icon: brand.favicon,
	}
})
</script>
