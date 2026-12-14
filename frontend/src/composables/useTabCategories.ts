import { computed, reactive, shallowRef, type Ref } from 'vue'
import { useFrappeGetCall } from '@/data'

type CategoryOption = { label: string; value: string | null }

/**
 * The category chips of a course or batch list: only the categories the current tab
 * holds, so a chip never leads to an empty list. The search and the chosen category
 * do not narrow them; the chosen one stays so it can be cleared.
 */
export function useTabCategories(url: string, current: Ref<string | null>) {
	const filters = shallowRef<Record<string, unknown> | null>(null)
	// Keyed by the filters, so a slow answer for a tab the user has left never shows.
	const call = useFrappeGetCall<{ message: CategoryOption[] }>(
		() => (filters.value ? url : null),
		() => ({ filters: filters.value }),
		undefined,
		undefined,
		'POST'
	)
	const resource = reactive({
		data: computed(() => call.data.value?.message ?? null),
		loading: call.isValidating,
	})

	const load = (next: Record<string, unknown>) => {
		const { category: _category, title: _title, ...rest } = next
		if (JSON.stringify(rest) === JSON.stringify(filters.value)) return
		filters.value = rest
	}

	const options = computed<CategoryOption[]>(() => {
		const list = (resource.data || []).filter((category) => category.value)
		if (current.value && !list.some((c) => c.value === current.value))
			list.push({ label: current.value, value: current.value })
		return list
	})

	return {
		categories: resource,
		categoryOptions: options,
		loadCategories: load,
	}
}
