import { onScopeDispose, reactive, watch, type Ref } from 'vue'
import {
	onBeforeRouteLeave,
	onBeforeRouteUpdate,
	type RouteLocationNormalized,
	type Router,
} from 'vue-router'
import { createDialog } from '@/utils/dialogs'
import { MODAL_FORM_ROUTES } from '@/components/CommandPalette/paletteTypes'

// Confirm before a navigation discards an unsaved settings form.
// A set, not one slot: Settings.vue renders every panel in a `v-for`, so
// several are registered at once, and one slot would leave earlier panels unguarded.
type DirtyCheck = () => boolean

interface DirtyEntry {
	isDirty: DirtyCheck
	discard?: () => void
}

const registered = new Set<DirtyEntry>()

// Suppressed for the rest of the navigation the user answered, so a redirect
// chained off it does not ask a second time for one decision. Cleared by the
// router's afterEach, which fires once the whole chain settles.
const suppressed = new Set<DirtyEntry>()

// Register a form from its setup; it deregisters itself when that component
// goes away. `discard` is what the form does on Discard: without it the
// guard only stops asking, and the next Save writes the edits anyway.
export function useDirtyGuard(isDirty: DirtyCheck, discard?: () => void) {
	const entry: DirtyEntry = { isDirty, discard }
	registered.add(entry)
	onScopeDispose(() => {
		registered.delete(entry)
		suppressed.delete(entry)
	})
}

export function hasDirtyForms(): boolean {
	return [...registered].some((entry) => entry.isDirty())
}

// Install the guard on the router (Settings.vue does this once). Must abort
// (return false), never navigate: navigating from a guard cancels the pop, and vue-router won't restore the URL.
export function installDirtyGuard(
	router: Router,
	confirm: () => Promise<boolean>
) {
	// A stub router in a test may not have afterEach; the suppression below is
	// then simply never released, which is the old drop-the-checker behaviour.
	const stopAfter = router.afterEach?.(() => suppressed.clear()) ?? (() => {})
	const stopBefore = router.beforeEach(async (to, from) => {
		const dirty = [...registered].filter(
			(entry) => !suppressed.has(entry) && entry.isDirty()
		)
		if (!dirty.length) return true
		// Same view: a query change (the page's filters) is not leaving the form.
		// Another path under the same hash is a different page, so it still asks.
		if (to.path === from.path && to.hash === from.hash) return true

		if (!(await confirm())) return false

		// Throw the edits away, then stop asking for the rest of this navigation.
		// Suppressed rather than deleted, so a form still mounted is guarded
		// again the next time it goes dirty.
		for (const entry of dirty) {
			entry.discard?.()
			suppressed.add(entry)
		}
		return true
	})
	return () => {
		stopBefore()
		stopAfter()
	}
}

// Keys that move on their own (new `modified`/`__last_sync_on` on every
// reload, whether or not anything visible changed); comparing them fires a false prompt.
const VOLATILE = new Set([
	'creation',
	'docstatus',
	'idx',
	'modified',
	'modified_by',
	'owner',
])

const isVolatile = (key: string) => key.startsWith('__') || VOLATILE.has(key)

// Key order is not meaning: sort, and drop volatile keys, before comparing.
const stable = (value: unknown): unknown => {
	if (Array.isArray(value)) return value.map(stable)
	if (value && typeof value === 'object') {
		const out: Record<string, unknown> = {}
		for (const key of Object.keys(value as object).sort()) {
			if (isVolatile(key)) continue
			out[key] = stable((value as Record<string, unknown>)[key])
		}
		return out
	}
	return value
}

const serialize = (value: unknown) => JSON.stringify(stable(value))

// Guard a detail form against the state it loaded with. Re-baseline only
// when a replaced doc was still clean; a dirty prev keeps its baseline.
export function useDirtyDoc(doc: Ref<any>) {
	let pristine: string | null = null
	const snapshot = () => {
		if (pristine === null && doc.value) pristine = serialize(doc.value)
		return pristine
	}
	watch(
		doc,
		(next, prev) => {
			if (!next) return
			// A prev already dirty keeps its baseline; it's a real edit, not a reload.
			if (pristine === null || (prev && serialize(prev) === pristine)) {
				pristine = serialize(next)
			}
		},
		{ immediate: true }
	)
	useDirtyGuard(() => !!doc.value && serialize(doc.value) !== snapshot())

	// A save is the new baseline; re-snapshot, don't latch a flag (a form stays
	// open after save and must be guarded again).
	return {
		markSaved: () => {
			pristine = doc.value ? serialize(doc.value) : null
		},
	}
}

