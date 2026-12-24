<template>
	<Dialog v-model:open="show" bare>
		<section v-if="step === 'reasons'" class="px-4 pb-6 pt-5 sm:px-6">
			<header class="mb-5 flex items-start justify-between gap-2">
				<div class="flex flex-col gap-1.5">
					<h3 class="text-2xl-semibold leading-6 text-ink-gray-8">
						{{ content.title }}
					</h3>
					<p class="text-p-base text-ink-gray-6">
						{{ content.description }}
					</p>
				</div>
				<Button
					variant="ghost"
					icon="lucide-x"
					:aria-label="__('Close')"
					@click="show = false"
				/>
			</header>

			<div class="flex flex-col gap-4">
				<ul
					class="flex flex-col divide-y divide-outline-gray-1 overflow-hidden rounded-5 border border-outline-gray-2"
				>
					<li v-for="(reason, i) in content.reasons" :key="reason.value">
						<label
							class="flex cursor-pointer items-center gap-2.5 px-3 py-2 text-sm transition-colors"
							:class="
								picked.includes(reason.value)
									? 'text-ink-gray-9'
									: 'text-ink-gray-6 hover:text-ink-gray-9'
							"
						>
							<Checkbox
								:model-value="picked.includes(reason.value)"
								@update:model-value="toggle(reason.value)"
							/>
							<span class="flex-1">{{ reason.label }}</span>
							<span class="text-xs tabular-nums text-ink-gray-4">
								{{ i + 1 }}
							</span>
						</label>
					</li>
				</ul>

				<Textarea
					v-model="note"
					:rows="3"
					:placeholder="content.notePlaceholder"
				/>

				<div class="flex flex-col gap-1.5">
					<Checkbox v-model="contact" :label="content.contactLabel" />
					<p v-if="contact" class="ps-6 text-p-sm text-ink-gray-6">
						{{ content.contactHint }}
					</p>
				</div>
			</div>

			<footer class="mt-6 flex items-center justify-between gap-2">
				<Button
					v-if="reportsIssue && support.data === false"
					icon-right="lucide-arrow-up-right"
					:label="content.supportLinkLabel"
					href="https://support.frappe.io"
				/>
				<span v-else class="flex items-center gap-1.5 text-xs text-ink-gray-4">
					<KeyboardShortcut combo="Mod+Enter" bg />
					{{ emailsIssue ? __('to continue') : __('to send') }}
				</span>
				<Button
					variant="solid"
					:label="emailsIssue ? __('Next') : content.submitLabel"
					:disabled="!canSend"
					:loading="sending"
					@click="next"
				/>
			</footer>
		</section>

		<section v-else-if="step === 'issue'" class="px-4 pb-6 pt-5 sm:px-6">
			<header class="mb-5 flex items-start justify-between gap-2">
				<div class="flex flex-col gap-1.5">
					<h3 class="text-2xl-semibold leading-6 text-ink-gray-8">
						{{ content.issueTitle }}
					</h3>
					<p class="text-p-base text-ink-gray-6">
						{{ content.issueHint }}
					</p>
				</div>
				<Button
					variant="ghost"
					icon="lucide-x"
					:aria-label="__('Close')"
					@click="show = false"
				/>
			</header>

			<RichTextEditor
				:content="issue"
				:fixedMenu="true"
				:uploadArgs="{ private: true }"
				minHeight="200px"
				maxHeight="18rem"
				:placeholder="content.issuePlaceholder"
				:ariaLabel="content.issueTitle"
				@change="(value) => (issue = value)"
			/>

			<footer class="mt-6 flex items-center justify-between gap-2">
				<Button :label="__('Back')" @click="step = 'reasons'" />
				<Button
					variant="solid"
					:label="content.issueSubmitLabel"
					:disabled="!hasIssue"
					:loading="sending"
					@click="submit"
				/>
			</footer>
		</section>

		<section
			v-else
			class="flex flex-col items-center gap-5 px-6 py-8 text-center"
			role="status"
		>
			<CircleCheck
				class="size-12 text-ink-gray-8"
				:stroke-width="1.5"
				aria-hidden="true"
			/>
			<div class="flex flex-col gap-1.5">
				<h3 class="text-2xl-semibold text-ink-gray-9">
					{{ content.thanksTitle }}
				</h3>
				<p class="text-p-base text-ink-gray-6">
					{{
						issueEmailed
							? content.thanksIssueDescription
							: contact
							? content.thanksContactDescription
							: content.thanksDescription
					}}
				</p>
			</div>
			<Button :label="__('Done')" @click="show = false" />
		</section>
	</Dialog>
