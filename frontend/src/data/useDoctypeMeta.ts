import { computed, toValue } from 'vue'
import type { ComputedRef, MaybeRefOrGetter } from 'vue'
import { useCall } from 'frappe-ui'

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

type MetaCall = ReturnType<typeof useCall<DoctypeMeta>>

const metas = new Map<string, MetaCall>()

/** One fetch per doctype per session, shared by every caller. */
export function getDoctypeMeta(doctype: string): MetaCall {
	let meta = metas.get(doctype)
	if (!meta) {
		// v2 meta is `only_for("All")`; `getdoctype` refuses Website Users.
		meta = useCall<DoctypeMeta>({
			url: `/api/v2/doctype/${encodeURIComponent(doctype)}/meta`,
		})
		metas.set(doctype, meta)
	}
	return meta
}

/** A doctype's meta; `meta` is null until it loads. */
export function useDoctypeMeta(doctype: MaybeRefOrGetter<string>): {
	meta: ComputedRef<DoctypeMeta | null>
	loading: ComputedRef<boolean>
} {
	const call = computed(() => getDoctypeMeta(toValue(doctype)))
	return {
		meta: computed(() => call.value.data),
		loading: computed(() => call.value.loading),
	}
}

export function resetDoctypeMeta(): void {
	metas.clear()
}
