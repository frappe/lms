import { computed, effectScope, toValue } from 'vue'
import type { ComputedRef, EffectScope, MaybeRefOrGetter } from 'vue'
import { useFrappe, useSWR } from './sdk'
import type { FrappeConfig, SWRResponse } from './sdk'

export interface DocPermRow {
	role: string
	permlevel?: number
	[right: string]: unknown
}

export interface DoctypeMeta {
	name: string
	title_field?: string
	fields?: Record<string, unknown>[]
	permissions?: DocPermRow[]
}

const metas = new Map<
	string,
	{ scope: EffectScope; frappe: FrappeConfig; meta: SWRResponse<DoctypeMeta> }
>()

const metaURL = (doctype: string) =>
	`/api/v2/doctype/${encodeURIComponent(doctype)}/meta`

/** One fetch per doctype per session, shared by every caller. */
export function getDoctypeMeta(doctype: string): SWRResponse<DoctypeMeta> {
	let held = metas.get(doctype)
	if (!held) {
		// Detached: the cache outlives the component that first asked.
		const scope = effectScope(true)
		// v2 meta is `only_for("All")`; `getdoctype` refuses Website Users.
		held = scope.run(() => {
			const frappe = useFrappe()
			const meta = useSWR<DoctypeMeta>(metaURL(doctype), () =>
				frappe.app.axios
					.get(metaURL(doctype))
					.then((response) => response.data.data)
			)
			return { scope, frappe, meta }
		})!
		metas.set(doctype, held)
	}
	return held.meta
}

/** A doctype's meta; `meta` is null until it loads. */
export function useDoctypeMeta(doctype: MaybeRefOrGetter<string>): {
	meta: ComputedRef<DoctypeMeta | null>
	loading: ComputedRef<boolean>
} {
	const call = computed(() => getDoctypeMeta(toValue(doctype)))
	return {
		meta: computed(() => call.value.data.value ?? null),
		loading: computed(() => call.value.isLoading.value),
	}
}

export function resetDoctypeMeta(): void {
	for (const [doctype, { scope, frappe }] of metas) {
		scope.stop()
		frappe.cache.remove([metaURL(doctype)])
	}
	metas.clear()
}
