import { computed, type Ref } from 'vue'
import { createResource } from 'frappe-ui'

type CategoryOption = { label: string; value: string | null }

/**
 * The category chips of a course or batch list: only the categories the current tab
 * holds, so a chip never leads to an empty list. The search and the chosen category
 * do not narrow them; the chosen one stays so it can be cleared.
 */
export function useTabCategories(url: string, current: Ref<string | null>) {
	const resource = createResource({ url })
	let loaded = ''

	const load = (filters: Record<string, unknown>) => {
		const { category: _category, title: _title, ...rest } = filters
		const key = JSON.stringify(rest)
		if (key === loaded) return
		loaded = key
		// A slow answer for a tab the user has left must not replace this one.
		resource.abort()
		resource.submit({ filters: rest })
	}

	const options = computed<CategoryOption[]>(() => {
		const list = ((resource.data || []) as CategoryOption[]).filter(
			(category) => category.value
		)
		if (current.value && !list.some((c) => c.value === current.value))
			list.push({ label: current.value, value: current.value })
		return list
	})

	return { categories: resource, categoryOptions: options, loadCategories: load }
}
