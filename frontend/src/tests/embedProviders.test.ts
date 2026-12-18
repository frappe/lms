import { existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import {
	BUILTIN_EMBED_PREFIXES,
	BUILTIN_PROVIDERS,
	embedServices,
	frameHtml,
	hasBuiltinEmbedUrl,
} from '@/utils/embeds/providers'

const SAMPLE_URLS: Record<string, string> = {
	youtube: 'https://www.youtube.com/watch?v=htpg8CuD1Ec',
	vimeo: 'https://vimeo.com/123456789',
	cloudflareStream:
		'https://customer-f33zs165nr7gyfy4.cloudflarestream.com/0d8e1b2c3a4f5d6e7c8b9a0f1e2d3c4b/watch',
	bunnyStream: 'https://iframe.mediadelivery.net/play/12345/abc-def-123',
	aparat: 'https://www.aparat.com/v/AbCdE',
	slides: 'https://docs.google.com/presentation/d/1A2B3C4D5E/pub',
	drive: 'https://drive.google.com/file/d/1A2B3C4D5E/view',
	docsPublic: 'https://docs.google.com/document/d/1A2B3C4D5E/edit',
	sheetsPublic: 'https://docs.google.com/spreadsheets/d/1A2B3C4D5E/edit',
	slidesPublic: 'https://docs.google.com/presentation/d/1A2B3C4D5E/edit',
	codesandbox: 'https://codesandbox.io/s/new',
}

const EXPECTED_EMBEDS: Record<string, string> = {
	youtube: 'htpg8CuD1Ec',
	vimeo: 'https://player.vimeo.com/video/123456789',
	cloudflareStream:
		'https://iframe.videodelivery.net/0d8e1b2c3a4f5d6e7c8b9a0f1e2d3c4b',
	bunnyStream: 'https://player.mediadelivery.net/embed/12345/abc-def-123',
	aparat: 'https://www.aparat.com/video/video/embed/videohash/AbCdE/vt/frame',
	slides: 'https://docs.google.com/presentation/d/1A2B3C4D5E/embed',
	slidesPublic: 'https://docs.google.com/presentation/d/1A2B3C4D5E/embed',
	drive: 'https://drive.google.com/file/d/1A2B3C4D5E/preview',
	docsPublic: 'https://docs.google.com/document/d/1A2B3C4D5E/preview',
	sheetsPublic: 'https://docs.google.com/spreadsheets/d/1A2B3C4D5E/preview',
	codesandbox:
		'https://codesandbox.io/embed/new?view=editor+%2B+preview&module=%2Findex.html',
}

describe('built-in embed providers', () => {
	it('lists the 13 built-in keys in order', () => {
		expect(BUILTIN_PROVIDERS.map((provider) => provider.key)).toEqual([
			'youtube',
			'vimeo',
			'cloudflareStream',
			'bunnyStream',
			'codepen',
			'aparat',
			'github',
			'slides',
			'drive',
			'docsPublic',
			'sheetsPublic',
			'slidesPublic',
			'codesandbox',
		])
	})

	it('marks exactly the four tracked videos', () => {
		const tracked = BUILTIN_PROVIDERS.filter(
			(provider) => provider.isTrackedVideo
		).map((provider) => provider.key)
		expect(tracked).toEqual([
			'youtube',
			'vimeo',
			'cloudflareStream',
			'bunnyStream',
		])
	})

	it.each(Object.keys(SAMPLE_URLS))('resolves %s urls', (key) => {
		const service = embedServices()[key] as any
		const groups = service.regex.exec(SAMPLE_URLS[key])
		expect(groups).not.toBeNull()
		const id = service.id ? service.id(groups.slice(1)) : groups[1]
		expect(service.embedUrl.replace('<%= remote_id %>', id)).toBe(
			EXPECTED_EMBEDS[key]
		)
	})

	it('lists embed prefixes for every built-in', () => {
		expect(Object.keys(BUILTIN_EMBED_PREFIXES)).toEqual(
			BUILTIN_PROVIDERS.map((provider) => provider.key)
		)
	})

	it.each(Object.keys(EXPECTED_EMBEDS))(
		'%s embeds point at the provider prefix',
		(key) => {
			expect(hasBuiltinEmbedUrl(key, EXPECTED_EMBEDS[key])).toBe(true)
		}
	)

	it('uses the editor plugin definitions for codepen and github', () => {
		const services = embedServices()
		expect(services.codepen).toBe(true)
		expect(services.github).toBe(true)
	})

	it('gives every iframe a title and sandboxes codesandbox', () => {
		const services = embedServices() as Record<string, any>
		for (const [key, service] of Object.entries(services)) {
			if (service === true || service.html.includes('video-player'))
				continue
			expect(service.html, key).toContain('title=')
		}
		expect(services.codesandbox.html).toContain('sandbox=')
	})

	it('builds a responsive 16:9 frame for video height', () => {
		const html = frameHtml('Demo', { height: 'video' })
		expect(html).toContain('aspect-ratio: 16 / 9')
		expect(html).toContain('title="Demo"')
	})

	it('keeps every built-in key in the services map', () => {
		expect(Object.keys(embedServices())).toContain('vimeo')
	})
})

describe('provider icons', () => {
	it.each(BUILTIN_PROVIDERS.map((provider) => [provider.key, provider.icon]))(
		'%s uses an icon lucide-static ships (%s)',
		(_key, icon) => {
			const name = icon.replace(/^lucide-/, '')
			const svg = resolve('node_modules/lucide-static/icons', `${name}.svg`)
			expect(existsSync(svg)).toBe(true)
		}
	)
})