export interface UnsavedChangesSource {
	isDirty: () => boolean
	isSaving: () => boolean
	/** Resolves true once the edits are saved; false leaves the user on the page. */
	save: () => Promise<boolean>
	/** The route param whose change remounts the form, such as `courseName`. */
	param?: string
}

export interface DiscardableChanges extends UnsavedChangesSource {
	/** Puts the stored values back, for a switch that keeps the page mounted. */
	discard: () => void
}

interface DialogContext {
	close: () => void
}

/**
 * Asks whether to save (when the form can), discard or keep unsaved edits.
 * Resolves true to leave, false to stay; dismissing the dialog stays.
 */
export function confirmLeave(
	save?: () => Promise<boolean>,
	onDiscard?: () => void
): Promise<boolean> {
	return new Promise((resolve) => {
		const saveAction = save && {
			label: __('Save and leave'),
			variant: 'solid',
			onClick: async ({ close }: DialogContext) => {
				resolve(await save())
				close()
			},
		}
		const dialog = reactive({
			title: __('Discard unsaved changes?'),
			message: __('You have unsaved changes. Leaving now discards them.'),
			size: 'sm',
			show: false,
			actions: [
				...(saveAction ? [saveAction] : []),
				{
					label: __('Discard'),
					theme: 'red',
					variant: 'subtle',
					onClick: ({ close }: DialogContext) => {
						onDiscard?.()
						resolve(true)
						close()
					},
				},
				{
					label: __('Stay'),
					onClick: ({ close }: DialogContext) => close(),
				},
			],
		})
		// createDialog keeps this same proxy, so Escape and the backdrop are seen here.
		const stop = watch(
			() => dialog.show,
			(open) => {
				if (open) return
				stop()
				resolve(false)
			}
		)
		createDialog(dialog)
	})
}

// A modal form route keeps the page mounted behind it, edits included.
const keepsPage = (to: RouteLocationNormalized): boolean =>
	MODAL_FORM_ROUTES.has(to.name as string)

const guardedPages = new Set<() => boolean>()

/** Whether a mounted page or settings form holds edits a navigation would drop. */
export function hasUnsavedEdits(): boolean {
	return [...guardedPages].some((check) => check()) || hasDirtyForms()
}

/**
 * Confirms before a navigation or a reload drops the form's unsaved edits.
 * Tab and student view switches keep the page mounted, so they pass.
 */
export function useUnsavedChangesGuard(source: UnsavedChangesSource): void {
	const hasUnsavedEdits = (): boolean => source.isDirty() && !source.isSaving()
	guardedPages.add(hasUnsavedEdits)
	onScopeDispose(() => guardedPages.delete(hasUnsavedEdits))

	const guard = (to: RouteLocationNormalized): true | Promise<boolean> => {
		if (!hasUnsavedEdits() || keepsPage(to)) return true
		return confirmLeave(source.save)
	}

	onBeforeRouteLeave(guard)
	onBeforeRouteUpdate((to, from) => {
		const { param } = source
		if (!param || to.params[param] === from.params[param]) return true
		return guard(to)
	})

	// The browser writes the text; both calls are needed for its prompt.
	const warnOnUnload = (event: BeforeUnloadEvent): void => {
		if (!hasUnsavedEdits()) return
		event.preventDefault()
		event.returnValue = ''
	}
	window.addEventListener('beforeunload', warnOnUnload)
	onScopeDispose(() => window.removeEventListener('beforeunload', warnOnUnload))
}

/**
 * Asks about unsaved edits before a switch that keeps the page mounted, such as
 * student view, which shows the stored course or batch. Discard reverts the form.
 * Resolves true to go ahead.
 */
export function confirmUnsavedChanges(
	source: DiscardableChanges
): Promise<boolean> {
	if (!source.isDirty() || source.isSaving()) return Promise.resolve(true)
	return confirmLeave(source.save, source.discard)
}
