<template>
	<Dialog
		v-model:open="show"
		:title="ownReview ? __('Edit your review') : __('Write a Review')"
		size="xl"
		:actions="[
			{
				label: ownReview ? __('Save') : __('Submit'),
				variant: 'solid',
				onClick: ({ close }) => submitReview(close),
			},
		]"
	>
		<template #default>
			<div class="flex flex-col gap-4">
				<Rating v-model="review.rating" :label="__('Rating')" />
				<FormControl
					:label="__('Review')"
					type="textarea"
					v-model="review.review"
					:rows="5"
				/>
			</div>
		</template>
	</Dialog>
</template>
<script setup lang="ts">
import { Dialog, FormControl, toast, Rating } from 'frappe-ui'
import { useFrappePostCall, useFrappeMutation } from '@/data'
import type { FrappeError } from '@/data'
import { resourceErrorMessage } from '@/utils/resource'
import { reactive, watch } from 'vue'
import type { OwnCourseReview } from '@/types'

/** Writes the member's review of a course, or edits the one they wrote. */
const show = defineModel<boolean>()

const props = defineProps<{
	courseName: string
	ownReview?: OwnCourseReview | null
}>()

const emit = defineEmits<{ (e: 'saved'): void }>()

const review = reactive<{ review: string; rating: number }>({
	review: '',
	rating: 0,
})

// The Rating control is 0–5; the doctype stores a 0–1 fraction.
watch(
	show,
	(open) => {
		if (!open) return
		review.review = props.ownReview?.review || ''
		review.rating = Math.round((props.ownReview?.rating || 0) * 5)
	},
	{ immediate: true }
)

const fields = () => ({ review: review.review, rating: review.rating / 5 })

const { call: saveReview } = useFrappePostCall(
	'lms.lms.doctype.lms_course_review.lms_course_review.save_review'
)

const reviewSave = useFrappeMutation({
	run: () => saveReview({ course: props.courseName, ...fields() }),
	validate() {
		if (!review.rating) {
			return __('Please enter a rating.')
		}
	},
	onSuccess() {
		emit('saved')
	},
	onError(err: string | FrappeError) {
		toast.error(resourceErrorMessage(err, __('Error')))
	},
})

async function submitReview(close: () => void) {
	await reviewSave.run(undefined, { onSuccess: close })
}
</script>
