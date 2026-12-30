// Cmd+A in a field inside a lesson selects the field's text. The lesson's editor took the key
// for itself, so nothing was selected and the cursor went away.
import { describe, expect, it, vi } from 'vitest'
import { keepSelectAllInField } from '@/utils/selectAllInField'

const press = (inner: string, key: KeyboardEventInit) => {
	const holder = document.createElement('div')
	const editor = document.createElement('div')
	editor.innerHTML = inner
	holder.append(editor)
	document.body.append(holder)
	const editorHeard = vi.fn()
	editor.addEventListener('keydown', editorHeard)
	holder.addEventListener('keydown', keepSelectAllInField, true)
	editor.firstElementChild!.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, ...key }))
	holder.remove()
	return editorHeard
}

describe('select all inside a lesson', () => {
	it('stays with a text field, with Cmd or with Ctrl', () => {
		expect(press('<textarea></textarea>', { key: 'a', metaKey: true })).not.toHaveBeenCalled()
		expect(press('<input />', { key: 'A', ctrlKey: true })).not.toHaveBeenCalled()
	})

	it('still reaches the editor from the lesson text itself', () => {
		expect(press('<p>Lesson text</p>', { key: 'a', metaKey: true })).toHaveBeenCalled()
	})

	it('lets every other key through', () => {
		expect(press('<textarea></textarea>', { key: 'a' })).toHaveBeenCalled()
		expect(press('<textarea></textarea>', { key: 'c', metaKey: true })).toHaveBeenCalled()
	})
})
