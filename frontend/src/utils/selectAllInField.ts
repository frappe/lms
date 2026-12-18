/**
 * The lesson's editor takes Cmd+A for itself, to select its blocks. In a field inside a lesson,
 * such as the chat with Lumi or a quiz answer, the text was then not selected and the cursor
 * went away. Listen with this on the editor's holder, in the capture phase: the key stops there
 * on its way down, so the field's own select-all is all that happens.
 */
export const keepSelectAllInField = (event: KeyboardEvent): void => {
	if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'a') return
	const target = event.target as HTMLElement | null
	if (target?.closest('input, textarea, select, [contenteditable="true"]'))
		event.stopPropagation()
}
