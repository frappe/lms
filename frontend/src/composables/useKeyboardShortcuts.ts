import { onBeforeUnmount, onMounted, unref } from 'vue'
import type { Ref } from 'vue'
import { ASSESSMENT_BLOCK_SELECTOR } from '@/utils/blockMount'

// Ported from apps/crm/frontend/src/composables/useKeyboardShortcuts.js
// (typed for LMS). A shortcut is matched either by `keys` (KeyboardEvent.key,
// one or many) or by a custom `match` predicate.

type ShortcutAction = (e: KeyboardEvent) => void

interface ShortcutDef {
	keys?: string | string[]
	match?: (e: KeyboardEvent) => boolean
	guard?: (e: KeyboardEvent) => boolean
	action: ShortcutAction
	preventDefault?: boolean
	stopPropagation?: boolean
}

interface KeyboardShortcutsOptions {
	active?: boolean | Ref<boolean> | (() => boolean)
	shortcuts: readonly ShortcutDef[]
	ignoreTyping?: boolean
	target?: EventTarget | null
	skipWhenDialogOpen?: boolean
}

interface KeyboardShortcutsHandle {
	stop: () => void
}

// shortcut: frappe-ui keeps its dialog.* stack under this key but does not export it; switch to its export once frappe-ui has one.
const isDialogOpen = (): boolean =>
	Boolean(
		(globalThis as Record<symbol, any>)[Symbol.for('frappe-ui.dialog-stack')]
			?.dialogs.value.length
	)

function isTypingEvent(e: KeyboardEvent): boolean {
	const el = e.target as HTMLElement | null
	if (!el) return false
	const tag = el.tagName
	return (
		el.isContentEditable ||
		tag === 'INPUT' ||
		tag === 'TEXTAREA' ||
		tag === 'SELECT' ||
		Boolean(el.closest?.('[contenteditable="true"]')) ||
		// LMS rich-text editors (Tiptap/EditorJS) expose a ProseMirror surface
		// that isn't always reported as contenteditable on the event target.
		Boolean(el.closest?.('.ProseMirror'))
	)
}

function matchShortcut(def: ShortcutDef, e: KeyboardEvent): boolean {
	if (def.match) return def.match(e)
	if (!def.keys) return false
	const keys = Array.isArray(def.keys) ? def.keys : [def.keys]
	return keys.some((k) => k === e.key)
}

export function useKeyboardShortcuts(
	options: KeyboardShortcutsOptions
): KeyboardShortcutsHandle {
	const {
		active = true,
		shortcuts,
		ignoreTyping = true,
		target = typeof window !== 'undefined' ? window : null,
		skipWhenDialogOpen = true,
	} = options

	const handler = (e: KeyboardEvent): void => {
		if (!target) return
		const isActive = typeof active === 'function' ? active() : unref(active)
		if (!isActive) return
		if (ignoreTyping && isTypingEvent(e)) return
		if (skipWhenDialogOpen && isDialogOpen()) return

		for (const def of shortcuts) {
			if (!def) continue
			if (def.guard && !def.guard(e)) continue
			if (matchShortcut(def, e)) {
				if (def.preventDefault !== false) e.preventDefault()
				if (def.stopPropagation) e.stopPropagation()
				def.action(e)
				break
			}
		}
	}

	onMounted(() => {
		target?.addEventListener('keydown', handler as EventListener)
	})
	onBeforeUnmount(() => {
		target?.removeEventListener('keydown', handler as EventListener)
	})

	return {
		stop: () =>
			target?.removeEventListener('keydown', handler as EventListener),
	}
}

// Ctrl+S (Cmd+S on mac): the shared "save" combo every form uses.
export function saveShortcut(action: ShortcutAction): ShortcutDef {
	return {
		match: (e) => (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's',
		action,
	}
}

// Blocks in a lesson share its window, so every block's shortcuts hear every
// keydown. This passes a key only when it was pressed inside the same
// assessment block as `el`, and always passes outside any block.
export function sameBlock(
	el: Ref<HTMLElement | null>
): (e: KeyboardEvent) => boolean {
	return (e) => {
		const home = el.value?.closest(ASSESSMENT_BLOCK_SELECTOR)
		if (!home) return true
		return e.target instanceof Node && home.contains(e.target)
	}
}
