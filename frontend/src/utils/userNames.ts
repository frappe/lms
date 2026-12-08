import { call } from 'frappe-ui'

export type UserDetails = { full_name: string; email: string | null }

/**
 * Full names and emails by user ID, in one call. Needs User select, which LMS
 * staff roles have. Only Administrator can list itself, so it keeps its ID; a
 * user who is gone reads as Unknown.
 */
export async function getUserDetails(
	users: string[]
): Promise<Record<string, UserDetails>> {
	const rows = await call<{ name: string; full_name: string; email: string }[]>(
		'frappe.client.get_list',
		{
			doctype: 'User',
			filters: { name: ['in', users] },
			fields: ['name', 'full_name', 'email'],
			limit_page_length: 0,
		}
	)
	const found = new Map(rows.map((row) => [row.name, row]))
	return Object.fromEntries(
		users.map((user) => {
			const row = found.get(user)
			return [
				user,
				{
					full_name:
						row?.full_name ?? (user === 'Administrator' ? user : __('Unknown')),
					email: row?.email ?? null,
				},
			]
		})
	)
}

export async function getFullNames(
	users: string[]
): Promise<Record<string, string>> {
	const details = await getUserDetails(users)
	return Object.fromEntries(
		Object.entries(details).map(([user, { full_name }]) => [user, full_name])
	)
}
