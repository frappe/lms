import { onScopeDispose, ref, toValue, watch, type MaybeRefOrGetter } from 'vue'
import type { Filter } from 'frappe-js-sdk/lib/db/types'
import { useFrappeGetCall } from './call'

export interface SearchResult {
	value: string
	label: string
	description: string
}

/**
 * Link-field search (`frappe.desk.search.search_link`, Frappe v15+). The text
 * is debounced before it reaches the request.
 *
 * @example
 * const text = ref('')
 * const { data } = useSearch('User', text)
 */
export function useSearch(
	doctype: MaybeRefOrGetter<string>,
	text: MaybeRefOrGetter<string>,
	filters: MaybeRefOrGetter<Filter[]> = [],
	limit: MaybeRefOrGetter<number> = 20,
	debounce: MaybeRefOrGetter<number> = 250,
) {
	const debouncedText = ref(toValue(text))
	let timer: ReturnType<typeof setTimeout> | undefined
	watch(
		() => toValue(text),
		(value) => {
			clearTimeout(timer)
			timer = setTimeout(() => {
				debouncedText.value = value
			}, toValue(debounce))
		},
	)
	onScopeDispose(() => clearTimeout(timer))

	return useFrappeGetCall<{ message: SearchResult[] }>(
		'frappe.desk.search.search_link',
		() => ({
			doctype: toValue(doctype),
			page_length: toValue(limit),
			txt: debouncedText.value,
			filters: JSON.stringify(toValue(filters) ?? []),
		}),
	)
}
