// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { reactive } from 'vue'
import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'
import { useChannelRules } from '@/composables/raven/useChannelRules'
import {
	forgetMovedJoiners,
	fromApiRule,
	fromApiTree,
	hasMixedConjunctions,
	toApiRule,
	toApiTree,
} from '@/utils/raven/ruleAdapter'
import {
	hasRequiredFields,
	hasUndeclaredFields,
	visibleFieldsOf,
	withoutHiddenFields,
} from '@/composables/raven/providerSchema'
import type {
	ApiRule,
	ApiRuleGroup,
	ProviderRuleType,
	RavenMemberRule,
	RuleDiff,
} from '@/types'

const h = vi.hoisted(() => ({
	resources: [] as any[],
	/** Every submit, in the order they were made: what pins a write sequence. */
	calls: [] as { url: string; payload: any }[],
	replies: [] as {
		match: string
		answer?: (payload: any) => unknown
		fail?: unknown
		/** Reject like frappe-ui's handleError does, instead of resolving. */
		rethrow?: boolean
	}[],
	errors: [] as string[],
	providers: [] as any[],
	/**
	 * Trimmed from lms/raven_provider.py, keeping the shape that matters here: a
	 * required Select, a defaulted Select hanging off it, and the multiselect the
	 * row has to fill in before the condition means anything.
	 */
	lms: {
		name: 'LMS',
		label: 'Frappe Learning',
		rule_types: [
			{
				type: 'Student',
				label: 'Student',
				fields: [
					{
						fieldname: 'student_scope',
						fieldtype: 'Select',
						label: 'Students',
						options: ['All', 'Enrolled'],
						reqd: 1,
						default: 'Enrolled',
					},
					{
						fieldname: 'payment_filter',
						fieldtype: 'Select',
						label: 'Payment',
						options: ['Any', 'Paid'],
						default: 'Any',
						depends_on: { field: 'student_scope', value_in: ['Enrolled'] },
					},
					{
						fieldname: 'courses',
						fieldtype: 'MultiSelect',
						label: 'Courses',
						options: 'LMS Course',
						reqd: 1,
						depends_on: { field: 'student_scope', value_in: ['Enrolled'] },
					},
				],
			},
			{
				type: 'Staff',
				label: 'Staff',
				fields: [
					{
						fieldname: 'staff_kind',
						fieldtype: 'Select',
						label: 'Staff',
						options: ['All', 'Platform role'],
						reqd: 1,
						default: 'All',
					},
				],
			},
		],
	},
}))

vi.mock('frappe-ui', () => ({
	toast: {
		success: vi.fn(),
		error: (message: string) => h.errors.push(message),
	},
	createResource: (config: any) => {
		const url = String(config.url)
		// The provider declaration is the one resource with real data behind it.
		if (url.includes('list_providers'))
			return { url, data: h.providers, loading: false }
		const r: any = reactive({
			url,
			data: null,
			loading: false,
			error: null,
			_config: config,
		})
		r.reset = vi.fn(() => {
			r.data = null
		})
		r.reload = vi.fn(async () => r.data)
		// Per-call handlers run after the resource's own, as in frappe-ui.
		const succeed = (value: unknown, opts?: any) => {
			config.onSuccess?.(value)
			opts?.onSuccess?.(value)
			return value
		}
		const fail = (scripted: any, answered: unknown, opts?: any) => {
			r.error = scripted.fail
			config.onError?.(scripted.fail)
			opts?.onError?.(scripted.fail)
			if (scripted.rethrow) return Promise.reject(scripted.fail)
			// submit() never rejects, and on a failure it resolves with the last
			// SUCCESSFUL call's data rather than this one's.
			return Promise.resolve(answered)
		}
		const deferred = (payload: any, opts?: any) =>
			new Promise((resolve) => {
				r._resolve = (value?: unknown) => {
					r.loading = false
					resolve(succeed(value ?? payload, opts))
				}
			})
		r.submit = vi.fn((payload: any, opts?: any) => {
			h.calls.push({ url, payload })
			// Mirrors frappe-ui: loading flips before any await and only flips back
			// when the fetch settles, which is what a re-entrancy guard reads.
			r.loading = true
			r.error = null
			const scripted = h.replies.find((s) => url.includes(s.match))
			if (!scripted) return deferred(payload, opts)
			r.loading = false
			const answered = scripted.answer?.(payload) ?? null
			if (scripted.fail) return fail(scripted, answered, opts)
			return Promise.resolve(succeed(answered, opts))
		})
		h.resources.push(r)
		return r
	},
}))

/** The most recently built resource whose endpoint contains `fragment`. */
const res = (fragment: string): any =>
	h.resources.filter((r) => r.url.includes(fragment)).pop()

