// @vitest-environment node
// Editing one People role must leave every other role's rows as they were.
import { describe, expect, it } from 'vitest'
import { membersWith, withMembers, type PersonRow } from '@/utils/people'

const ROWS: PersonRow[] = [
	{ member: 'ann@example.com', role: 'Editor' },
	{ member: 'bob@example.com', role: 'Grader' },
	{ member: 'cat@example.com', role: 'Editor' },
	{ member: 'ann@example.com', role: 'Grader' },
	{ member: 'dan@example.com', role: 'Live class conductor' },
]

describe('membersWith', () => {
	it('lists the members of one role in row order', () => {
		expect(membersWith(ROWS, 'Editor')).toEqual([
			'ann@example.com',
			'cat@example.com',
		])
		expect(membersWith(ROWS, 'Grader')).toEqual([
			'bob@example.com',
			'ann@example.com',
		])
	})

	it('is empty without rows', () => {
		expect(membersWith(undefined, 'Editor')).toEqual([])
	})
})

describe('withMembers', () => {
	it('changes the Editors and keeps the other rows in order', () => {
		expect(
			withMembers(ROWS, 'Editor', ['cat@example.com', 'eve@example.com'])
		).toEqual([
			{ member: 'bob@example.com', role: 'Grader' },
			{ member: 'cat@example.com', role: 'Editor' },
			{ member: 'ann@example.com', role: 'Grader' },
			{ member: 'dan@example.com', role: 'Live class conductor' },
			{ member: 'eve@example.com', role: 'Editor' },
		])
	})

	it('removes a member as Editor but keeps them as Grader', () => {
		expect(withMembers(ROWS, 'Editor', ['cat@example.com'])).toEqual([
			{ member: 'bob@example.com', role: 'Grader' },
			{ member: 'cat@example.com', role: 'Editor' },
			{ member: 'ann@example.com', role: 'Grader' },
			{ member: 'dan@example.com', role: 'Live class conductor' },
		])
	})

	it('makes a Grader an Editor too', () => {
		expect(withMembers(ROWS, 'Editor', ['bob@example.com'])).toEqual([
			{ member: 'bob@example.com', role: 'Grader' },
			{ member: 'ann@example.com', role: 'Grader' },
			{ member: 'dan@example.com', role: 'Live class conductor' },
			{ member: 'bob@example.com', role: 'Editor' },
		])
	})

	it('returns the same rows when the Editors are unchanged', () => {
		expect(
			withMembers(ROWS, 'Editor', ['ann@example.com', 'cat@example.com'])
		).toEqual(ROWS)
	})

	it('does not change the rows it was given', () => {
		const rows = structuredClone(ROWS)
		withMembers(rows, 'Grader', [])
		expect(rows).toEqual(ROWS)
	})

	it('adds the first rows to an empty list', () => {
		expect(withMembers(undefined, 'Grader', ['bob@example.com'])).toEqual([
			{ member: 'bob@example.com', role: 'Grader' },
		])
	})
})
