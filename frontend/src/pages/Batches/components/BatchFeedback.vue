<template>
	<div>
		<div class="text-lg-semibold text-ink-gray-9 mb-5">
			{{ __('Feedback') }}
		</div>
		<div v-if="!user.data?.can_review_assessments">
			<LoadError
				v-if="ownFeedback.error"
				compact
				:error="ownFeedback.error"
				@retry="ownFeedback.mutate()"
			/>
			<PanelSkeleton v-else-if="ownFeedback.data === undefined" kind="rows" />
			<div v-else>
				<div class="leading-5 mb-4 text-ink-gray-7">
					<div v-if="readOnly">
						{{ __('Thank you for providing your feedback.') }}
						<button
							type="button"
							@click="showFeedbackForm = !showFeedbackForm"
							:aria-expanded="showFeedbackForm"
							class="underline cursor-pointer"
						>
							{{ __('Click here') }}
						</button>
						{{ __('to view your feedback.') }}
					</div>
					<div v-else>
						{{ __('Help us improve by providing your feedback.') }}
					</div>
				</div>
				<div class="space-y-4" :class="showFeedbackForm ? 'block' : 'hidden'">
					<div class="space-y-4">
						<Rating
							v-for="key in ratingKeys"
							:key="key"
							v-model="feedback[key]"
							:label="__(convertToTitleCase(key))"
							:disabled="readOnly"
						/>
					</div>
					<FormControl
						v-model="feedback.feedback"
						type="textarea"
						:label="__('Feedback')"
						:required="true"
						:rows="9"
						:readonly="readOnly"
					/>
					<Button v-if="!readOnly" :loading="saving" @click="submitFeedback">
						{{ __('Submit Feedback') }}
					</Button>
				</div>
			</div>
		</div>

		<div v-else class="text-ink-gray-7 leading-5">
			{{ __('No feedback received yet.') }}
		</div>
	</div>
</template>
<script setup>
import { inject, reactive, ref, watch } from 'vue'
import { convertToTitleCase } from '@/utils'
import { Button, FormControl, Rating, toast } from 'frappe-ui'
import { useFrappeGetCall, useFrappePostCall, useFrappeMutation } from '@/data'

import LoadError from '@/components/LoadError.vue'
import PanelSkeleton from '@/components/Dashboard/PanelSkeleton.vue'

const user = inject('$user')
const ratingKeys = ['content', 'instructors', 'value']
const readOnly = ref(false)
const feedback = reactive({})
const showFeedbackForm = ref(true)

const props = defineProps({
	batch: {
		type: String,
		required: true,
	},
})

// Staff read every response on the admin dashboard; this is only the
// student's own.
const ownFeedback = reactive(
	useFrappeGetCall(
		() =>
			!user.data?.can_review_assessments
				? 'lms.lms.doctype.lms_batch_feedback.lms_batch_feedback.get_own_feedback'
				: null,
		() => ({ batch: props.batch }),
		undefined,
		{ persist: true }
	)
)

watch(
	() => ownFeedback.data?.message,
	(row) => {
		if (!row) return
		readOnly.value = true
		showFeedbackForm.value = false
		Object.keys(row).forEach((key) => {
			feedback[key] = ratingKeys.includes(key) ? row[key] * 5 : row[key]
		})
	},
	{ immediate: true }
)

const { call: saveFeedback, loading: saving } = useFrappePostCall(
	'lms.lms.doctype.lms_batch_feedback.lms_batch_feedback.submit_feedback'
)

const saveFeedbackMutation = useFrappeMutation({ run: saveFeedback })

const submitFeedback = () => {
	if (saving.value) return
	const ratings = Object.fromEntries(
		ratingKeys.map((key) => [key, (feedback[key] || 0) / 5])
	)
	saveFeedbackMutation.run(
		{
			batch: props.batch,
			feedback: feedback.feedback,
			...ratings,
		},
		{
			onSuccess: () => {
				ownFeedback.mutate()
				showFeedbackForm.value = false
				readOnly.value = true
			},
			onError: (error) => {
				toast.error(error.messages?.[0] || error.message)
			},
		}
	)
}
</script>