beforeEach(() => {
	h.resources = []
	h.calls = []
	h.replies = []
	h.errors = []
	h.providers = [h.lms]
})

const CHANNEL = 'RCM-Vue Basics'

const studentRule = (over: Record<string, unknown> = {}) => ({
	name: 'rule-1',
	label: 'Student · Enrolled',
	provider: 'LMS',
	rule_type: 'Student',
	status: 'Active',
	config: { student_scope: 'Enrolled', payment_filter: 'Any', courses: ['C1'] },
	...over,
})

function setup(options: Parameters<typeof useChannelRules>[1] = {}) {
	const rules = useChannelRules(() => CHANNEL, options)
	rules.reload()
	return rules
}

/** Serve the channel: `conjunctions` defaults to one `or` per gap. */
function load(
	conditions: unknown[] = [],
	over: Record<string, unknown> = {},
	conjunctions?: string[]
) {
	const detail = res('get_channel')
	detail.data = {
		name: CHANNEL,
		channel_label: 'Vue Basics',
		channel_type: 'Private',
		enabled: 1,
		stale: 0,
		rules: {
			conjunctions: conjunctions ?? conditions.slice(1).map(() => 'or'),
			conditions,
		},
		...over,
	}
	detail._config.onSuccess?.(detail.data)
}

/** Resolve the preview so apply() runs, for a change that moves nobody. */
async function passDiff() {
	res('compute_rule_diff')._config.onSuccess?.({
		added: 0,
		removed: 0,
		removed_users: [],
		unknown: false,
	} as RuleDiff)
	await flushPromises()
}

const PROVIDER = resolve(process.cwd(), '..', 'lms', 'raven_provider.py')

// Only the two assignments are executed, so `import frappe` and the rest of the
// module never run: this needs a python that can parse the file, not a bench.
const EXTRACT_RULE_TYPES = `
import ast, json, sys
tree = ast.parse(open(sys.argv[1]).read())
wanted = ('PLATFORM_ROLES', 'RULE_TYPES')
body = [n for n in tree.body
        if isinstance(n, ast.Assign)
        and any(getattr(t, 'id', '') in wanted for t in n.targets)]
ns = {}
exec(compile(ast.Module(body=body, type_ignores=[]), '<provider>', 'exec'), ns)
print(json.dumps(ns['RULE_TYPES']))
`

// Named, so a missing interpreter says so instead of failing as an ENOENT at import.
const readRuleTypes = (): ProviderRuleType[] => {
	try {
		return JSON.parse(
			execFileSync('python3', ['-c', EXTRACT_RULE_TYPES, PROVIDER], {
				encoding: 'utf8',
			})
		)
	} catch (error) {
		throw new Error(
			`Could not read RULE_TYPES from ${PROVIDER} with python3, which this ` +
				`suite needs on PATH because it parses the provider rather than ` +
				`retyping it.\n${(error as Error).message}`
		)
	}
}

const ruleTypes: ProviderRuleType[] = readRuleTypes()

const names = (fields: { fieldname: string }[]) =>
	fields.map((f) => f.fieldname).join(' ')

/** A rule from a `key=value, key=value` line, so a case's name is its own data. */
const ruleWith = (rule_type: string, given: string): RavenMemberRule => {
	const rule: RavenMemberRule = { rule_type, status: 'Active' }
	for (const pair of given.split(', ')) {
		const [key, value] = pair.split('=')
		if (value !== undefined) rule[key] = value
	}
	return rule
}

describe('a channel draft', () => {
	it('commits the name, the visibility and the conditions in one call', async () => {
		const rules = setup()
		load([studentRule()])
		rules.labelDraft.value = 'Vue Advanced'
		rules.typeDraft.value = 'Open'

		rules.save()
		await passDiff()

		const payload = res('update_channel').submit.mock.calls[0][0]
		expect(payload).toMatchObject({
			name: CHANNEL,
			label: 'Vue Advanced',
			type: 'Open',
		})
		expect(payload.rules.conditions).toHaveLength(1)
	})

	it('refuses an empty name instead of quietly restoring the stored one', async () => {
		const rules = setup()
		load([studentRule()])
		rules.labelDraft.value = '   '

		rules.save()
		await flushPromises()

		// Nothing is sent at all, not the preview and not the write. Substituting
		// the stored name reported "Channel saved" over a discarded edit.
		expect(res('compute_rule_diff').submit).not.toHaveBeenCalled()
		expect(res('update_channel').submit).not.toHaveBeenCalled()
		expect(rules.dirty.value).toBe(true)
	})

	it('opens clean on joiners it cannot draw, and writes them back unchanged', async () => {
		// `A or B and C` is a shape this editor has one control for, so reading that
		// control as an edit would both open the page in Not Saved and, on an
		// unrelated rename, flatten the `and` to `or`, which only adds members, so
		// the confirmation gated on removals never asks.
		const rules = setup()
		load(
			[
				studentRule({ name: 'r1' }),
				studentRule({ name: 'r2' }),
				studentRule({ name: 'r3' }),
			],
			{},
			['or', 'and']
		)
		expect(rules.dirty.value).toBe(false)

		rules.labelDraft.value = 'Vue Basics II'
		rules.save()
		await passDiff()

		expect(
			res('update_channel').submit.mock.calls[0][0].rules.conjunctions
		).toEqual(['or', 'and'])
	})
})

