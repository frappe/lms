import type { Directive } from 'vue'
import { sanitizeAt } from './safeHtmlLevels'

// Default-safe replacement for v-html. The level is the directive argument:
// v-safe-html:rich, v-safe-html:basic, v-safe-html:bio.
const render = (
	el: HTMLElement,
	level: string | undefined,
	value?: string | null
) => {
	el.innerHTML = sanitizeAt(level, value)
	// Authors style their text, by class too: keep it from covering the page around it.
	// A wrapped inline span would be clipped to its first line, so clip the box it is in.
	const box = (el.tagName === 'SPAN' && el.parentElement) || el
	box.style.clipPath = 'inset(0)'
	// The clip hides what is wider than the box: wrap long words, and scroll tables and code.
	// Not every box scrolls, because a scroll box no longer shares its margins with the next.
	box.style.overflowWrap = 'break-word'
	const isWide = box.querySelector('table, pre, [style*="width"]')
	box.style.overflow = isWide ? 'auto hidden' : ''
}

const safeHtml: Directive<HTMLElement, string | null | undefined> = {
	mounted: (el, binding) => render(el, binding.arg, binding.value),
	updated: (el, binding) => {
		if (binding.value !== binding.oldValue)
			render(el, binding.arg, binding.value)
	},
}

export default safeHtml
