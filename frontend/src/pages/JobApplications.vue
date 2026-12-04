<template>
	<ListPage
		:breadcrumbs="breadcrumbs"
		layout="list"
		:columns="applicationColumns"
		:rows="applicantRows"
		:loading="applications.list.loading"
		:total-count="totalApplications.data ?? null"
		:has-next-page="applications.hasNextPage"
		:list-options="{ showTooltip: false, selectable: false }"
		v-model:page-length="pageLength"
		:empty-name="__('Job Applications')"
		empty-icon="lucide-briefcase"
		:empty-title="emptyState?.title"
		:empty-description="emptyState?.description"
		@load-more="applications.next()"
	>
		<template #name>
			<span
				v-if="totalApplications.data == null && !totalApplications.error"
				class="relative inline-block w-32 motion-safe:animate-pulse"
				aria-hidden="true"
				data-testid="application-count-skeleton"
			>
				&nbsp;
				<span
					class="absolute inset-x-0 top-1/2 h-[0.7em] -translate-y-1/2 rounded-4 bg-surface-gray-3"
				/>
			</span>
			<template v-else>{{ applicationCountLabel }}</template>
		</template>

		<template #filters>
			<FormControl
				v-model="search"
				type="text"
				:placeholder="__('Search')"
				:aria-label="__('Search applications')"
			>
				<template #prefix>
					<span class="lucide-search size-4 text-ink-gray-5" />
				</template>
			</FormControl>
		</template>

		<template #cell="{ column, row, value }">
			<div
				v-if="column.key === 'full_name' && !users.data && !users.error"
				class="flex items-center gap-x-3 motion-safe:animate-pulse"
				aria-hidden="true"
				data-testid="applicant-skeleton"
			>
				<span class="size-5 shrink-0 rounded-full bg-surface-gray-2" />
				<span class="h-[0.7em] w-32 rounded-4 bg-surface-gray-2" />
			</div>
			<div
				v-else-if="column.key === 'full_name'"
				class="flex items-center gap-x-3"
			>
				<Avatar
					size="sm"
					:image="row['user_image']"
					:label="row['full_name']"
				/>
				<span class="truncate">{{ value }}</span>
			</div>
			<Dropdown
				v-else-if="column.key === 'actions'"
				:options="getActionOptions(row)"
			>
				<Button variant="ghost" :label="__('More actions')">
					<template #icon>
						<span class="lucide-more-horizontal size-4" />
					</template>
				</Button>
			</Dropdown>
			<div
				v-else-if="column.key === 'applied_on'"
				class="text-sm text-ink-gray-6"
			>
				{{ value }}
			</div>
			<div v-else>
				{{ value }}
			</div>
		</template>
	</ListPage>

	<Dialog
		v-model:open="showEmailModal"
		:title="__('Send Email to {0}').format(selectedApplicant?.full_name)"
		size="lg"
		:actions="[
			{
				label: __('Send'),
				variant: 'solid',
				onClick: ({ close }) => sendEmail(close),
			},
		]"
	>
		<div class="space-y-4">
			<FormControl
				v-model="emailForm.subject"
				:label="__('Subject')"
				:placeholder="__('Enter email subject')"
				required
			/>
			<div>
				<InputLabel
					:id="messageLabelId"
					:label="__('Message')"
					class="mb-1.5"
				/>
				<RichTextEditor
					:ariaLabelledby="messageLabelId"
					:content="emailForm.message"
					@change="(val) => (emailForm.message = val)"
					:editable="true"
					:fixedMenu="true"
					minHeight="7rem"
				/>
			</div>
		</div>
	</Dialog>
</template>

<script setup>
import {
	Avatar,
	Button,
	Dialog,
	Dropdown,
	FormControl,
	createResource,
	createListResource,
	usePageMeta,
	toast,
} from 'frappe-ui'
import { computed, inject, ref, reactive, useId, watch } from 'vue'
import { InputLabel } from 'frappe-ui/experimental'
import { sessionStore } from '../stores/session'
import ListPage from '@/components/Layouts/pages/ListPage.vue'
import RichTextEditor from '@/components/RichTextEditor.vue'
import { openExternal } from '@/utils/openExternal'
import { submitResource } from '@/utils/resource'

const dayjs = inject('$dayjs')
const { brand } = sessionStore()
const showEmailModal = ref(false)
const messageLabelId = useId()
const selectedApplicant = ref(null)
const search = ref('')
const pageLength = ref(24)
const emailForm = reactive({
	subject: '',
	message: '',
})

