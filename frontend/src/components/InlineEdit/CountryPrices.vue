<template>
	<SettingSwitch
		:modelValue="Boolean(enabled)"
		:label="__('Subsidized pricing')"
		:summary="
			__(
				'Learners billed in the countries you add pay a lower price. Everyone else pays the regular price.'
			)
		"
		@update:modelValue="(on) => (enabled = Boolean(on))"
	/>
	<template v-if="enabled">
		<SettingRow
			v-for="row in prices"
			:key="row.country"
			:label="row.country"
			:summary="percentResult(row)"
		>
			<template #control>
				<div
					role="group"
					:aria-label="row.country"
					class="flex items-start gap-2"
				>
					<div class="flex min-w-0 flex-1 flex-wrap items-center gap-2">
						<FormControl
							type="select"
							:modelValue="row.price_type"
							:options="PRICE_TYPES"
							variant="outline"
							class="w-28"
							:aria-label="__('Price type')"
							@update:modelValue="
							(price_type: LMSPrice['price_type']) =>
								update(row, { price_type, amount: 0, percent_off: 0 })
						"
						/>
						<PriceInput
							v-if="row.price_type === 'Fixed'"
							:amount="row.amount"
							:currency="row.currency || currency"
							@update:amount="(amount) => update(row, { amount })"
							@update:currency="(value) => update(row, { currency: value })"
						/>
						<FormControl
							v-else
							type="number"
							min="0"
							max="99"
							:modelValue="row.percent_off || ''"
							variant="outline"
							class="w-24"
							:aria-label="__('Percent off')"
							@update:modelValue="
							(value: string) => update(row, { percent_off: Number(value) || 0 })
						"
						>
							<template #suffix>
								<span class="text-p-sm text-ink-gray-6" aria-hidden="true"
									>%</span
								>
							</template>
						</FormControl>
					</div>
					<Button
						variant="ghost"
						:aria-label="__('Remove {0}').format(row.country)"
						@click="prices = prices.filter((other) => other !== row)"
					>
						<template #icon>
							<span class="lucide-x size-4" aria-hidden="true" />
						</template>
					</Button>
				</div>
			</template>
		</SettingRow>
		<div class="py-3.5">
			<Link
				:modelValue="''"
				doctype="Country"
				:filters="{ name: ['not in', prices.map((row) => row.country)] }"
				icon="lucide-plus"
				trigger="button"
				variant="subtle"
				:placeholder="__('Add country')"
				:aria-label="__('Add country')"
				@update:modelValue="addRow"
			/>
		</div>
	</template>
</template>

<script setup lang="ts">
import { Button, FormControl } from 'frappe-ui'
import Link from '@/components/Controls/Link.vue'
import PriceInput from '@/components/InlineEdit/PriceInput.vue'
import SettingRow from '@/components/InlineEdit/SettingRow.vue'
import SettingSwitch from '@/components/InlineEdit/SettingSwitch.vue'
import { formatNumberIntoCurrency } from '@/utils'
import type { LMSPrice } from '@/types/lms/LMSPrice'

/** Per-country prices below the regular `amount`, used while `enabled` is on. */
const props = defineProps<{ amount?: number; currency?: string }>()
const prices = defineModel<LMSPrice[]>('prices', { default: () => [] })
const enabled = defineModel<number | boolean | undefined>('enabled')

const PRICE_TYPES = [
	{ label: __('Fixed'), value: 'Fixed' },
	{ label: __('% off'), value: 'Percent Off' },
]

function update(row: LMSPrice, changed: Partial<LMSPrice>): void {
	prices.value = prices.value.map((other) =>
		other === row ? { ...row, ...changed } : other
	)
}

function addRow(country: string): void {
	if (!country || prices.value.some((row) => row.country === country)) return
	prices.value = [
		...prices.value,
		{ country, price_type: 'Fixed', amount: 0, currency: props.currency },
	]
}

// Rounded to whole units, as lms.lms.pricing.get_price charges it.
function percentResult(row: LMSPrice): string {
	if (row.price_type === 'Fixed' || !props.amount) return ''
	const price = Math.round(
		(props.amount * (100 - (row.percent_off || 0))) / 100
	)
	return __('Learners pay {0}').format(
		formatNumberIntoCurrency(price, props.currency)
	)
}
</script>
