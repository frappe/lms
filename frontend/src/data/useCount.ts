import { toValue } from 'vue'
import type { MaybeRefOrGetter } from 'vue'
import { useFrappe, useSWR } from './sdk'
import type { FrappeError, SWRResponse } from './sdk'

export type CountFilters = Record<string, unknown>

/**
 * Rows of `doctype` matching `filters`; refetches when either changes. A
 * `null` doctype skips the count, e.g. until the page knows it may ask.
 */
export function useCount(
	doctype: MaybeRefOrGetter<string | null>,
	filters?: MaybeRefOrGetter<CountFilters | undefined>,
	options: { onError?: (error: FrappeError) => void } = {},
): SWRResponse<number> {
	const { transport } = useFrappe()
	return useSWR<number>(
		() => {
			const name = toValue(doctype)
			if (!name) return null
			const active = toValue(filters)
			const query =
				active && Object.keys(active).length
					? `?filters=${encodeURIComponent(JSON.stringify(active))}`
					: ''
			return `/api/v2/doctype/${encodeURIComponent(name)}/count${query}`
		},
		([url]) =>
			transport.request('GET', url as string).then((body) => body.data),
		{ onError: options.onError },
	)
}