</template>

<script setup lang="ts">
import {
	Button,
	Checkbox,
	Dialog,
	KeyboardShortcut,
	Textarea,
	toast,
} from 'frappe-ui'
import { useEventListener } from '@vueuse/core'
import { CircleCheck } from 'lucide-vue-next'
import { computed, reactive, ref } from 'vue'
import { useTelemetry } from '@framework/ui/telemetry/index'
import { useFrappe, useFrappeGetCall } from '@/data'
import RichTextEditor from '@/components/RichTextEditor.vue'
import { resourceErrorMessage } from '@/utils/resource'
import type { TrialFeedbackContent } from '@/utils/trialFeedback'

const props = defineProps<{ content: TrialFeedbackContent }>()
const show = defineModel<boolean>({ default: false })
const { capture } = useTelemetry()

const picked = ref<string[]>([])
const note = ref('')
const contact = ref(false)
const issue = ref('')
const sending = ref(false)
const step = ref<'reasons' | 'issue' | 'sent'>('reasons')
const issueEmailed = ref(false)

const { call } = useFrappe()
const supportCall = useFrappeGetCall<{ message: boolean }>(
	'lms.lms.trial_feedback.can_email_support'
)
const support = reactive({
	data: computed(() => supportCall.data.value?.message),
})

const reportsIssue = computed(() =>
	props.content.reasons.some(
		(reason) => reason.reportsIssue && picked.value.includes(reason.value)
	)
)
const emailsIssue = computed(() => reportsIssue.value && support.data === true)

const canSend = computed(
	() => picked.value.length || note.value.trim() || contact.value
)

// A pasted screenshot alone is a description too
const hasIssue = computed(
	() =>
		/<img/.test(issue.value) ||
		!!issue.value
			.replace(/<[^>]*>/g, '')
			.replace(/&nbsp;/g, ' ')
			.trim()
)

function toggle(reason: string) {
	picked.value = picked.value.includes(reason)
		? picked.value.filter((r) => r !== reason)
		: [...picked.value, reason]
}

useEventListener(window, 'keydown', onKey)

// Mod+Enter moves on; number keys toggle a reason, except while typing
function onKey(event: KeyboardEvent) {
	if (step.value === 'sent') return
	if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
		event.preventDefault()
		return step.value === 'issue' ? submit() : next()
	}
	const reason = props.content.reasons[Number(event.key) - 1]?.value
	const typing = (event.target as HTMLElement).closest?.(
		'textarea, input[type="text"], [contenteditable="true"]'
	)
	if (step.value !== 'reasons' || !reason || typing) return
	if (event.metaKey || event.ctrlKey) return
	event.preventDefault()
	toggle(reason)
}

function next() {
	if (!canSend.value) return
	if (emailsIssue.value) step.value = 'issue'
	else submit()
}

// The support email is the only step that can fail the send, and it goes first, so a
// retry repeats nothing. Frappe's sales CRM gets the feedback through the framework
// where it has frappe/frappe#49220; Pulse always gets it, as before that existed.
async function submit() {
	if (sending.value || (emailsIssue.value && !hasIssue.value)) return
	const feedback = {
		reasons: picked.value,
		note: note.value.trim(),
		contact_requested: contact.value,
	}
	sending.value = true
	if (emailsIssue.value) {
		try {
			await call.post('lms.lms.trial_feedback.email_support', {
				issue: issue.value,
			})
		} catch (error) {
			toast.error(
				resourceErrorMessage(
					error,
					__('Could not email Frappe support. Try again.')
				)
			)
			sending.value = false
			return
		}
		issueEmailed.value = true
	}
	await call
		.post(
			'frappe.integrations.frappe_providers.trial_feedback.submit_trial_feedback',
			{ ...feedback, app: 'lms' }
		)
		.catch(() => {})
	capture('trial_feedback', feedback)
	sending.value = false
	step.value = 'sent'
}
</script>