const props = defineProps({
	job: {
		type: String,
		required: true,
	},
})

const applications = createListResource({
	doctype: 'LMS Job Application',
	fields: ['name', 'creation', 'resume'],
	filters: {
		job: props.job,
	},
	pageLength: 24,
	auto: true,
})

const job = createResource({
	url: 'lms.lms.api.get_job_details',
	params: { job: props.job },
	auto: true,
})

const jobTitle = computed(() => job.data?.job_title || '')

watch(pageLength, (value) => {
	applications.pageLength = value
	applications.reload()
})

const users = createResource({
	url: 'lms.lms.api.get_application_users',
	makeParams: () => ({
		applications: (applications.data || []).map((a) => a.name),
	}),
})

watch(
	() => applications.data,
	(rows) => {
		if (rows?.length) users.submit()
	}
)

const totalApplications = createResource({
	url: 'frappe.client.get_count',
	params: {
		doctype: 'LMS Job Application',
		filters: {
			job: props.job,
		},
	},
	auto: true,
	cache: ['totalApplications', props.job],
	onError(err) {
		toast.error(err.messages?.[0] || err.message)
		console.error('Error fetching total applications:', err)
	},
})

watch(search, () => {
	let filters = {
		job: props.job,
		user: ['like', `%${search.value}%`],
	}
	applications.update({
		filters: filters,
	})
	applications.reload()
	totalApplications.update({
		filters: filters,
	})
	totalApplications.reload()
})

// The applicant's address is looked up on the server; this page never holds it.
const emailResource = createResource({
	url: 'lms.lms.api.send_job_application_email',
	makeParams() {
		return {
			application: selectedApplicant.value.name,
			subject: emailForm.subject,
			message: emailForm.message,
		}
	},
})

const openEmailModal = (applicant) => {
	selectedApplicant.value = applicant
	emailForm.subject = __('Job Application for {0} - {1}').format(
		jobTitle.value,
		applicant.full_name
	)
	emailForm.message = ''
	showEmailModal.value = true
}

const sendEmail = (close) => {
	return submitResource(
		emailResource,
		{},
		{
			validate() {
				if (!emailForm.subject) {
					return __('Subject is required')
				}
				if (!emailForm.message) {
					return __('Message is required')
				}
			},
			onSuccess: () => {
				toast.success(__('Email sent successfully'))
				close()
			},
			onError: (err) => {
				toast.error(err.messages?.[0] || err.message)
			},
		}
	)
}

const downloadResume = (resumeUrl) => {
	openExternal(resumeUrl)
}

const getActionOptions = (row) => {
	const options = []
	if (row.resume) {
		options.push({
			label: __('View Resume'),
			icon: 'lucide-download',
			onClick: () => downloadResume(row.resume),
		})
	}
	options.push({
		label: __('Send Email'),
		icon: 'lucide-mail',
		onClick: () => openEmailModal(row),
	})
	return options
}

// Only the job's poster and moderators reach this page.
const emptyState = {
	title: __('No applications yet'),
	description: __(
		'People who apply to this job show up here. Share the job link to reach more applicants.'
	),
}

const breadcrumbs = computed(() => [
	{ label: __('Jobs'), route: { name: 'Jobs' } },
	{
		label: jobTitle.value,
		route: { name: 'JobDetail', params: { job: props.job } },
	},
	{ label: __('Applications') },
])

const applicationCountLabel = computed(() => {
	const count = totalApplications.data ?? 0
	return count === 1
		? __('1 application')
		: __('{0} applications').format(count)
})

const applicationColumns = computed(() => {
	return [
		{
			label: __('Full Name'),
			key: 'full_name',
			width: 6,
			icon: 'lucide-user',
		},
		{
			label: __('Applied On'),
			key: 'applied_on',
			width: 2,
			icon: 'lucide-calendar',
		},
		{
			label: '',
			key: 'actions',
			width: 1,
			align: 'left',
			kind: 'actions',
		},
	]
})

const applicantRows = computed(() => {
	if (!applications.data) return []
	const userMap = Object.fromEntries(
		(users.data || []).map((u) => [u.application, u])
	)
	return applications.data.map((application) => {
		const user = userMap[application.name] || {}
		return {
			...application,
			user_image: user.user_image,
			full_name: user.full_name,
			applied_on: dayjs(application.creation).format('DD MMM YYYY'),
		}
	})
})

usePageMeta(() => {
	return {
		title: jobTitle.value
			? __('Applications - {0}').format(jobTitle.value)
			: __('Applications'),
		icon: brand.favicon,
	}
})
</script>
