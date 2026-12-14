import { computed, effectScope, toValue } from 'vue'
import type { ComputedRef, EffectScope, MaybeRefOrGetter } from 'vue'
import { useFrappe, useFrappeGetCall } from './sdk'
import type { FrappeConfig, SWRResponse } from './sdk'
import { useUserRoles } from '@framework/ui/composables/useUserRoles'
import { getDoctypeMeta } from './useDoctypeMeta'

export type Action =
	| 'read'
	| 'write'
	| 'create'
	| 'delete'
	| 'submit'
	| 'cancel'
	| 'report'

/** Query state shaped like TanStack Query and frappe-react-sdk's SWR hooks. */
export interface CanQuery {
	/** `undefined` while pending or after an error. */
	data: ComputedRef<boolean | undefined>
	isLoading: ComputedRef<boolean>
	error: ComputedRef<unknown>
	refetch: () => Promise<unknown>
}

type Answer = {
	data: boolean | undefined
	error: unknown
	refetch: () => Promise<unknown>
}
type HasPermission = { message: { has_permission: boolean } }

const HAS_PERMISSION = 'frappe.client.has_permission'

let roles: ComputedRef<string[] | null> | null = null
const docAnswers = new Map<
	string,
	{
		scope: EffectScope
		frappe: FrappeConfig
		call: SWRResponse<HasPermission>
	}
>()

/**
 * Display-only permission check; the server still enforces. Without `name` it
 * answers for the doctype, with one it asks the server about that document.
 */
export function useCan(
	doctype: string,
	action: Action,
	name?: MaybeRefOrGetter<string | undefined>
): CanQuery {
	const current = computed(() => answer(doctype, action, toValue(name)))
	void current.value // ask now, as TanStack Query does on mount
	return {
		data: computed(() => current.value.data),
		isLoading: computed(
			() => current.value.data === undefined && !current.value.error
		),
		error: computed(() => current.value.error),
		refetch: () => current.value.refetch(),
	}
}

/** `useCan` as a boolean: false until answered. Reactive in a template or computed. */
export function can(doctype: string, action: Action, name?: string): boolean {
	return answer(doctype, action, name).data === true
}

function answer(doctype: string, action: Action, name?: string): Answer {
	return name
		? answerOnDoc(doctype, action, name)
		: answerOnDoctype(doctype, action)
}

// Permlevel 0 DocPerm rows held by the user's roles, as desk's `frappe.model.can_*`.
function answerOnDoctype(doctype: string, action: Action): Answer {
	roles ??= useUserRoles().roles
	const meta = getDoctypeMeta(doctype)
	const held = roles.value
	const rows = meta.data.value?.permissions
	return {
		data:
			held && rows
				? rows.some(
						(row) =>
							!row.permlevel && held.includes(row.role) && Boolean(row[action])
				  )
				: undefined,
		error: meta.error.value,
		refetch: () => meta.mutate(),
	}
}

// `has_permission`, not `get_doc_permissions`: the latter runs the hook without
// a ptype and misses author-only writes.
function answerOnDoc(doctype: string, action: Action, name: string): Answer {
	const key = JSON.stringify([doctype, name, action])
	if (!docAnswers.has(key)) {
		// Detached: the cache outlives the component that first asked.
		const scope = effectScope(true)
		const held = scope.run(() => ({
			scope,
			frappe: useFrappe(),
			call: useFrappeGetCall<HasPermission>(HAS_PERMISSION, {
				doctype,
				docname: name,
				perm_type: action,
			}),
		}))!
		docAnswers.set(key, held)
	}
	const { call } = docAnswers.get(key)!
	const response = call.data.value?.message
	return {
		data: response ? Boolean(response.has_permission) : undefined,
		error: call.error.value,
		refetch: () => call.mutate(),
	}
}

/** Forget cached answers, e.g. after a role change or a save. */
export function resetPermissions(): void {
	roles = null
	for (const { scope, frappe } of docAnswers.values()) {
		scope.stop()
		void frappe.mutate((key) => key.startsWith(`${HAS_PERMISSION}?`))
	}
	docAnswers.clear()
}
