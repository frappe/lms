import { computed, onUnmounted, ref, watch } from 'vue'
import type { ComputedRef, Ref } from 'vue'
import { useFullscreen } from '@vueuse/core'
import {
	currentFullscreenElement,
	FULLSCREEN_EXIT_GRACE_MS,
	isFullscreenSupported,
} from '@/utils/proctoring'

export interface UseQuizFullscreenOptions {
	quizContainer: Ref<HTMLElement | null>
	isEnforced: ComputedRef<boolean>
	isQuizInProgress: ComputedRef<boolean>
	isProctoringActive: ComputedRef<boolean>
	onViolation: (eventType: string) => void
}

/**
 * Manages Zen Mode container-isolated full-screen enforcement for LMS quizzes,
 * including entry validation, exit warning state, and proctoring grace-period
 * violation tracking.
 */
export function useQuizFullscreen(options: UseQuizFullscreenOptions) {
	const {
		quizContainer,
		isEnforced,
		isQuizInProgress,
		isProctoringActive,
		onViolation,
	} = options

	const {
		isFullscreen: isFullscreenActive,
		enter: enterFullscreen,
		exit: exitFullscreen,
	} = useFullscreen(quizContainer, { autoExit: true })

	const showFullscreenWarning = ref(false)
	const fullscreenEntryFailed = ref(false)
	const fullscreenUnsupported = ref(false)
	let fullscreenGraceTimer: ReturnType<typeof setTimeout> | null = null

	const fullscreenTeleportTarget = computed(() =>
		isFullscreenActive.value && quizContainer.value
			? quizContainer.value
			: 'body'
	)

	const clearGraceTimer = (): void => {
		if (fullscreenGraceTimer) {
			clearTimeout(fullscreenGraceTimer)
			fullscreenGraceTimer = null
		}
	}

	/**
	 * Exits full-screen mode only when this quiz container owns the active
	 * full-screen element so inline quizzes never close a parent Lesson Zen Mode.
	 */
	const exitFullscreenSafe = async (): Promise<void> => {
		clearGraceTimer()
		showFullscreenWarning.value = false

		const activeEl = currentFullscreenElement()
		const containerOwnsFullscreen =
			quizContainer.value !== null && activeEl === quizContainer.value
		const vueuseOwnsWithoutForeignEl = isFullscreenActive.value && !activeEl

		if (!containerOwnsFullscreen && !vueuseOwnsWithoutForeignEl) {
			return
		}

		try {
			if (isFullscreenActive.value) {
				await exitFullscreen()
			}
		} catch (e) {
			console.warn('Failed to exit fullscreen with useFullscreen:', e)
		}

		if (
			typeof document !== 'undefined' &&
			quizContainer.value &&
			currentFullscreenElement() === quizContainer.value
		) {
			const doc = document as Document & {
				webkitExitFullscreen?: () => Promise<void> | void
				mozCancelFullScreen?: () => Promise<void> | void
				msExitFullscreen?: () => Promise<void> | void
			}
			try {
				if (doc.exitFullscreen) {
					await doc.exitFullscreen()
				} else if (doc.webkitExitFullscreen) {
					await doc.webkitExitFullscreen()
				} else if (doc.mozCancelFullScreen) {
					await doc.mozCancelFullScreen()
				} else if (doc.msExitFullscreen) {
					await doc.msExitFullscreen()
				}
			} catch (e) {
				console.warn('Native exitFullscreen failed:', e)
			}
		}
	}

	/**
	 * Attempts to enter full-screen mode on `quizContainer`. Returns true if
	 * full-screen is not required or entry succeeds, false if unsupported or
	 * rejected by the browser.
	 */
	const enterFullscreenForQuiz = async (): Promise<boolean> => {
		if (!isEnforced.value) return true

		if (!isFullscreenSupported()) {
			fullscreenUnsupported.value = true
			fullscreenEntryFailed.value = false
			return false
		}

		fullscreenUnsupported.value = false
		if (isFullscreenActive.value) {
			fullscreenEntryFailed.value = false
			showFullscreenWarning.value = false
			return true
		}

		try {
			await enterFullscreen()
		} catch (e) {
			console.warn('Failed to enter fullscreen:', e)
			fullscreenEntryFailed.value = true
			return false
		}

		const activeEl = currentFullscreenElement()
		const entered =
			isFullscreenActive.value ||
			(quizContainer.value !== null && activeEl === quizContainer.value)

		fullscreenEntryFailed.value = !entered
		if (entered) {
			showFullscreenWarning.value = false
		}
		return entered
	}

	const restoreLockIfNeeded = (): void => {
		if (
			isEnforced.value &&
			isQuizInProgress.value &&
			!isFullscreenActive.value
		) {
			showFullscreenWarning.value = true
		}
	}

	const resetFullscreenState = (): void => {
		clearGraceTimer()
		showFullscreenWarning.value = false
		fullscreenEntryFailed.value = false
		fullscreenUnsupported.value = false
	}

	watch(isFullscreenActive, (active) => {
		if (!isEnforced.value) return

		if (!active && isQuizInProgress.value) {
			showFullscreenWarning.value = true

			if (isProctoringActive.value && !fullscreenGraceTimer) {
				fullscreenGraceTimer = setTimeout(() => {
					fullscreenGraceTimer = null
					if (!isFullscreenActive.value && showFullscreenWarning.value) {
						onViolation('fullscreen_exit')
					}
				}, FULLSCREEN_EXIT_GRACE_MS)
			}
		} else if (active) {
			clearGraceTimer()
			fullscreenEntryFailed.value = false
			showFullscreenWarning.value = false
		}
	})

	onUnmounted(() => {
		clearGraceTimer()
	})

	return {
		isFullscreenActive,
		fullscreenTeleportTarget,
		showFullscreenWarning,
		fullscreenEntryFailed,
		fullscreenUnsupported,
		enterFullscreenForQuiz,
		exitFullscreenSafe,
		clearGraceTimer,
		restoreLockIfNeeded,
		resetFullscreenState,
	}
}
