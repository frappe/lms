import { expect, test } from 'vitest'
import { hashKey, matchesKey, normalizeKey } from '@/data/sdk/cache/keys'

test('object properties are hashed in sorted order', () =>
	expect(hashKey(['m', { b: 1, a: 2 }])).toBe(hashKey(['m', { a: 2, b: 1 }])))

test('a string key is a one-part key', () =>
	expect(normalizeKey('x')).toEqual(['x']))

test('empty keys skip', () =>
	[null, undefined, false, ''].forEach((k) =>
		expect(normalizeKey(k as any)).toBeNull(),
	))

test('prefix matches by position', () => {
	expect(matchesKey(['course', 'py', 'outline'], ['course', 'py'])).toBe(true)
	expect(matchesKey(['course', 'js'], ['course', 'py'])).toBe(false)
	expect(matchesKey(['course'], ['course', 'py'])).toBe(false)
})

test('an object in the prefix matches a key object holding those properties', () => {
	expect(
		matchesKey(
			['m', { course: 'py', progress: true }],
			['m', { course: 'py' }],
		),
	).toBe(true)
	expect(matchesKey(['m', { course: 'js' }], ['m', { course: 'py' }])).toBe(
		false,
	)
})

test('exact needs equal length and values', () => {
	expect(matchesKey(['course', 'py', 'outline'], ['course', 'py'], true)).toBe(
		false,
	)
	expect(matchesKey(['course', 'py'], ['course', 'py'], true)).toBe(true)
})

test('an undefined array part does not share a key with null', () =>
	expect(hashKey(['x', undefined])).not.toBe(hashKey(['x', null])))

test('an undefined object property is still ignored', () =>
	expect(hashKey(['x', { a: undefined }])).toBe(hashKey(['x', {}])))
