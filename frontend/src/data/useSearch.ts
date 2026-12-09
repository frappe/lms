import { computed, toValue } from 'vue'
import type { MaybeRefOrGetter } from 'vue'
import { refDebounced } from '@vueuse/core'
import { useCall } from 'frappe-ui'

export interface SearchResult {
	value: string
	label?: string
	description?: string
}

type SearchParams = {
	doctype: string
	txt: string
	page_length: number
	filters?: string
}

export interface SearchOptions {
	filters?: MaybeRefOrGetter<Record<string, unknown> | undefined>
	pageLength?: number
	/** Milliseconds to wait after the last keystroke. */
	debounce?: number
}

/** Link-field search: `search_link`, refetched once typing pauses. */
export function useSearch(
	doctype: MaybeRefOrGetter<string>,
	text: MaybeRefOrGetter<string>,
	{ filters, pageLength = 10, debounce = 300 }: SearchOptions = {}
) {
	const settled = refDebounced(
		computed(() => toValue(text)),
		debounce
	)
	return useCall<SearchResult[], SearchParams>({
		url: '/api/v2/method/frappe.desk.search.search_link',
		params: () => {
			const active = toValue(filters)
			return {
				doctype: toValue(doctype),
				txt: settled.value ?? '',
				page_length: pageLength,
				...(active && { filters: JSON.stringify(active) }),
			}
		},
		refetch: true,
	})
}
