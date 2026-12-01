// Nav taxonomy for the phone layout: which destinations stay on the fixed
// bottom bar, and how the rest are grouped on the You page.

export interface NavLink {
	label: string
	/** A lucide name, or a component of our own (Flow's mark). */
	icon: string | object
	to?: string
	/** Opens something in place instead of going to `to`, such as Flow's panel. */
	action?: string
	activeFor?: string[]
	/** Drawn as the user's avatar rather than as `icon`. Only the You tab is. */
	avatar?: boolean
}

// Primaries are picked out of the admin-configured sidebar links, so disabling
// a link in settings drops its tab too. Four make the bar; the first four found,
// so on a site with skills they take the slot Programs had, and Programs moves to
// the You page.
export const PRIMARY_LABELS: readonly string[] = [
	'Home',
	'Skills',
	'Courses',
	'Batches',
	'Programs',
]

// Hardcoded rather than matched against `sidebarLinks`, which arrive
// asynchronously and left a signed-out visitor with an empty bar until the
// settings call resolved. Mirrors CRM's components/Mobile/MobileSidebar.vue.
// `pickPrimaryTabs` still hides any the admin has switched off.
export const GUEST_TABS: readonly NavLink[] = [
	{
		label: 'Courses',
		icon: 'BookOpen',
		to: 'Courses',
		activeFor: ['Courses', 'CourseDetail', 'Lesson'],
	},
	{
		label: 'Batches',
		icon: 'Users',
		to: 'Batches',
		activeFor: ['Batches', 'BatchDetail'],
	},
	{
		label: 'Jobs',
		icon: 'Briefcase',
		to: 'Jobs',
		activeFor: ['Jobs', 'JobDetail'],
	},
	{
		label: 'Statistics',
		icon: 'TrendingUp',
		to: 'Statistics',
		activeFor: ['Statistics'],
	},
	// No route: it leaves the SPA, so MobileLayout sends this one to Frappe's
	// server-rendered /login rather than through vue-router.
	{ label: 'Log in', icon: 'LogIn' },
]

// The last slot on the bar. It is the user's own face rather than a glyph,
// which is what makes the bar read as "you" instead of "menu", the detail
// Gameplan's /g/more gets right and an ellipsis does not.
const YOU_TAB: NavLink = {
	label: 'You',
	icon: 'UserRound',
	to: 'MobileYou',
	activeFor: ['MobileYou'],
	avatar: true,
}

// Five slots: four primaries plus YOU_TAB, which always keeps its place. Widen
// this and the column widths together, or not at all.
const MAX_PRIMARY_TABS = 5

const SECTION_MAP: Record<string, readonly string[]> = {
	LEARN: [
		'Programs',
		'Batches',
		'Quizzes',
		'Assignments',
		'Programming Exercises',
	],
	DISCOVER: ['Jobs', 'Statistics'],
	// Named only for their order: Flow sits under Certifications.
	MORE: ['Certifications', 'Flow'],
}

/** Where a label falls among its section's named labels; unnamed ones come after. */
export function orderInSection(label: string): number {
	const labels = SECTION_MAP[sectionFor(label)] ?? []
	const index = labels.indexOf(label)
	return index < 0 ? labels.length : index
}

// Session actions belong to the account group no matter which list they
// arrived in. Quizzes and friends reach us through the same `otherLinks`
// array, and they are course content, not account settings.
const ACCOUNT_LABELS: readonly string[] = [
	'Notifications',
	'Profile',
	'Log in',
	'Log out',
]

export function sectionFor(label: string): string {
	if (ACCOUNT_LABELS.includes(label)) return 'ACCOUNT'
	for (const [section, labels] of Object.entries(SECTION_MAP)) {
		if (labels.includes(label)) return section
	}
	return 'MORE'
}

// Five columns on a 375px phone leave ~67px of text each: roughly ten
// characters at 12px, which every default tab clears. The map is the one place
// to shorten a label that does not fit, rather than letting `truncate` clip a
// word.
const SHORT_TAB_LABELS: Record<string, string> = {
	'Programming Exercises': 'Exercises',
}

