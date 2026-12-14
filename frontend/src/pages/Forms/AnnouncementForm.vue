<template>
	<FormShell
		:title="__('New Announcement')"
		size="xl"
		:loading="loadingBatch || failedBatch"
		:message="refusal"
		@close="close"
	>
		<template #loading>
			<FormLoadState
				kind="announcement"
				:failed="failedBatch && !loadingBatch"
				class="min-h-[27.75rem]"
				@retry="batch.reload().catch(() => {})"
			/>
		</template>
		<template #default>
			<div data-testid="announcement-fields" class="min-h-[27.75rem]">
				<FormLayout v-model:doc="doc" :layout="layout" />
			</div>
		</template>
		<template #actions>
			<HeaderButton
				data-testid="announcement-save"
				:label="__('Send')"
				variant="solid"
				:loading="sending"
				@click="makeAnnouncement()"
			/>
		</template>
	</FormShell>
</template>
<script setup>
import { toast } from 'frappe-ui'
import { useFrappePostCall, useFrappeMutation } from '@/data'
import { FormLayout, CommitKey, NO_COMMIT } from '@framework/ui/FormLayout'
import { computed, inject, provide, ref } from 'vue'
import { useRoute } from 'vue-router'
import FormShell from '@/components/FormShell.vue'
import FormLoadState from '@/components/FormLoadState.vue'
import HeaderButton from '@/components/HeaderButton.vue'
import RichTextEditorField from '@/components/FormLayout/RichTextEditorField.vue'
import {
	batchRouteLocation,
	useBatchDetails,
} from '@/composables/useBatchForms'
import { useFormRoute } from '@/composables/useFormRoute'

const props = defineProps({
	batchName: {
		type: String,
		required: true,
	},
})

// A create dialog whose fields commit to nothing per field — the Save button
// reads `doc` and submits it whole, so there is no per-field script to run.
provide(CommitKey, NO_COMMIT)

const user = inject('$user')
const route = useRoute()
const readOnlyMode = window.read_only_mode

// C2: close()'s pop branch restores the hash by itself; its deep-link branch
// replaces to this literal location, so the tab hash has to be carried here or
// a close lands on the bare path and silently resets the page to tab 0.
const { close } = useFormRoute(
	batchRouteLocation('BatchDetail', props.batchName, route.hash)
)

// Parent context a URL cannot carry: the student list, used both as the BCC
// recipients and as the form's own precondition.
//
// There is no list key to revalidate, unlike the create forms elsewhere in
// this cycle: this sends a Communication through frappe.core...email.make
// rather than inserting a row, so there is no list row for a shared instance
// to make appear. The Announcements tab reads its own resource and, exactly as
// before this conversion, is not refreshed by a send.
const batch = useBatchDetails(() => props.batchName)

const loadingBatch = computed(() => !batch.data && batch.loading)
const failedBatch = computed(() => !batch.data && Boolean(batch.error))

const isAdmin = computed(() =>
	Boolean(user.data?.is_moderator || batch.data?.can_manage)
)

// Lifted off BatchDetail.vue's "Make Announcement" button, which renders only
// for an admin outside read-only mode and disables itself with no students.
//
// UX gate, not an authorization boundary — the server-side permission check on
// Communication is.
const refusal = computed(() => {
	if (readOnlyMode) return __('This site is in read-only mode.')
	if (!isAdmin.value)
		return __('You are not permitted to make an announcement for this batch.')
	if (!batch.data?.student_count)
		return __('Add students to the batch to make an announcement')
	return null
})

const doc = ref({
	subject: '',
	announcement: '',
})

const layout = [
	{
		sections: [
			{
				columns: [
					{
						fields: [
							{
								fieldname: 'subject',
								fieldtype: 'Data',
								label: __('Subject'),
								reqd: true,
							},
							{
								fieldname: 'announcement',
								fieldtype: 'Text Editor',
								label: __('Announcement'),
								reqd: true,
								ui: {
									component: RichTextEditorField,
									props: {
										fixedMenu: true,
										minHeight: '200px',
									},
								},
							},
						],
					},
				],
			},
		],
	},
]

// The students are BCC'd on the server; this form never holds their addresses.
const { call: sendAnnouncement, loading: sending } = useFrappePostCall(
	'lms.lms.batches.announcements.send_batch_announcement'
)

const sendAnnouncementMutation = useFrappeMutation({
	run: sendAnnouncement,
	validate() {
		if (!batch.data?.student_count) {
			return __('No students in this batch')
		}
		if (!doc.value.subject) {
			return __('Subject is required')
		}
		if (!doc.value.announcement) {
			return __('Announcement is required')
		}
	},
})

const makeAnnouncement = () => {
	if (refusal.value) return
	sendAnnouncementMutation.run(
		{
			batch: props.batchName,
			subject: doc.value.subject,
			content: doc.value.announcement,
		},
		{
			onSuccess() {
				close()
				toast.success(
					__('Announcement is being sent to the students of this batch')
				)
			},
			onError(err) {
				toast.error(__(err.messages?.[0] || err))
			},
		}
	)
}
</script>
