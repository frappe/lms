import { onMounted, onUnmounted, ref, watch } from 'vue'
import router from '@/router'

interface Options {
	/** Leaving is only asked about while a proctored attempt runs. */
	isGuarded: () => boolean
	/** The submit already under way, if any: this attempt's, so leaving waits for it. */
	inFlight: () => Promise<boolean> | null
	/** Submits the attempt as left; resolves to whether it was saved. */
	submitAndLeave: () => Promise<boolean>
	onPageHide: () => void
	onBeforeUnload: (event: BeforeUnloadEvent) => void
}

/** Leaving a proctored attempt for another page is asked first, then submitted like closing the tab. */
export function useQuizLeaveGuard(options: Options) {
	const isConfirming = ref(false)
	let settle: ((leave: boolean) => void) | null = null

	const answerLeave = (leave: boolean): void => {
		isConfirming.value = false
		settle?.(leave)
		settle = null
	}

	const confirmLeave = (): Promise<boolean> =>
		new Promise((resolve) => {
			settle = resolve
			isConfirming.value = true
		})

	// A router-wide guard rather than onBeforeRouteLeave: a lesson mounts the quiz
	// outside its route's view. Leaving waits for the save: a rejected one (the
	// schedule closing while the dialog was open, say) keeps the learner on the quiz.
	const removeGuard = router.beforeEach(async (to, from) => {
		if (!options.isGuarded() || to.fullPath === from.fullPath) return true
		if (options.inFlight()) return options.inFlight()!
		if (!(await confirmLeave())) return false
		// The dialog can stay open while the timer or the violation cap submits the
		// attempt: wait for that submit, or go if it already landed. Never a second.
		if (options.inFlight()) return options.inFlight()!
		if (!options.isGuarded()) return true
		return options.submitAndLeave()
	})

	// Closing the dialog any other way (Escape, the backdrop) is staying.
	watch(isConfirming, (open) => {
		if (!open && settle) answerLeave(false)
	})

	onMounted(() => {
		window.addEventListener('pagehide', options.onPageHide)
		window.addEventListener('beforeunload', options.onBeforeUnload)
	})

	onUnmounted(() => {
		removeGuard()
		window.removeEventListener('pagehide', options.onPageHide)
		window.removeEventListener('beforeunload', options.onBeforeUnload)
	})

	return { isConfirming, answerLeave }
}
