import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

import QuizAttempts from '@/components/QuizAttempts.vue'

vi.mock('frappe-ui', () => ({
	Badge: {
		props: ['theme', 'variant'],
		template: '<b :data-theme="theme"><slot /></b>',
	},
}))

// Renders every cell through the slot, one row per attempt, like the real list.
vi.mock('@/components/ResponsiveListView.vue', () => ({
	default: {
		props: ['rows', 'columns'],
		template: `<div><div v-for="row in rows" :key="row.name" class="row">
			<span v-for="column in columns" :key="column.key" :class="column.key">
				<slot name="cell" :column="column" :row="row" :value="row[column.key]" />
			</span></div></div>`,
	},
}))

vi.mock('@/utils/format', () => ({
	timeAgo: (value: string) => `ago:${value}`,
	getDateFormat: () => 'DD-MM-YYYY',
}))

vi.stubGlobal('__', (value: string) => value)
String.prototype.format = function (...args: unknown[]) {
	return this.replace(/\{(\d+)\}/g, (_m: string, i: number) => String(args[i]))
}

const attempt = (
	name: string,
	score: number,
	creation: string,
	passing_percentage = 80,
) => ({
	name,
	creation,
	score,
	score_out_of: 10,
	percentage: score * 10,
	passing_percentage,
})

const mountAttempts = (
	attempts: ReturnType<typeof attempt>[],
	passMark?: number,
	gradedLater = false,
) =>
	mount(QuizAttempts, {
		props: { attempts, passMark, gradedLater },
		global: { mocks: { __: (value: string) => value } },
	})

describe('QuizAttempts', () => {
	it('numbers attempts from the first and marks the best one', () => {
		const wrapper = mountAttempts([
			attempt('S3', 9, '2026-12-16 15:41:00'),
			attempt('S2', 6, '2026-12-12 10:05:00'),
			attempt('S1', 4, '2026-12-08 18:22:00'),
		])
		const rows = wrapper.findAll('.row')
		expect(rows.map((row) => row.find('.attempt').text())).toEqual([
			'#3Best',
			'#2',
			'#1',
		])
		expect(rows[0].find('.score').text()).toBe('9 / 10')
		expect(rows[0].find('.percentage').text()).toBe('90%')
		expect(rows[0].find('.result').text()).toBe('Passed')
		expect(rows[1].find('.result').text()).toBe('Not passed')
		expect(rows[0].find('.submitted').text()).toBe('ago:2026-12-16 15:41:00')
		expect(wrapper.text()).toContain('Best score 90%')
	})

	it('gives a tie to the latest attempt', () => {
		const wrapper = mountAttempts([
			attempt('S2', 9, '2026-12-16 15:41:00'),
			attempt('S1', 9, '2026-12-12 10:05:00'),
		])
		const marks = wrapper.findAll('.attempt').map((cell) => cell.text())
		expect(marks).toEqual(['#2Best', '#1'])
	})

	it('shows no best mark or summary for a single attempt', () => {
		const wrapper = mountAttempts([attempt('S1', 9, '2026-12-16 15:41:00')])
		expect(wrapper.find('.attempt').text()).toBe('#1')
		expect(wrapper.text()).not.toContain('Best score')
	})
	it('leaves out the result for a quiz with no pass mark', () => {
		const wrapper = mountAttempts([attempt('S1', 4, '2026-12-16 15:41:00', 0)])
		expect(wrapper.find('.result').exists()).toBe(false)
		expect(wrapper.text()).not.toContain('Passed')
	})
	it("judges each attempt by the quiz's current pass mark, as lesson completion does", () => {
		const wrapper = mountAttempts([attempt('S1', 6, '2026-12-16 15:41:00', 50)], 80)
		expect(wrapper.find('.result').text()).toBe('Not passed')
	})
	it('shows no result or best attempt while an instructor grades them', () => {
		const wrapper = mountAttempts(
			[
				attempt('S2', 0, '2026-12-16 15:41:00'),
				attempt('S1', 0, '2026-12-12 10:05:00'),
			],
			80,
			true,
		)
		expect(wrapper.find('.result').exists()).toBe(false)
		expect(wrapper.text()).not.toContain('Best')
	})
})
