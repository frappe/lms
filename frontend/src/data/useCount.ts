import { computed, toValue } from 'vue'
import type { MaybeRefOrGetter } from 'vue'
import { useCall } from 'frappe-ui'
import type { UseCallOptions } from 'frappe-ui'

export type CountFilters = Record<string, unknown>

/** Rows of `doctype` matching `filters`; refetches when either changes. */
export function useCount(
	doctype: MaybeRefOrGetter<string>,
	filters?: MaybeRefOrGetter<CountFilters | undefined>,
	options: Pick<UseCallOptions<number>, 'immediate' | 'onError'> = {}
) {
	return useCall<number, { filters?: string }>({
		...options,
		url: computed(
			() => `/api/v2/doctype/${encodeURIComponent(toValue(doctype))}/count`
		),
		params: () => {
			const active = toValue(filters)
			return active && Object.keys(active).length
				? { filters: JSON.stringify(active) }
				: {}
		},
		refetch: true,
	})
}
