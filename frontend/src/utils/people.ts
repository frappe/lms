import { computed } from 'vue'
import type { PeopleRole } from '@/types/lms/LMSRoleAssignment'

export type PeopleDoctype = 'LMS Course' | 'LMS Batch'
export type PersonRow = { member: string; role: PeopleRole }

// Mirrors lms/lms/people.py, which enforces them.
export const ROLES: Record<PeopleDoctype, PeopleRole[]> = {
	'LMS Course': ['Editor', 'Grader'],
	'LMS Batch': ['Editor', 'Live class conductor', 'Grader'],
}
/** Who each People picker offers, decided by the server. */
export const SEARCH_PEOPLE = 'lms.lms.people.search_people'

export interface PersonHit {
	name: string
	full_name?: string
	user_image?: string
}

export interface PersonOption {
	label: string
	value: string
	image: string
}

/** search_people rows as picker options. */
export const toPersonOptions = (
	rows: Record<string, unknown>[]
): PersonOption[] =>
	(rows as unknown as PersonHit[]).map((row) => ({
		label: row.full_name || row.name,
		value: row.name,
		image: row.user_image || '',
	}))

export const membersWith = (rows: PersonRow[] = [], role: PeopleRole) =>
	rows.filter((row) => row.role === role).map((row) => row.member)

/** The instructors learners see: the Editors in People, which owns them. */
export const editorsOf = (
	doc: () => { people?: PersonRow[] } | null | undefined
) =>
	computed<string[]>({
		get: () => membersWith(doc()?.people, 'Editor'),
		set: (editors) => {
			const current = doc()
			if (current)
				current.people = withMembers(current.people, 'Editor', editors)
		},
	})

/** Replaces the rows `inScope` picks with `wanted`, keeping the ones that stay. */
function replaceRows(
	rows: PersonRow[] = [],
	inScope: (row: PersonRow) => boolean,
	wanted: PersonRow[]
): PersonRow[] {
	const same = (a: PersonRow, b: PersonRow) =>
		a.member === b.member && a.role === b.role
	const kept = rows.filter(
		(row) => !inScope(row) || wanted.some((each) => same(each, row))
	)
	return [
		...kept,
		...wanted.filter((each) => !kept.some((row) => same(row, each))),
	]
}

export const withMembers = (
	rows: PersonRow[] | undefined,
	role: PeopleRole,
	members: string[]
) =>
	replaceRows(
		rows,
		(row) => row.role === role,
		members.map((member) => ({ member, role }))
	)

export const withRoles = (
	rows: PersonRow[] | undefined,
	member: string,
	roles: PeopleRole[]
) =>
	replaceRows(
		rows,
		(row) => row.member === member,
		roles.map((role) => ({ member, role }))
	)

export function roleLabel(role: PeopleRole): string {
	return {
		Editor: __('Editor'),
		Grader: __('Grader'),
		'Live class conductor': __('Live class conductor'),
	}[role]
}

export function roleDescription(role: PeopleRole, eligible: boolean): string {
	if (!eligible) {
		return {
			Editor: __('Needs the Course Creator role'),
			Grader: __('Only evaluators can grade'),
			'Live class conductor': __(
				'Needs the Course Creator or Batch Evaluator role'
			),
		}[role]
	}
	return {
		Editor: __('Edits content and settings'),
		Grader: __('Grades work and evaluates learners'),
		'Live class conductor': __('Schedules and runs live classes'),
	}[role]
}

/** The evaluator row's summary: graders are set under People. */
export function gradersSummary(rows: PersonRow[] | undefined): string {
	const count = membersWith(rows, 'Grader').length
	if (!count) return __('Add a Grader under People so learners can book.')
	return count === 1
		? __('1 Grader from People. Learners book whoever is free.')
		: __('{0} Graders from People. Learners book whoever is free.').format(
				count
		  )
}
