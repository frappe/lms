import { describe, expect, it, vi } from 'vitest'
import cases from '../../../lms/tests/fixtures/embed_pattern_cases.json'
import { sanitizeRichHTML } from '@/utils/sanitizeRichHTML'
import { sanitizeOnWrite } from '@/utils/sanitizeOnWrite'
import { safeUrl } from '@/utils/safeUrl'
import { embedFrame, frameSandbox } from '@/utils/blockDom'
import safeHtml from '@/directives/safeHtml'
import { SAFE_HTML_LEVELS, sanitizeAt } from '@/directives/safeHtmlLevels'
import {
	extractIframeSrc,
	getPasteOutcome,
	patternMatches,
} from '@/utils/embeds/trusted'

const LEVELS = Object.keys(SAFE_HTML_LEVELS)
const ATTACK =
	'<img src=x onerror=alert(1)><script>alert(1)</script><form><input></form><p>x<style>a{}</style></p>'

describe('the sanitizers', () => {
	it.each([
		['sanitizeRichHTML', sanitizeRichHTML],
		['sanitizeOnWrite', sanitizeOnWrite],
		...LEVELS.map((level) => [
			level,
			(html: string) => sanitizeAt(level, html),
		]),
	] as [string, (html: string) => string][])(
		'%s drops scripts, handlers and forms',
		(_, clean) => {
			const out = clean(ATTACK)
			expect(out).not.toMatch(/onerror|<script|<input|<form|<style/i)
		}
	)

	it.each(LEVELS)(
		'%s opens every link in a new tab with a safe rel',
		(level) => {
			const out = sanitizeAt(
				level,
				'<a href="https://x.test" target="_self" rel="nofollow">x</a>'
			)
			expect(out).toContain('href="https://x.test"')
			expect(out).toContain('target="_blank"')
			expect(out).toContain('rel="noopener noreferrer"')
		}
	)

	it('narrows from rich to basic to bio', () => {
		const table = '<table><tbody><tr><td>c</td></tr></tbody></table>'
		expect(sanitizeAt('rich', '<div class="a">x</div>')).toBe(
			'<div class="a">x</div>'
		)
		expect(sanitizeAt('basic', table)).toContain('<td>')
		expect(sanitizeAt('bio', table)).not.toContain('<td>')
		expect(sanitizeAt('bio', '<h2>t</h2>')).not.toContain('<h2>')
	})

	it('falls back to the strictest level for an unknown one', () => {
		vi.spyOn(console, 'warn').mockImplementation(() => {})
		expect(sanitizeAt('nonsense', '<h2>t</h2>')).not.toContain('<h2>')
	})

	// Over-sanitizing is silent: a lesson table loses its header scope and still looks right.
	it.each([
		'<table><thead><tr><th scope="col" colspan="2">Marks</th></tr></thead></table>',
		'<img src="/files/d.png" alt="A sequence diagram">',
		'<pre><code class="language-python">print("hi")</code></pre>',
		'<p class="lead" style="color:red" lang="fr" dir="rtl">styled</p>',
	])('keeps authored %s', (html) => {
		expect(sanitizeAt('rich', html)).toBe(html)
		expect(sanitizeOnWrite(html)).toBe(html)
	})

	it('degrades an iframe to a link, or to nothing for a bad scheme', () => {
		const out = sanitizeAt('rich', '<iframe src="https://x.test/e"></iframe>')
		expect(out).toContain('href="https://x.test/e"')
		expect(out).not.toContain('<iframe')
		expect(
			sanitizeAt('rich', '<iframe src="javascript:alert(1)"></iframe>')
		).toBe('')
	})
})

