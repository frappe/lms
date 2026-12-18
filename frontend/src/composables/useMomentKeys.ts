import { onBeforeUnmount, onMounted, type Ref } from 'vue'

/**
 * Number keys pick an option and Enter checks, for the newest unanswered exercise.
 * Keys typed into a text field stay with the field.
 */
export function useMomentKeys(
	active: Ref<boolean | undefined>,
	count: () => number,
	onPick: (index: number) => void,
	onCheck: () => void,
) {
	const onKey = (event: KeyboardEvent) => {
		if (!active.value || event.metaKey || event.ctrlKey || event.altKey) return
		const target = event.target as HTMLElement | null
		if (target?.closest('input, textarea, select, [contenteditable="true"]'))
			return
		const index = Number(event.key) - 1
		if (Number.isInteger(index) && index >= 0 && index < Math.min(count(), 9)) {
			event.preventDefault()
			onPick(index)
		} else if (event.key === 'Enter' && entersCheck(target)) {
			event.preventDefault()
			onCheck()
		}
	}
	onMounted(() => window.addEventListener('keydown', onKey))
	onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
}

// A clicked option keeps focus, and Enter on it would only pick it again, so Enter on the
// picked option checks. Enter on any other button, such as another option, keeps its own job.
const entersCheck = (target: HTMLElement | null) =>
	target?.tagName !== 'BUTTON' ||
	(target.hasAttribute('data-moment-option') &&
		target.getAttribute('aria-pressed') === 'true')
