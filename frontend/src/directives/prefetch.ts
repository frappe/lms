import { toValue, type Directive } from 'vue'
import { prefetch, useFrappeCache, type FrappeQueryOptions } from '@/data/sdk'

type Queries = FrappeQueryOptions | FrappeQueryOptions[] | null | undefined

/** The pointer or focus has to settle this long; passing over a list loads nothing. */
export const PREFETCH_DELAY_MS = 200
// Rows scrolling under a still cursor fire pointerenter too; that is not intent.
const SCROLL_QUIET_MS = 150

let scrolledAt = 0
const isScrolling = () => Date.now() - scrolledAt < SCROLL_QUIET_MS
if (typeof window !== 'undefined')
	window.addEventListener('scroll', () => (scrolledAt = Date.now()), {
		capture: true,
		passive: true,
	})

/** Loads a query unless the cache already holds it; the page revalidates on open. */
export function prefetchQueries(queries: Queries) {
	const cache = useFrappeCache()
	for (const query of [queries ?? []].flat()) {
		if (cache.getData(toValue(query.key)) === undefined) void prefetch(query)
	}
}

interface IntentState {
	queries: Queries
	timer?: ReturnType<typeof setTimeout>
	start: () => void
	stop: () => void
}
const states = new WeakMap<HTMLElement, IntentState>()
const INTENT_EVENTS = ['pointerenter', 'focusin'] as const
const LEAVE_EVENTS = ['pointerleave', 'focusout'] as const

/**
 * `v-prefetch="query"` (or an array): loads what the link opens once the
 * pointer rests on it or it takes focus, as Raven does for channels.
 */
export const vPrefetch: Directive<HTMLElement, Queries> = {
	mounted(el, { value }) {
		const state: IntentState = {
			queries: value,
			start() {
				if (!state.queries || isScrolling()) return
				state.stop()
				state.timer = setTimeout(() => {
					if (!isScrolling()) prefetchQueries(state.queries)
				}, PREFETCH_DELAY_MS)
			},
			stop: () => clearTimeout(state.timer),
		}
		INTENT_EVENTS.forEach((event) => el.addEventListener(event, state.start))
		LEAVE_EVENTS.forEach((event) => el.addEventListener(event, state.stop))
		states.set(el, state)
	},
	updated(el, { value }) {
		const state = states.get(el)
		if (state) state.queries = value
	},
	unmounted(el) {
		const state = states.get(el)
		if (!state) return
		state.stop()
		INTENT_EVENTS.forEach((event) => el.removeEventListener(event, state.start))
		LEAVE_EVENTS.forEach((event) => el.removeEventListener(event, state.stop))
		states.delete(el)
	},
}
