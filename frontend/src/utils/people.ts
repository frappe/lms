import type { PeopleRole } from '@/types/lms/LMSRoleAssignment'

export type PeopleDoctype = 'LMS Course' | 'LMS Batch'
export type PersonRow = { member: string; role: PeopleRole }

// Mirrors lms/lms/people.py, which enforces them.
export const ROLES: Record<PeopleDoctype, PeopleRole[]> = {
	'LMS Course': ['Editor', 'Grader'],
	'LMS Batch': ['Editor', 'Live class conductor', 'Grader'],
}
const ELIGIBLE_SITE_ROLES: Record<PeopleRole, string[]> = {
	Editor: ['Course Creator'],
	Grader: ['Batch Evaluator'],
	'Live class conductor': ['Course Creator', 'Batch Evaluator'],
}
/** Who the instructor pickers search: instructors are People's Editors. */
export const EDITOR_SITE_ROLES = [...ELIGIBLE_SITE_ROLES.Editor, 'Moderator']
export const OWNER_SITE_ROLE: Record<PeopleDoctype, string> = {
	'LMS Course': 'Course Creator',
	'LMS Batch': 'Batch Evaluator',
}
export const STAFF_SITE_ROLES = [
	'Course Creator',
	'Batch Evaluator',
	'Moderator',
]

export function eligibleRoles(
	doctype: PeopleDoctype,
	siteRoles: string[]
): PeopleRole[] {
	return ROLES[doctype].filter(
		(role) =>
			siteRoles.includes('Moderator') ||
			ELIGIBLE_SITE_ROLES[role].some((siteRole) => siteRoles.includes(siteRole))
	)
}

export const membersWith = (rows: PersonRow[] = [], role: PeopleRole) =>
	rows.filter((row) => row.role === role).map((row) => row.member)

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
