/**
 * What a record's form sends when it saves: only the fields changed in it since the server last
 * sent the record. Other tabs and the server change the record too, and the form's copy is older
 * than those; a save of the whole copy wrote the old values back.
 *
 * `original` is frappe-ui's `originalDoc`, which holds the record as the server last sent it: it
 * is not touched by edits, by a save that failed, or by opening the page again with the cached
 * copy. `neverSaved` are fields that are never the form's to save, changed or not.
 */
export function changedFields(
	doc: object | null | undefined,
	original: object | null | undefined,
	neverSaved: readonly string[] = []
): Record<string, unknown> {
	const before = (original || {}) as Record<string, unknown>
	const fields: Record<string, unknown> = {}
	for (const [key, value] of Object.entries(doc || {})) {
		if (neverSaved.includes(key) || sameValue(value, before[key])) continue
		fields[key] = value
	}
	return fields
}

// A switch writes 1 or 0 over the true or false that was loaded.
const isFlag = (value: unknown) =>
	typeof value === 'boolean' || value === 0 || value === 1

function sameValue(now: unknown, before: unknown): boolean {
	if (isFlag(now) && isFlag(before)) return Boolean(now) === Boolean(before)
	return JSON.stringify(now ?? null) === JSON.stringify(before ?? null)
}
