import { describe, expect, it } from 'vitest'
import { sanitizeEditorJs } from '@/utils'

const textOf = (text: string) =>
	sanitizeEditorJs({ blocks: [{ type: 'paragraph', data: { text } }] }).blocks[0]
		.data.text

describe('sanitizeEditorJs', () => {
	it('drops form controls and keeps the text around them', () => {
		const out = textOf(
			'<form action="https://example.com"><label>Name</label><input><button>Go</button></form>'
		)
		expect(out).toBe('NameGo')
	})

	it('keeps inline formatting', () => {
		const text = '<b>Bold</b> <a href="https://example.com">link</a>'
		expect(textOf(text)).toBe(text)
	})
})
