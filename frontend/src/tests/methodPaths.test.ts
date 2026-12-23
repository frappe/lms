import { describe, expect, it } from 'vitest'
import methodTypes from '@/data/methods.d.ts?raw'

const sources = import.meta.glob(
	['../**/*.{vue,ts,js}', '!../tests/**', '!../data/methods.d.ts'],
	{ query: '?raw', import: 'default', eager: true }
) as Record<string, string>

const CALLED = /['"`](lms\.lms(?:\.\w+)+\.\w+)['"`]/g

describe('method paths', () => {
	it('names only whitelisted methods', () => {
		const known = [...methodTypes.matchAll(/'(lms\.[\w.]+)'/g)].map(
			(match) => match[1]
		)
		// A module path, joined with a method name where it is called.
		const isKnown = (path: string) =>
			known.some((name) => name === path || name.startsWith(`${path}.`))
		const unknown = Object.entries(sources).flatMap(([file, text]) =>
			[...text.matchAll(CALLED)]
				.map((match) => match[1])
				.filter((path) => path.split('.').length > 4 && !isKnown(path))
				.map((path) => `${file}: ${path}`)
		)
		expect(unknown).toEqual([])
	})
})
