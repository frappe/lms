import { call } from 'frappe-ui'
import { onBeforeUnmount, ref } from 'vue'
import { resourceErrorMessage } from '@/utils/resource'

export interface OutcomeOption {
	label: string
	outcome: string
}

/**
 * Goals Lumi drafts from a course's material, for an author who wants a starting point: three
 * options, each from a different angle. Asking runs in the background; this waits for it.
 */
export function useOutcomeSuggestions() {
	const options = ref<OutcomeOption[]>([])
	const suggesting = ref(false)
	const error = ref('')
	let gone = false
	onBeforeUnmount(() => (gone = true))

	const suggest = async (course: string) => {
		if (suggesting.value) return
		suggesting.value = true
		error.value = ''
		try {
			const session = await call('lms.lms.ai.api.suggest_outcome', { course })
			let state = { running: true, options: [] as OutcomeOption[], error: '' }
			while (state.running && !gone) {
				await new Promise((resolve) => setTimeout(resolve, 1500))
				state = await call('lms.lms.ai.api.outcome_state', { session })
			}
			options.value = state.options || []
			error.value = state.error || ''
		} catch (err) {
			error.value = resourceErrorMessage(err)
		} finally {
			suggesting.value = false
		}
	}

	const clear = () => {
		options.value = []
		error.value = ''
	}

	return { options, suggesting, error, suggest, clear }
}
