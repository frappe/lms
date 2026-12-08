import Embed from '@editorjs/embed'
import type { EmbedData } from '@editorjs/embed'
import type EditorJS from '@editorjs/editorjs'
import type { BlockAPI } from '@editorjs/editorjs'
import { toast } from 'frappe-ui'
import { getEmbedConfig } from '@/utils/embeds/config'
import {
	getPastedUrl,
	getPasteOutcome,
	type PasteOutcome,
} from '@/utils/embeds/trusted'
import { escapeHTML } from '@/utils/format'

const IFRAME_CODE = /<iframe/i
// Pastes into these keep their raw text.
const LITERAL_TOOLS = new Set(['codeBox', 'code', 'embed'])

/** The block data the Embed plugin builds for a built-in provider link. */
export function getBuiltinEmbedData(
	service: string,
	source: string,
): EmbedData {
	const definition = Embed.services[service]
	const getId = definition.id ?? ((groups: string[]) => groups[0])
	const groups = (definition.regex.exec(source) as RegExpExecArray).slice(1)
	const embed = definition.embedUrl.replace(/<%= remote_id %>/g, getId(groups))
	const { width, height } = definition
	return { service, source, embed, width, height }
}

/** Embed block data for a builtin or trusted paste outcome; null otherwise. */
export function getEmbedBlockData(
	outcome: PasteOutcome,
	url: string,
): EmbedData | null {
	if (outcome.kind === 'builtin')
		return getBuiltinEmbedData(outcome.service, url)
	if (outcome.kind === 'trusted')
		return { service: 'trusted', source: outcome.embed, embed: outcome.embed }
	return null
}

export function warnEmbedTurnedOff(label: string): void {
	toast.warning(__('{0} embeds are turned off').format(label))
}

// Only plain text: rich HTML with an iframe in it is a page, not a snippet.
function getPastedIframeCode(event: ClipboardEvent): string | null {
	const text = event.clipboardData?.getData('text/plain') ?? ''
	return IFRAME_CODE.test(text) ? text : null
}

// The text block being pasted into; null for code blocks and non-block inputs.
function getPasteBlock(
	event: ClipboardEvent,
	editor: EditorJS,
): BlockAPI | null {
	const target = event.target as HTMLElement | null
	if (!target?.closest?.('[contenteditable="true"]')) return null
	const id = target.closest<HTMLElement>('.ce-block')?.dataset.id
	const block = id ? editor.blocks.getById(id) : null
	return block && !LITERAL_TOOLS.has(block.name) ? block : null
}

function insertAtBlock(
	editor: EditorJS,
	block: BlockAPI,
	type: string,
	data: Record<string, unknown>,
): void {
	const index = editor.blocks.getBlockIndex(block.id)
	const replace = block.isEmpty
	editor.blocks.insert(
		type,
		data,
		undefined,
		replace ? index : index + 1,
		true,
		replace,
	)
}

/**
 * Turns pasted iframe code into an embed block. Editor.js only matches paste
 * patterns on short single-line text, so real embed snippets need this.
 */
export function handleIframePaste(
	event: ClipboardEvent,
	editor: EditorJS,
): void {
	const text = getPastedIframeCode(event)
	const block = text ? getPasteBlock(event, editor) : null
	if (!text || !block) return
	const outcome = getPasteOutcome(text, getEmbedConfig())
	if (outcome.kind === 'none') return
	event.preventDefault()
	event.stopPropagation()
	const url = getPastedUrl(text) as string
	if (outcome.kind === 'blocked') warnEmbedTurnedOff(outcome.label)
	const data = getEmbedBlockData(outcome, url)
	if (data) insertAtBlock(editor, block, 'embed', { ...data })
	else insertAtBlock(editor, block, 'paragraph', { text: escapeHTML(url) })
}

/** Listens before Editor.js does; returns the cleanup. */
export function listenForIframePaste(
	holder: HTMLElement,
	getEditor: () => EditorJS | null,
): () => void {
	const listener = (event: ClipboardEvent) => {
		const editor = getEditor()
		if (editor) handleIframePaste(event, editor)
	}
	holder.addEventListener('paste', listener, true)
	return () => holder.removeEventListener('paste', listener, true)
}
