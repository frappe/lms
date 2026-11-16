import { computed, onMounted, onUnmounted, ref } from 'vue'
import type { ComputedRef } from 'vue'

export interface UseQuizAntiCheatingOptions {
	isProctoringEligible: ComputedRef<boolean>
	proctoringRunning: ComputedRef<boolean>
	proctoringActive: ComputedRef<boolean>
	isSubmitting: () => boolean
	hasSubmissionReason: () => boolean
}

/**
 * Tracks window focus state during proctored quiz attempts and locks quiz
 * interaction whenever the learner moves focus outside the exam window.
 */
export function useQuizAntiCheating(options: UseQuizAntiCheatingOptions) {
	const {
		isProctoringEligible,
		proctoringRunning,
		proctoringActive,
		isSubmitting,
		hasSubmissionReason,
	} = options

	const isWindowFocused = ref(true)

	const examLocked = computed(
		() =>
			proctoringRunning.value &&
			proctoringActive.value &&
			!isWindowFocused.value
	)

	const handleWindowBlur = (): void => {
		if (
			isProctoringEligible.value &&
			proctoringRunning.value &&
			proctoringActive.value &&
			!isSubmitting() &&
			!hasSubmissionReason()
		) {
			isWindowFocused.value = false
		}
	}

	const handleWindowFocus = (): void => {
		isWindowFocused.value = true
	}

	const handleRefocus = (): void => {
		isWindowFocused.value = true
		window.focus?.()
	}

	const resetAntiCheating = (): void => {
		isWindowFocused.value = true
	}

	onMounted(() => {
		window.addEventListener('blur', handleWindowBlur)
		window.addEventListener('focus', handleWindowFocus)
	})

	onUnmounted(() => {
		window.removeEventListener('blur', handleWindowBlur)
		window.removeEventListener('focus', handleWindowFocus)
	})

	return {
		isWindowFocused,
		examLocked,
		handleWindowBlur,
		handleWindowFocus,
		handleRefocus,
		resetAntiCheating,
	}
}