describe('the membership confirmation', () => {
	it('previews against the channel mapping and writes straight through when nobody is dropped', async () => {
		const rules = setup()
		load([studentRule()])
		rules.labelDraft.value = 'Renamed'

		rules.save()
		expect(res('compute_rule_diff').submit).toHaveBeenCalledWith(
			expect.objectContaining({
				target_doctype: 'Raven Channel Mapping',
				name: CHANNEL,
			})
		)
		expect(res('update_channel').submit).not.toHaveBeenCalled()

		res('compute_rule_diff')._config.onSuccess?.({
			added: 3,
			removed: 0,
			removed_users: [],
			unknown: false,
		} as RuleDiff)
		await flushPromises()

		expect(rules.confirmOpen.value).toBe(false)
		expect(res('update_channel').submit).toHaveBeenCalledTimes(1)
	})

	it('cancelling writes nothing', async () => {
		const rules = setup()
		load([studentRule()])
		rules.labelDraft.value = 'Renamed'

		rules.save()
		res('compute_rule_diff')._config.onSuccess?.({
			added: 0,
			removed: 12,
			removed_users: [],
			unknown: false,
		} as RuleDiff)
		await flushPromises()

		rules.cancel()

		expect(rules.confirmOpen.value).toBe(false)
		expect(res('update_channel').submit).not.toHaveBeenCalled()
	})

	it('never writes on a preview it could not compute', async () => {
		const rules = setup()
		load([studentRule()])
		rules.labelDraft.value = 'Renamed'

		rules.save()
		res('compute_rule_diff')._config.onError?.({ messages: [] })
		await flushPromises()

		expect(res('update_channel').submit).not.toHaveBeenCalled()
		expect(h.errors).toContain('Could not check who this change affects')
	})

	it('stays dirty when the write is rejected', async () => {
		const rules = setup()
		load([studentRule()])
		rules.labelDraft.value = 'Vue Advanced'
		rules.save()
		await passDiff()

		res('update_channel')._config.onError?.({ messages: ['nope'] })
		await flushPromises()

		// markSaved() used to run at submit time, so a rejected write cleared the
		// Not Saved badge and greyed out Save with nothing stored.
		expect(rules.dirty.value).toBe(true)
		expect(rules.labelDraft.value).toBe('Vue Advanced')
	})

	it.each([
		{
			preview: 'anyone at all would be dropped',
			diff: { added: 0, removed: 12, removed_users: [], unknown: false },
		},
		{
			// `unknown` reports zeros because nothing could be evaluated, not because
			// nobody moves, so reading them as "removes nobody" applies the write
			// silently. Asked rather than blocked: an unevaluable tree is usually the
			// one the user came to fix.
			preview: 'the effect could not be worked out',
			diff: { added: 0, removed: 0, removed_users: [], unknown: true },
		},
	])('asks first when $preview', async ({ diff }) => {
		const rules = setup()
		load([studentRule()])
		rules.labelDraft.value = 'Renamed'

		rules.save()
		res('compute_rule_diff')._config.onSuccess?.(diff as RuleDiff)
		await flushPromises()

		expect(rules.confirmOpen.value).toBe(true)
		expect(rules.diff.value).toEqual(diff)
		expect(res('update_channel').submit).not.toHaveBeenCalled()

		rules.confirm()
		expect(res('update_channel').submit).toHaveBeenCalledTimes(1)
	})
})

