<template>
	<Dialog v-model:open="show" :title="__('Contact Us')" size="md">
		<template #default>
			<div class="flex flex-col gap-4">
				<FormControl
					v-model="subject"
					:label="__('Subject')"
					type="text"
					:required="true"
				/>
				<div class="space-y-1.5">
					<InputLabel
						:id="messageLabelId"
						:label="__('Message')"
						:required="true"
					/>
					<RichTextEditor
						:ariaLabelledby="messageLabelId"
						:fixedMenu="true"
						@change="(val) => (message = val)"
						minHeight="200px"
					/>
				</div>
			</div>
		</template>
		<template #actions="{ close }">
			<div class="pb-5 float-end">
				<Button variant="solid" :loading="sending" @click="sendMail(close)">
					{{ __('Send') }}
				</Button>
			</div>
		</template>
	</Dialog>
</template>
<script setup lang="ts">
import { Button, Dialog, FormControl, toast } from 'frappe-ui'
import { useFrappePostCall, useFrappeMutation } from '@/data'
import { ref, useId } from 'vue'
import { InputLabel } from 'frappe-ui/experimental'
import { resourceErrorMessage } from '@/utils/resource'
import RichTextEditor from '@/components/RichTextEditor.vue'

const messageLabelId = useId()

const show = defineModel<boolean>({ required: true, default: false })
const subject = ref('')
const message = ref('')

/* Sent server-side so the recipient comes from LMS Settings rather than the
   request, and so an image pasted into the message is embedded into the mail
   itself. Its upload is private, and a /private/files/ URL in an email is
   served to nobody. */
const { call: sendContactUsEmail, loading: sending } = useFrappePostCall(
	'lms.lms.doctype.lms_settings.lms_settings.send_contact_us_email'
)

const sendMailCall = useFrappeMutation({
	run: () =>
		sendContactUsEmail({ subject: subject.value, content: message.value }),
	onSuccess() {
		toast.success(__('Email sent successfully'))
		subject.value = ''
		message.value = ''
	},
	onError(error) {
		// The dialog stays open: the message is worth keeping when the
		// failure is something the sender can fix.
		toast.error(resourceErrorMessage(error, __('Failed to send email')))
	},
})

const sendMail = (close: Function) => {
	if (sending.value) return
	sendMailCall.run(undefined, { onSuccess: () => close() })
}
</script>
