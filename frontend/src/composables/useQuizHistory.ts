import { computed, reactive, ref, watch } from 'vue'
import { useFrappeGetCall } from '@/data'
import type { QuizAttempt, QuizDetails } from '@/types'

/** The learner's past submissions of a quiz, and what they leave of its attempt limit. */
export function useQuizHistory(
	quiz: () => QuizDetails | null,
	isPreview: () => boolean
) {
	// Asked for once the quiz keeps attempts (a limit, or a shown history); null until then and after a switch.
	const attemptsOf = ref<string | null>(null)
	const read = useFrappeGetCall<{ message: QuizAttempt[] }>(
		() =>
			attemptsOf.value
				? 'lms.lms.doctype.lms_quiz_submission.lms_quiz_submission.get_own_attempts'
				: null,
		() => ({ quiz: attemptsOf.value }),
		undefined,
		{ keepPreviousData: false }
	)

	const keepsAttempts = () =>
		!!(quiz()?.max_attempts || quiz()?.show_submission_history)

	const attempts = reactive({
		data: computed(() => read.data.value?.message),
		error: read.error,
		loading: read.isValidating,
		reload: () => {
			const name = keepsAttempts() ? (quiz()?.name ?? null) : null
			if (name && attemptsOf.value === name) read.mutate()
			else attemptsOf.value = name
		},
		reset: () => (attemptsOf.value = null),
	})

	const used = computed(() => attempts.data?.length ?? 0)
	const maxAttempts = computed(() => quiz()?.max_attempts ?? 0)

	const attemptsLeft = computed(() =>
		maxAttempts.value ? Math.max(maxAttempts.value - used.value, 0) : null
	)
	// Start and the count wait for the attempts, or a used-up quiz would offer Start
	// until they load. A preview loads the author's own, which say nothing.
	const attemptsReady = computed(
		() => isPreview() || !maxAttempts.value || attempts.data != null
	)
	const attemptsUnknown = computed(
		() => !attemptsReady.value && !!attempts.error
	)
	// A preview submits nothing, so the author's own attempts never use it up.
	const attemptsExhausted = computed(
		() => !isPreview() && !!maxAttempts.value && used.value >= maxAttempts.value
	)
	const attemptsRemain = computed(
		() => !maxAttempts.value || used.value < maxAttempts.value
	)

	return {
		attempts,
		attemptsLeft,
		attemptsReady,
		attemptsUnknown,
		attemptsExhausted,
		attemptsRemain,
	}
}
