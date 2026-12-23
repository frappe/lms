<template>
	<NoPermission v-if="applications.error" />
	<ListPage
		v-else
		:breadcrumbs="breadcrumbs"
		layout="list"
		:columns="applicationColumns"
		:rows="applicantRows"
		:loading="applications.isValidating"
		:total-count="applications.data?.message.total ?? null"
		:has-next-page="
			applicantRows.length < (applications.data?.message.total || 0)
		"
		:list-options="{ showTooltip: false, selectable: false }"
		v-model:page-length="pageLength"
		:empty-name="__('Job Applications')"
		empty-icon="lucide-briefcase"
		:empty-title="emptyState?.title"
		:empty-description="emptyState?.description"
		@load-more="pageLength += PAGE_LENGTH"
	>
		<template #name>
			<span
				v-if="applications.data == null && !applications.error"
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
			<div v-if="column.key === 'full_name'" class="flex items-center gap-x-3">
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
	usePageMeta,
	toast,
} from 'frappe-ui'
import { computed, inject, ref, reactive, useId } from 'vue'
import { useFrappeGetCall, useFrappePostCall, useFrappeMutation } from '@/data'
import { InputLabel } from 'frappe-ui/experimental'
import { sessionStore } from '../stores/session'
import NoPermission from '@/components/NoPermission.vue'
import ListPage from '@/components/Layouts/pages/ListPage.vue'
import RichTextEditor from '@/components/RichTextEditor.vue'
import { openExternal } from '@/utils/openExternal'

const dayjs = inject('$dayjs')
const { brand } = sessionStore()
const showEmailModal = ref(false)
const messageLabelId = useId()
const selectedApplicant = ref(null)
const search = ref('')
const PAGE_LENGTH = 24
const pageLength = ref(PAGE_LENGTH)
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

const job = useFrappeGetCall(
	'lms.job.doctype.job_opportunity.job_opportunity.get_job_details',
	{ job: props.job }
)

const jobTitle = computed(() => job.data.value?.message?.job_title || '')

// Applicants come by name and username; their user IDs stay on the server.
const applications = reactive(
	useFrappeGetCall(
		'lms.job.doctype.lms_job_application.lms_job_application.get_applications',
		() => ({
			job: props.job,
			search: search.value,
			page_length: pageLength.value,
		}),
		undefined,
		{ onError: (err) => toast.error(err.messages?.[0] || err.message) }
	)
)

// The applicant's address is looked up on the server; this page never holds it.
const { call: emailApplicant } = useFrappePostCall(
	'lms.job.doctype.lms_job_application.lms_job_application.email_applicant'
)

const openEmailModal = (applicant) => {
	selectedApplicant.value = applicant
	emailForm.subject = __('Job Application for {0} - {1}').format(
		jobTitle.value,
		applicant.full_name
	)
	emailForm.message = ''
	showEmailModal.value = true
}

const emailApplicantMutation = useFrappeMutation({
	run: emailApplicant,
	validate() {
		if (!emailForm.subject) {
			return __('Subject is required')
		}
		if (!emailForm.message) {
			return __('Message is required')
		}
	},
})

const sendEmail = (close) => {
	return emailApplicantMutation.run(
		{
			application: selectedApplicant.value.name,
			subject: emailForm.subject,
			message: emailForm.message,
		},
		{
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

// The resume is the applicant's private file, so the server sends it to the poster.
const downloadResume = (application) => {
	openExternal(
		`/api/method/lms.job.doctype.lms_job_application.lms_job_application.download_resume?application=${encodeURIComponent(
			application
		)}`
	)
}

const getActionOptions = (row) => {
	const options = []
	if (row.resume) {
		options.push({
			label: __('View Resume'),
			icon: 'lucide-download',
			onClick: () => downloadResume(row.name),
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
	const count = applications.data?.message.total ?? 0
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

const applicantRows = computed(() =>
	(applications.data?.message.applications || []).map((application) => ({
		...application,
		applied_on: dayjs(application.creation).format('DD MMM YYYY'),
	}))
)

usePageMeta(() => {
	return {
		title: jobTitle.value
			? __('Applications - {0}').format(jobTitle.value)
			: __('Applications'),
		icon: brand.favicon,
	}
})
</script>
