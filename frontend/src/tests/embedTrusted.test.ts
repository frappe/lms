import { describe, expect, it } from 'vitest'
import cases from '../../../lms/tests/fixtures/embed_pattern_cases.json'
import {
	extractIframeSrc,
	getPasteOutcome,
	isEmbedEnabled,
	patternMatches,
} from '@/utils/embeds/trusted'

const config = {
	disabled_services: ['vimeo'],
	trusted_patterns: ['https://view.genial.ly/*'],
}

describe('patternMatches', () => {
	it.each(cases.cases)('$pattern vs $url', ({ pattern, url, matches }) => {
		expect(patternMatches(pattern, url)).toBe(matches)
	})

	it('rejects control characters and encoded dot segments', () => {
		const pattern = 'https://view.genial.ly/*'
		expect(patternMatches(pattern, 'https://view.genial.ly/a\tb')).toBe(false)
		expect(patternMatches(pattern, 'https://view.genial.ly/%2E%2e/x')).toBe(
			false,
		)
	})
})

describe('extractIframeSrc', () => {
	it('decodes the src attribute', () => {
		expect(
			extractIframeSrc(
				'<iframe width="100%" src="https://view.genial.ly/a?x=1&amp;y=2"></iframe>',
			),
		).toBe('https://view.genial.ly/a?x=1&y=2')
	})

	it('handles single quotes and ignores other tags', () => {
		expect(extractIframeSrc("<iframe src='https://view.genial.ly/a'>")).toBe(
			'https://view.genial.ly/a',
		)
		expect(
			extractIframeSrc(
				'<script>alert(1)</script><iframe src="https://view.genial.ly/a">',
			),
		).toBe('https://view.genial.ly/a')
	})

	it('returns null without an iframe', () => {
		expect(extractIframeSrc('<div>no frame</div>')).toBeNull()
	})
})

describe('isEmbedEnabled', () => {
	it('mirrors the server', () => {
		expect(isEmbedEnabled({ service: 'youtube', embed: 'abc' }, config)).toBe(
			true,
		)
		expect(
			isEmbedEnabled(
				{ service: 'vimeo', embed: 'https://player.vimeo.com/video/1' },
				config,
			),
		).toBe(false)
		expect(
			isEmbedEnabled(
				{ service: 'trusted', embed: 'https://view.genial.ly/abc' },
				config,
			),
		).toBe(true)
		expect(
			isEmbedEnabled(
				{ service: 'trusted', embed: 'https://evil.com/x' },
				config,
			),
		).toBe(false)
		expect(isEmbedEnabled({ service: 'mystery' }, config)).toBe(false)
	})
})

describe('isEmbedEnabled for built-ins', () => {
	const open = { disabled_services: [], trusted_patterns: [] }
	const enabled = (service: string, embed?: string) =>
		isEmbedEnabled({ service, embed }, open)

	it('accepts the forms built-ins store', () => {
		expect(enabled('youtube', 'QhA4h6qD4wY')).toBe(true)
		expect(
			enabled('youtube', 'https://www.youtube.com/embed/QhA4h6qD4wY'),
		).toBe(true)
		expect(enabled('vimeo', 'https://player.vimeo.com/video/1?h=abc')).toBe(
			true,
		)
		expect(enabled('codepen', 'https://codepen.io/u/embed/abc')).toBe(true)
	})

	it('rejects a built-in key pointing at another host', () => {
		expect(enabled('codepen', 'https://evil.example')).toBe(false)
		expect(enabled('codepen', 'https://codepen.io.evil.example/x')).toBe(false)
		expect(enabled('codepen', 'https://codepen.io@evil.example/x')).toBe(false)
		expect(
			enabled('drive', 'https://docs.google.com/document/d/1/preview'),
		).toBe(false)
		expect(enabled('youtube', 'https://evil.example/embed/x')).toBe(false)
		expect(enabled('youtube')).toBe(false)
	})
})

describe('getPasteOutcome', () => {
	it('blocks disabled built-ins', () => {
		expect(getPasteOutcome('https://vimeo.com/123456789', config)).toEqual({
			kind: 'blocked',
			label: 'Vimeo',
		})
	})

	it('keeps enabled built-ins', () => {
		expect(
			getPasteOutcome('https://www.youtube.com/watch?v=abc', config),
		).toEqual({ kind: 'builtin', service: 'youtube' })
	})

	it('trusts matching links and iframe code', () => {
		const url = 'https://view.genial.ly/a'
		const outcome = { kind: 'trusted', embed: url }
		expect(getPasteOutcome(url, config)).toEqual(outcome)
		expect(getPasteOutcome(`<iframe src="${url}"></iframe>`, config)).toEqual(
			outcome,
		)
	})

	it('ignores unknown links', () => {
		expect(
			getPasteOutcome('https://view.genial.ly/a', {
				disabled_services: [],
				trusted_patterns: [],
			}),
		).toEqual({ kind: 'none' })
	})

	it('blocks disabled codepen and github pastes', () => {
		const disabled = {
			disabled_services: ['codepen', 'github'],
			trusted_patterns: [],
		}
		expect(getPasteOutcome('https://codepen.io/u/pen/abc', disabled)).toEqual({
			kind: 'blocked',
			label: 'CodePen',
		})
		expect(getPasteOutcome('https://gist.github.com/u/abc', disabled)).toEqual({
			kind: 'blocked',
			label: 'GitHub Gist',
		})
	})

	it('blocks a disabled youtube iframe', () => {
		const disabled = { disabled_services: ['youtube'], trusted_patterns: [] }
		expect(
			getPasteOutcome(
				'<IFRAME src=" https://www.youtube.com/embed/abc "></IFRAME>',
				disabled,
			),
		).toEqual({ kind: 'blocked', label: 'YouTube' })
	})

	it.each([
		'<iframe src="javascript:alert(1)"></iframe>',
		'<iframe src="data:text/html,x"></iframe>',
		'<iframe src="//evil.com/x"></iframe>',
		'<iframe srcdoc="<p>x</p>"></iframe>',
	])('does not trust %s', (code) => {
		const open = { disabled_services: [], trusted_patterns: ['https://*/*'] }
		expect(getPasteOutcome(code, config).kind).toBe('none')
		expect(getPasteOutcome(code, open).kind).not.toBe('trusted')
	})
})