export function tabLabel(label: string): string {
	return SHORT_TAB_LABELS[label] || label
}

// What `get_sidebar_settings` can hand back, and what each shape means.
export type SidebarVisibility = Record<string, unknown> | unknown[] | null

// `get_sidebar_settings` returns a bare `[]` (a list, where the settled case
// is an object) when the caller is a guest and guest access is off. That is an
// answer, not a silence: nothing in the app is browsable at all, so it must not
// be read as "no flags matched, keep everything".
export function isGuestAccessRevoked(visibility?: SidebarVisibility): boolean {
	return Array.isArray(visibility)
}

// Rows (and labels) that cannot be switched off, mirroring the server's own
// refusal. One Set: `sidebarRows.ts` re-exports this rather than keeping
// its own copy that could drift.
export const LOCKED_VISIBLE: ReadonlySet<string> = new Set(['home'])

// A payload can carry rows and still not be seeded: an unpatched site answers
// with old Web Pages and no `Built-in` row, which would drop every built-in
// link including Home if read as the whole sidebar. `sidebarRows.ts` shares
// this fallback predicate after the two disagreed on an empty payload once.
export function hasBuiltInRow(rows: unknown): boolean {
	return (
		Array.isArray(rows) &&
		rows.some(
			(row) => (row as { item_type?: string })?.item_type === 'Built-in'
		)
	)
}

// Flags are keyed by the lowercased, underscored label, same as row `name1`,
// so this reads rows when present and flat keys otherwise. A label the
// settings say nothing about always stays, as does everything while
// `visibility` is unresolved: an empty bar is worse than a stray destination.
// A locked label can never be switched off, mirroring the server's refusal.
export function isLinkEnabled(
	label: string,
	visibility?: SidebarVisibility
): boolean {
	if (!visibility || isGuestAccessRevoked(visibility)) return true
	const key = label.toLowerCase().split(' ').join('_')
	if (LOCKED_VISIBLE.has(key)) return true

	const rows = (visibility as Record<string, unknown>).sidebar_rows
	if (hasBuiltInRow(rows)) {
		const row = (rows as { name1?: string; hidden?: number }[]).find(
			(candidate) => candidate.name1 === key
		)
		return row ? !row.hidden : true
	}

	if (!(key in visibility)) return true
	return Boolean(parseInt(String((visibility as Record<string, unknown>)[key])))
}

export function pickPrimaryTabs(
	sidebarLinks: readonly NavLink[],
	isSignedIn: boolean,
	// Signed-in tabs are matched against `sidebarLinks`, which the caller has
	// already filtered; only the guest set needs this.
	visibility?: SidebarVisibility
): NavLink[] {
	if (!isSignedIn) {
		// Guest access withdrawn: every in-app destination goes. Only Log in
		// survives, because it leaves the SPA for Frappe's own /login and is the
		// one thing such a visitor can still do.
		if (isGuestAccessRevoked(visibility))
			return GUEST_TABS.filter((tab) => !tab.to)
		return GUEST_TABS.filter((tab) => isLinkEnabled(tab.label, visibility))
	}

	const picked: NavLink[] = []
	for (const label of PRIMARY_LABELS) {
		const link = sidebarLinks.find((item) => item.label === label)
		if (link) picked.push(link)
	}
	return [...picked.slice(0, MAX_PRIMARY_TABS - 1), YOU_TAB]
}

// Everything that did not make the bottom bar, in the order it arrived.
//
// `sidebarLinks` and `otherLinks` overlap. Programs is spliced into the
// sidebar list while the moderator extras are appended to the other list, and
// a re-entrant reload can leave the same label in both. Dedupe by label so a
// destination is never offered twice.
export function overflowLinks(
	sidebarLinks: readonly NavLink[],
	otherLinks: readonly NavLink[],
	primaryLabels: readonly string[]
): NavLink[] {
	const primary = new Set(primaryLabels)
	const seen = new Set<string>()
	const items: NavLink[] = []

	for (const link of [...sidebarLinks, ...otherLinks]) {
		if (primary.has(link.label) || seen.has(link.label)) continue
		seen.add(link.label)
		items.push(link)
	}

	return items
}
