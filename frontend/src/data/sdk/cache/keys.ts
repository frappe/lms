export type QueryKey = readonly unknown[]

export type KeyInput = QueryKey | string | null | undefined | false

const isObject = (value: unknown): value is Record<string, unknown> =>
	value !== null && typeof value === 'object' && !Array.isArray(value)

/** A string is a one-part key; an empty key skips the fetch. */
export function normalizeKey(key: KeyInput): QueryKey | null {
	if (!key) return null
	return typeof key === 'string' ? [key] : key
}

const UNDEFINED_PART = '__undefined__'

/** Stable JSON: object properties sorted, so `{ a, b }` and `{ b, a }` match. */
export function hashKey(key: QueryKey): string {
	return JSON.stringify(key, function (this: unknown, _, value) {
		// JSON turns an undefined array part into null; keep it apart.
		if (value === undefined && Array.isArray(this)) return UNDEFINED_PART
		return isObject(value)
			? Object.fromEntries(
					Object.entries(value).sort(([a], [b]) => (a < b ? -1 : 1)),
				)
			: value
	})
}

const equal = (a: unknown, b: unknown) => hashKey([a]) === hashKey([b])

function partMatches(part: unknown, prefixPart: unknown) {
	if (!isObject(prefixPart) || !isObject(part)) return equal(part, prefixPart)
	return Object.keys(prefixPart).every((name) =>
		equal(part[name], prefixPart[name]),
	)
}

/**
 * Each prefix part equals the key part at its place; an object in the prefix
 * only needs the properties it names to be equal.
 */
export function matchesKey(key: QueryKey, prefix: QueryKey, exact = false) {
	if (exact) return hashKey(key) === hashKey(prefix)
	if (prefix.length > key.length) return false
	return prefix.every((part, index) => partMatches(key[index], part))
}
