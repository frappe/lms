import type { ComputedRef } from 'vue'
import { useCall } from 'frappe-ui'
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

type DocQuestion = { doctype: string; docname: string; perm_type: Action }
type HasPermissionCall = ReturnType<
	typeof useCall<{ has_permission: boolean }, DocQuestion>
>

let roles: ComputedRef<string[] | null> | null = null
const docAnswers = new Map<string, HasPermissionCall>()

/**
 * Display-only permission check; the server still enforces. Fails closed: false
 * until roles, meta or the server's answer have loaded. Reactive when read in a
 * template or computed.
 */
export function can(doctype: string, action: Action, name?: string): boolean {
	return name ? canOnDoc(doctype, action, name) : canOnDoctype(doctype, action)
}

// Permlevel 0 DocPerm rows held by the user's roles, as desk's `frappe.model.can_*`.
function canOnDoctype(doctype: string, action: Action): boolean {
	roles ??= useUserRoles().roles
	const held = roles.value
	const rows = getDoctypeMeta(doctype).data?.permissions
	if (!held || !rows) return false
	return rows.some(
		(row) => !row.permlevel && held.includes(row.role) && Boolean(row[action])
	)
}

// `has_permission`, not `get_doc_permissions`: the latter runs the hook without
// a ptype and misses author-only writes.
function canOnDoc(doctype: string, action: Action, name: string): boolean {
	const key = JSON.stringify([doctype, name, action])
	let answer = docAnswers.get(key)
	if (!answer) {
		answer = useCall<{ has_permission: boolean }, DocQuestion>({
			url: '/api/v2/method/frappe.client.has_permission',
			params: { doctype, docname: name, perm_type: action },
		})
		docAnswers.set(key, answer)
	}
	return Boolean(answer.data?.has_permission)
}

/** Forget cached answers, e.g. after a role change or a save. */
export function resetPermissions(): void {
	docAnswers.clear()
	roles = null
}
