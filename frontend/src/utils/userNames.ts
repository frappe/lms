import { useFrappe } from '@/data'

/**
 * Full names by user ID, in one call. Needs User select, which LMS staff roles
 * have. Only Administrator can list itself, so it keeps its ID; a user who is
 * gone reads as Unknown.
 */
export async function getFullNames(
	users: string[]
): Promise<Record<string, string>> {
	const { message: rows } = await useFrappe().call.post<{
		message: { name: string; full_name: string }[]
	}>('frappe.client.get_list', {
		doctype: 'User',
		filters: { name: ['in', users] },
		fields: ['name', 'full_name'],
		limit_page_length: 0,
	})
	const found = new Map(rows.map((row) => [row.name, row.full_name]))
	return Object.fromEntries(
		users.map((user) => [
			user,
			found.get(user) ?? (user === 'Administrator' ? user : __('Unknown')),
		])
	)
}