describe('a rule on the wire', () => {
	it('lifts config onto the rule and nests it back, wire keys outside', () => {
		const api: ApiRule = {
			name: 'RMR-1',
			label: 'Cohort',
			provider: 'LMS',
			rule_type: 'Student',
			status: 'Paused',
			config: { student_scope: 'Enrolled', courses: ['C1', 'C2'] },
		}
		const flat = fromApiRule(api)
		expect(flat.courses).toEqual(['C1', 'C2'])
		expect(toApiRule(flat)).toEqual(api)
		expect(toApiRule({ rule_type: 'Staff', status: 'Active' }).provider).toBe(
			'LMS'
		)
	})

	it("carries another provider's rule through untouched", () => {
		const foreign: ApiRule = {
			name: 'RMR-9',
			provider: 'Acme',
			rule_type: 'Widget Owners',
			status: 'Active',
			config: { widget_tier: 'gold' },
		}
		expect(toApiRule(fromApiRule(foreign))).toEqual(foreign)
	})

	it('reads a missing tree as empty and writes one joiner per gap', () => {
		const rule = { rule_type: 'Student', status: 'Active' } as RavenMemberRule
		expect(fromApiTree(null)).toEqual({ conjunction: 'and', conditions: [] })
		expect(
			toApiTree({ conjunction: 'or', conditions: [rule, rule, rule] })
				.conjunctions
		).toEqual(['or', 'or'])
		expect(
			toApiTree({ conjunction: 'or', conditions: [rule] }).conjunctions
		).toEqual([])
	})
})

// Raven's own editor mixes `and` and `or` in a group; this screen shows one joiner per group.
describe('a group of mixed joiners', () => {
	const leaf = (course: string) => ({
		provider: 'LMS',
		rule_type: 'Student',
		status: 'Active' as const,
		config: { courses: [course] },
	})
	const mixed = () =>
		fromApiTree({
			conjunctions: ['or', 'and'],
			conditions: [leaf('C1'), leaf('C2'), leaf('C3')],
		} as ApiRuleGroup)

	it('is written back as stored until its joiner moves, and stays flat after', () => {
		const tree = mixed()
		expect(hasMixedConjunctions(tree)).toBe(true)
		expect(toApiTree(tree).conjunctions).toEqual(['or', 'and'])

		const moved = { ...tree, conjunction: 'and' as const }
		expect(toApiTree(moved).conjunctions).toEqual(['and', 'and'])
		forgetMovedJoiners(moved)
		expect(toApiTree({ ...moved, conjunction: 'or' }).conjunctions).toEqual([
			'or',
			'or',
		])
	})

	it('flattens once a row is added or removed', () => {
		const tree = mixed()
		expect(
			toApiTree({ ...tree, conditions: tree.conditions.slice(0, 2) })
				.conjunctions
		).toEqual(['or'])
	})
})

// RULE_TYPES is read out of lms/raven_provider.py, so these follow the server's declaration.
describe('a rule condition', () => {
	it.each([
		['Student', 'nothing stored', 'student_scope'],
		[
			'Student',
			'student_scope=Enrolled',
			'student_scope payment_filter enrolled_in',
		],
		[
			'Student',
			'student_scope=Enrolled, enrolled_in=Both',
			'student_scope payment_filter enrolled_in batches courses',
		],
		[
			'Staff',
			'staff_kind=Assigned on, assigned_scope=Both',
			'staff_kind assigned_as assigned_scope staff_scope_batches staff_scope_courses',
		],
		['Retired', '', ''],
	])('%s with %s shows %s', (type, given, shows) => {
		expect(names(visibleFieldsOf(ruleTypes, ruleWith(type, given)))).toBe(shows)
	})

	it('drops a hidden field and the field that hung off it, keeping foreign keys', () => {
		const rule = {
			rule_type: 'Staff',
			status: 'Active',
			staff_kind: 'All',
			assigned_scope: 'Courses',
			staff_scope_courses: ['C1'],
			something_else: 'kept',
		} as RavenMemberRule
		expect(withoutHiddenFields(ruleTypes, rule)).toEqual({
			rule_type: 'Staff',
			status: 'Active',
			staff_kind: 'All',
			something_else: 'kept',
		})
		expect(rule.staff_scope_courses).toEqual(['C1'])
	})

	it.each([
		['Staff', '', false],
		['Staff', 'staff_kind=Platform role', false],
		['Staff', 'staff_kind=All', true],
		['Retired', '', false],
	])('%s with %s can be saved: %s', (type, given, complete) => {
		expect(hasRequiredFields(ruleTypes, ruleWith(type, given))).toBe(complete)
	})

	it('flags a rule written against an older vocabulary', () => {
		expect(
			hasUndeclaredFields(
				ruleTypes,
				ruleWith('Staff', 'staff_kind=All, staff_role=Instructor')
			)
		).toBe(true)
		expect(
			hasUndeclaredFields(
				ruleTypes,
				ruleWith('Students of Courses', 'courses=C1')
			)
		).toBe(true)
		expect(
			hasUndeclaredFields(ruleTypes, {
				...ruleWith('Staff', 'staff_kind=All'),
				name: 'RMR-1',
				matches: '3',
			})
		).toBe(false)
	})
})
