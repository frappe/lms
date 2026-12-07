// Guards the shared option row's slots and its unfilled, bordered look.
// Came with this branch's shared assessment components.
// Added on feat/assessment-visual-redesign with the quiz card restyle.
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import OptionRow from '@/components/Assessment/OptionRow.vue'

describe('OptionRow', () => {
	it('renders the control slot and the default slot', () => {
		const wrapper = mount(OptionRow, {
			slots: {
				control: '<input type="radio" data-testid="control" />',
				default: 'Scheduling work orders',
			},
		})
		expect(wrapper.find('[data-testid="control"]').exists()).toBe(true)
		expect(wrapper.text()).toContain('Scheduling work orders')
	})

	it('is a bordered row with no fill color', () => {
		const wrapper = mount(OptionRow)
		expect(wrapper.classes()).toContain('border')
		expect(wrapper.classes()).not.toContain('bg-surface-gray-3')
	})

	it('shows its letter key and fills it only while selected', () => {
		const idle = mount(OptionRow, { props: { letter: 'B', state: 'idle' } })
		expect(idle.text()).toContain('B')
		expect(idle.html()).not.toContain('bg-surface-gray-7')
		const selected = mount(OptionRow, {
			props: { letter: 'B', state: 'selected' },
		})
		expect(selected.html()).toContain('bg-surface-gray-7')
	})

	it('marks the right answer and a wrong pick, with the explanation inside', () => {
		const right = mount(OptionRow, {
			props: { letter: 'C', state: 'right', tag: 'Right answer' },
			slots: { explanation: 'Kept out of the proceedings until required.' },
		})
		expect(right.classes()).toContain('bg-surface-green-1')
		expect(right.text()).toContain('Right answer')
		expect(right.text()).toContain('Kept out of the proceedings')
		const wrong = mount(OptionRow, {
			props: { letter: 'B', state: 'wrong', tag: 'Your answer' },
		})
		expect(wrong.classes()).toContain('bg-surface-red-1')
	})
})
