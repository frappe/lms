// Subsidized pricing per country: adding and removing countries, Fixed versus
// percent off, and what learners in a percent-off country pay.
import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import type { LMSPrice } from '@/types/lms/LMSPrice'

vi.mock('frappe-ui', () => ({
	Button: { emits: ['click'], template: `<button @click="$emit('click')" />` },
	FormControl: {
		props: ['modelValue', 'type', 'options'],
		emits: ['update:modelValue'],
		template: `<select
			v-if="type === 'select'"
			:value="modelValue"
			@change="$emit('update:modelValue', $event.target.value)"
		>
			<option v-for="option in options" :value="option.value">{{ option.label }}</option>
		</select>
		<input
			v-else
			:value="modelValue"
			@input="$emit('update:modelValue', $event.target.value)"
		/>`,
	},
}))
vi.mock('@/components/Controls/Link.vue', () => ({
	default: {
		props: ['filters'],
		emits: ['update:modelValue'],
		template: `<input
			data-testid="add"
			:data-excluded="filters.name[1].join(',')"
			@change="$emit('update:modelValue', $event.target.value)"
		/>`,
	},
}))
vi.mock('@/components/InlineEdit/PriceInput.vue', () => ({
	default: {
		props: ['amount', 'currency'],
		emits: ['update:amount'],
		template: `<input
			data-testid="amount"
			:data-currency="currency"
			:value="amount"
			@input="$emit('update:amount', Number($event.target.value))"
		/>`,
	},
}))
vi.mock('@/components/InlineEdit/SettingSwitch.vue', () => ({
	default: {
		props: ['modelValue'],
		emits: ['update:modelValue'],
		template: `<button
			data-testid="switch"
			@click="$emit('update:modelValue', !modelValue)"
		/>`,
	},
}))
vi.mock('@/components/InlineEdit/SettingRow.vue', () => ({
	default: {
		props: ['label', 'summary'],
		template: `<div data-testid="row" :data-country="label">
			<p data-testid="summary">{{ summary }}</p>
			<slot name="control" />
		</div>`,
	},
}))
vi.mock('@/utils', () => ({
	formatNumberIntoCurrency: (price: number, currency: string) =>
		`${currency} ${price}`,
}))

import CountryPrices from '@/components/InlineEdit/CountryPrices.vue'

const INDIA: LMSPrice = {
	country: 'India',
	price_type: 'Fixed',
	amount: 500,
	currency: 'INR',
}
const BRAZIL: LMSPrice = {
	country: 'Brazil',
	price_type: 'Percent Off',
	percent_off: 33,
}

function mountPrices(prices: LMSPrice[], enabled: number | boolean = 1) {
	const wrapper = mount(CountryPrices, {
		props: {
			amount: 1001,
			currency: 'USD',
			enabled,
			prices,
			'onUpdate:prices': (value: LMSPrice[]) =>
				wrapper.setProps({ prices: value }),
			'onUpdate:enabled': (value: number | boolean | undefined) =>
				wrapper.setProps({ enabled: value }),
		},
		global: { mocks: { __ } },
	})
	return wrapper
}

const latestPrices = (wrapper: ReturnType<typeof mountPrices>) =>
	wrapper.emitted('update:prices')!.at(-1)![0] as LMSPrice[]

const rowOf = (wrapper: ReturnType<typeof mountPrices>, country: string) =>
	wrapper.find(`[data-country="${country}"]`)

describe('CountryPrices', () => {
	it('shows the countries only while subsidized pricing is on', async () => {
		const wrapper = mountPrices([INDIA], 0)
		expect(wrapper.find('[data-testid="row"]').exists()).toBe(false)

		await wrapper.find('[data-testid="switch"]').trigger('click')
		expect(wrapper.emitted('update:enabled')).toEqual([[true]])
		expect(rowOf(wrapper, 'India').exists()).toBe(true)
	})

	it('adds a country as a Fixed price in the course currency', async () => {
		const wrapper = mountPrices([INDIA])
		await wrapper.find('[data-testid="add"]').setValue('Kenya')
		expect(latestPrices(wrapper)).toEqual([
			INDIA,
			{ country: 'Kenya', price_type: 'Fixed', amount: 0, currency: 'USD' },
		])
		expect(
			wrapper.find('[data-testid="add"]').attributes('data-excluded')
		).toBe('India,Kenya')
	})

	it('does not add a country twice', async () => {
		const wrapper = mountPrices([INDIA])
		await wrapper.find('[data-testid="add"]').setValue('India')
		expect(wrapper.emitted('update:prices')).toBeUndefined()
	})

	it('removes only the country whose button is pressed', async () => {
		const wrapper = mountPrices([INDIA, BRAZIL])
		await rowOf(wrapper, 'Brazil')
			.find('button[aria-label="Remove Brazil"]')
			.trigger('click')
		expect(latestPrices(wrapper)).toEqual([INDIA])
	})

	it('starts a percent off from zero when the price type changes', async () => {
		const wrapper = mountPrices([INDIA, BRAZIL])
		await rowOf(wrapper, 'India').find('select').setValue('Percent Off')
		expect(latestPrices(wrapper)).toEqual([
			{ ...INDIA, price_type: 'Percent Off', amount: 0, percent_off: 0 },
			BRAZIL,
		])
		expect(
			rowOf(wrapper, 'India').find('[data-testid="amount"]').exists()
		).toBe(false)
	})

	it('starts a Fixed price from zero when the price type changes', async () => {
		const wrapper = mountPrices([BRAZIL])
		await rowOf(wrapper, 'Brazil').find('select').setValue('Fixed')
		expect(latestPrices(wrapper)).toEqual([
			{ ...BRAZIL, price_type: 'Fixed', amount: 0, percent_off: 0 },
		])
	})

	it('edits one fixed amount and keeps its own currency', async () => {
		const wrapper = mountPrices([INDIA, BRAZIL])
		const amount = rowOf(wrapper, 'India').find('[data-testid="amount"]')
		expect(amount.attributes('data-currency')).toBe('INR')
		await amount.setValue('450')
		expect(latestPrices(wrapper)).toEqual([{ ...INDIA, amount: 450 }, BRAZIL])
	})

	it('shows what learners pay after the percent off, rounded', async () => {
		const wrapper = mountPrices([BRAZIL])
		const row = rowOf(wrapper, 'Brazil')
		expect(row.find('[data-testid="summary"]').text()).toBe(
			'Learners pay USD 671'
		)
		await row.find('input').setValue('50')
		expect(latestPrices(wrapper)).toEqual([{ ...BRAZIL, percent_off: 50 }])
		expect(
			rowOf(wrapper, 'Brazil').find('[data-testid="summary"]').text()
		).toBe('Learners pay USD 501')
	})

	it('treats a percent that is not a number as no discount', async () => {
		const wrapper = mountPrices([BRAZIL])
		await rowOf(wrapper, 'Brazil').find('input').setValue('abc')
		expect(latestPrices(wrapper)).toEqual([{ ...BRAZIL, percent_off: 0 }])
	})
})
