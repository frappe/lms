import { reactive, ref } from 'vue'
import { toast } from 'frappe-ui'
import { useFrappeMutation, useFrappePostCall } from '@/data'
import type { FrappeError } from '@/data'
import type { QuizSubmissionResult } from '@/types'

export type SubmissionReason =
	'manual' | 'timer_expired' | 'max_violations' | 'browser_closed' | 'left_page'

interface Options {
	quizName: () => string
	isPreview: () => boolean
	payload: (reason: SubmissionReason) => Record<string, unknown>
	/** `isSameQuiz` is false when the component moved on to another quiz meanwhile. */
	onSaved: (isSameQuiz: boolean) => void
	onFailed: () => void
}

/** Sends the attempt, and knows whether a send is in flight. */
export function useQuizSubmission(options: Options) {
	const { call, loading } = useFrappePostCall<{
		message: QuizSubmissionResult
	}>('lms.lms.doctype.lms_quiz.lms_quiz.submit_quiz')
	const mutation = useFrappeMutation({ run: call })
	const quizSubmission = reactive({
		data: null as QuizSubmissionResult | null,
		loading,
	})

	// One promise for the submit in flight, from the moment it is asked for (the
	// request can be deferred by 500ms) until the server answers: true once saved.
	let submitting: Promise<boolean> | null = null
	let settle: ((saved: boolean) => void) | null = null
	// The template's view of `submitting`, which is not reactive.
	const isSubmitting = ref(false)

	const beginSubmitting = (): void => {
		if (submitting) return
		submitting = new Promise((resolve) => (settle = resolve))
		isSubmitting.value = true
	}

	const endSubmitting = (saved: boolean): void => {
		settle?.(saved)
		submitting = null
		settle = null
		isSubmitting.value = false
	}

	const send = (reason: SubmissionReason = 'manual'): void => {
		if (options.isPreview()) return endSubmitting(false)
		beginSubmitting()
		// The component is reused across lessons, so by the time the response lands
		// the quiz may have moved on, and progress would credit whatever lesson is open.
		const submitted = options.quizName()
		mutation.run(options.payload(reason), {
			onSuccess({ message }) {
				quizSubmission.data = message
				endSubmitting(true)
				options.onSaved(options.quizName() === submitted)
			},
			onError(err: FrappeError) {
				endSubmitting(false)
				options.onFailed()
				if (err.exc_type === 'MaximumAttemptsExceededError') {
					toast.error(__(err.messages?.[0] || err.message))
					setTimeout(() => window.location.reload(), 3000)
					return
				}
				// Never re-submit automatically: a failure can land after the server already
				// created the submission, and a second POST would spend another attempt.
				toast.error(
					__(
						err?.messages?.[0] || 'Could not submit the quiz. Please try again.'
					)
				)
			},
		})
	}

	return {
		quizSubmission,
		isSubmitting,
		inFlight: (): Promise<boolean> | null => submitting,
		beginSubmitting,
		endSubmitting,
		send,
	}
}
