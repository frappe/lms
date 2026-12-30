import Embed from '@editorjs/embed'
import type { EmbedData, EmbedOptions, EmbedPasteEvent } from '@editorjs/embed'
import type { BlockAPI } from '@editorjs/editorjs'
import { usersStore } from '@/stores/user'
import { getEmbedConfig } from '@/utils/embeds/config'
import {
	getEmbedBlockData,
	warnEmbedTurnedOff,
} from '@/utils/embeds/paste'
import { YOUTUBE_VIDEO_ID, frameHtml } from '@/utils/embeds/providers'
import {
	getPastedUrl,
	getPasteOutcome,
	isEmbedEnabled,
} from '@/utils/embeds/trusted'
import { escapeHTML } from '@/utils/format'

const EXTERNAL_URL = /^https?:\/\/[^\s\\\u0000-\u001f\u007f]+$/i
const TRUSTED_SANDBOX =
	'allow-scripts allow-same-origin allow-popups allow-forms allow-presentation'

// `data.embed` becomes the iframe's src, so only an external http(s) URL is
// framed. YouTube stores a bare video id, which Plyr turns into its own URL.
export const isSafeEmbedSource = (
	service: unknown,
	embed: unknown
): boolean => {
	if (typeof embed !== 'string') return false
	if (service === 'youtube' && YOUTUBE_VIDEO_ID.test(embed)) return true
	if (!EXTERNAL_URL.test(embed)) return false
	try {
		return new URL(embed).hostname !== window.location.hostname
	} catch {
		return false
	}
}

// Editor.js takes paste patterns as RegExps; this one defers to the trusted
// patterns in settings, read at paste time.
class TrustedUrlPattern extends RegExp {
	static get [Symbol.species]() {
		return RegExp
	}

	constructor() {
		super('^(\\S+)$')
	}

	exec(text: string): RegExpExecArray | null {
		const data = { service: 'trusted', embed: text }
		return isEmbedEnabled(data, getEmbedConfig()) ? super.exec(text) : null
	}
}

function trustedServices() {
	const html = frameHtml(__('Embedded content'), {
		height: 'video',
		sandbox: TRUSTED_SANDBOX,
	}).replace(
		'<iframe ',
		'<iframe referrerpolicy="strict-origin-when-cross-origin" loading="lazy" '
	)
	const service = { embedUrl: '<%= remote_id %>', html }
	return {
		trusted: { ...service, regex: new TrustedUrlPattern() },
		// One-line snippets; longer ones go through listenForIframePaste.
		trustedIframe: { ...service, regex: /^\s*<iframe[\s\S]*<\/iframe>\s*$/i },
	}
}

export class SafeEmbed extends Embed {
	block?: BlockAPI
	heldCaption?: string

	constructor(options: EmbedOptions) {
		super(options)
		this.block = options.block
	}

	static prepare({ config = {} }: Parameters<typeof Embed.prepare>[0]): void {
		const services = { ...config.services, ...trustedServices() }
		super.prepare({ config: { ...config, services } })
	}

	render(): HTMLElement {
		const { service, embed } = this.data
		if (!isSafeEmbedSource(service, embed))
			return this.show(document.createElement('div'))
		if (!isEmbedEnabled(this.data, getEmbedConfig())) {
			this.heldCaption = this.data.caption
			return this.show(this.renderPlaceholder(this.data))
		}
		const element = super.render()
		// Plyr swaps out .video-player, escaping Embed's own loading state;
		// utils/plyr clears this class once the player is ready.
		if (element.querySelector('.video-player'))
			element.classList.add('embed-tool--player-loading')
		return element
	}

	onPaste(event: EmbedPasteEvent): void {
		const text = event.detail.data
		const outcome = getPasteOutcome(text, getEmbedConfig())
		const url = getPastedUrl(text)
		const data = url ? getEmbedBlockData(outcome, url) : null
		if (data) {
			this.data = data
			return
		}
		if (outcome.kind === 'blocked') warnEmbedTurnedOff(outcome.label)
		this.replaceWithParagraph(url ?? text)
	}

	replaceWithParagraph(text: string): void {
		if (!this.block) return
		const index = this.api.blocks.getBlockIndex(this.block.id)
		const data = { text: escapeHTML(text) }
		this.api.blocks.insert('paragraph', data, undefined, index, true, true)
	}

	renderPlaceholder(data: EmbedData): HTMLElement {
		const placeholder = document.createElement('div')
		placeholder.classList.add(this.api.styles.block, 'embed-tool--off')
		placeholder.append(paragraph(__('This embed is turned off')))
		const url = [data.source, data.embed].find(
			(value) => typeof value === 'string' && EXTERNAL_URL.test(value)
		)
		if (usersStore().userResource.data?.is_moderator && url)
			placeholder.append(
				sourceLink(url),
				paragraph(__('Turn it on in Settings > Lesson embeds'))
			)
		return placeholder
	}

	// The base data getter reads the caption from the rendered caption input,
	// which a placeholder does not have.
	save(): EmbedData {
		const caption = this.heldCaption
		const data = super.save()
		return this.element?.classList.contains('embed-tool--off')
			? { ...data, caption }
			: data
	}

	show(element: HTMLElement): HTMLElement {
		this.element = element
		return element
	}
}

function paragraph(text: string): HTMLElement {
	const element = document.createElement('p')
	element.textContent = text
	return element
}

function sourceLink(url: string): HTMLElement {
	const link = document.createElement('a')
	link.href = url
	link.textContent = url
	link.target = '_blank'
	link.rel = 'noopener noreferrer'
	return link
}