describe('safeUrl', () => {
	it.each([
		['https://example.com/a.pdf', 'https://example.com/a.pdf'],
		['/files/a.pdf', '/files/a.pdf'],
		['/files/a\\b.pdf', '/files/a\\b.pdf'],
		['JaVaScRiPt:alert(1)', undefined],
		['java\tscript:alert(1)', undefined],
		['data:text/html,<script>', undefined],
		['vbscript:msgbox(1)', undefined],
		['//evil.example.com/a.pdf', undefined],
		// A backslash after the leading slash resolves off-origin.
		['/\\evil.example.com/p', undefined],
		[null, undefined],
	])('keeps %j as %j', (url, safe) => {
		expect(safeUrl(url)).toBe(safe)
	})

	it('lets an image opt in to inline raster images only', () => {
		const jpeg = 'data:image/jpeg;base64,AAAA'
		expect(safeUrl(jpeg)).toBeUndefined()
		expect(safeUrl(jpeg, { inlineImage: true })).toBe(jpeg)
		expect(
			safeUrl('data:image/svg+xml;base64,AAAA', { inlineImage: true })
		).toBeUndefined()
	})

	// src="" loads the current page, so a rejected URL makes no frame at all.
	it('builds no block frame for a rejected URL, and none a quote can break out of', () => {
		expect(embedFrame('javascript:alert(1)', {})).toBeUndefined()
		const frame = embedFrame('/files/a" onload="alert(1)', {})
		expect(frame?.getAttributeNames()).toEqual(['sandbox', 'src'])
	})

	it('frames an uploaded page without the site session, and leaves a PDF alone', () => {
		const served =
			'/api/method/lms.lms.doctype.course_lesson.course_lesson.serve_resource?file_url=/private/files/'
		for (const [url, sandboxed] of [
			['/files/page.html', true],
			['/files/page.html?file_url=/files/a.pdf', true],
			['/files/a.pdf/../page.html#a.pdf', true],
			[`${window.location.origin}/files/image.svg`, true],
			[`${served}page.html`, true],
			['/api/method/other_app.api.serve?name=a.pdf', true],
			['/lms/a.pdf', true],
			['/files/Handbook.PDF', false],
			[`${served}a.pdf`, false],
			['https://video.example.com/embed/1', false],
		] as const) {
			const sandbox = embedFrame(url, {})?.getAttribute('sandbox')
			expect(sandbox != null, url).toBe(sandboxed)
			expect(sandbox ?? '').not.toContain('allow-same-origin')
		}
		expect(frameSandbox('https://')).toBe('')
	})

	it('keeps author HTML from covering the page around it', () => {
		const show = (el: HTMLElement, value: string) =>
			safeHtml.mounted?.(el, { arg: 'rich', value } as never, null as never, null)
		const block = document.createElement('div')
		show(block, '<a href="/x" style="position:fixed">x</a>')
		expect(block.style.clipPath).toBe('inset(0)')
		expect(block.style.overflow).toBe('')
		show(block, '<pre>a long line of code</pre>')
		expect(block.style.overflow).toBe('auto hidden')

		// An inline box that wraps is clipped to its first line.
		const span = block.appendChild(document.createElement('span'))
		block.style.clipPath = ''
		show(span, 'a long answer')
		expect(span.style.clipPath).toBe('')
		expect(block.style.clipPath).toBe('inset(0)')
	})
})

describe('trusted embeds', () => {
	const config = {
		disabled_services: ['vimeo'],
		trusted_patterns: ['https://view.genial.ly/*'],
	}

	// The same cases the server's matcher runs.
	it('matches URL patterns as the server does', () => {
		for (const { pattern, url, matches } of cases.cases)
			expect(patternMatches(pattern, url), `${pattern} vs ${url}`).toBe(matches)
		expect(
			patternMatches(
				'https://view.genial.ly/*',
				'https://view.genial.ly/%2E%2e/x'
			)
		).toBe(false)
	})

	it('reads the src out of iframe code', () => {
		expect(
			extractIframeSrc(
				'<script>x</script><iframe src="https://view.genial.ly/a?x=1&amp;y=2"></iframe>'
			)
		).toBe('https://view.genial.ly/a?x=1&y=2')
		expect(extractIframeSrc('<div>no frame</div>')).toBeNull()
	})

	it.each([
		[
			'https://view.genial.ly/a',
			{ kind: 'trusted', embed: 'https://view.genial.ly/a' },
		],
		[
			'<iframe src="https://view.genial.ly/a"></iframe>',
			{ kind: 'trusted', embed: 'https://view.genial.ly/a' },
		],
		['https://vimeo.com/123', { kind: 'blocked', label: 'Vimeo' }],
		['https://example.com/a', { kind: 'none' }],
		['<iframe src="javascript:alert(1)"></iframe>', { kind: 'none' }],
		['<iframe srcdoc="<p>x</p>"></iframe>', { kind: 'none' }],
	])('treats a paste of %s as %o', (paste, outcome) => {
		expect(getPasteOutcome(paste, config)).toEqual(outcome)
	})
})
