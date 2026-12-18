<template>
	<div class="space-y-2.5 rounded-5 border border-outline-gray-2 p-3 text-p-sm">
		<div class="flex items-center justify-between gap-2">
			<span class="flex items-center gap-2 text-p-sm-medium text-ink-gray-8">
				<span class="lucide-award size-4 shrink-0" />
				{{ __('Certificate') }}
			</span>
			<Select
				:modelValue="kind"
				:options="options"
				variant="ghost"
				size="sm"
				:aria-label="__('Certificate')"
				class="-me-2 w-24"
				@update:modelValue="(value) => setKind(value as Kind)"
			/>
		</div>
		<PriceInput
			v-if="kind === 'paid' && resource.doc"
			:currency="resource.doc.currency"
			:amount="resource.doc.course_price"
			:missing="isMissing?.('price')"
			class="-mx-2"
			@update:currency="(value) => setField('currency', value)"
			@update:amount="(value) => setField('course_price', value)"
		/>
		<router-link
			v-if="kind !== 'none'"
			:to="{ hash: '#settings' }"
			class="-mx-2 flex items-center justify-between gap-2 rounded-3 px-2 py-0.5 text-ink-gray-6 hover:bg-surface-gray-2"
		>
			<span class="flex min-w-0 items-center gap-2">
				<span
					class="size-4 shrink-0"
					:class="evaluatorLabel ? 'lucide-user-check' : 'lucide-palette'"
				/>
				<span class="truncate">{{
					evaluatorLabel || __('Design and details')
				}}</span>
			</span>
			<span class="flex shrink-0 items-center gap-0.5 text-ink-gray-6">
				{{ __('Settings') }}
				<span class="lucide-chevron-right size-3.5 rtl:rotate-180" />
			</span>
		</router-link>
		<p v-else class="text-ink-gray-6">{{ __('No certificate.') }}</p>
		<PaymentsAppDialog v-model="needsPaymentsApp" />
	</div>
</template>

<script setup lang="ts">
import { Select } from 'frappe-ui'
import { computed, ref, watch } from 'vue'
import PriceInput from '@/components/InlineEdit/PriceInput.vue'
import PaymentsAppDialog from '@/components/PaymentsAppDialog.vue'
import { useCourseOffer } from '@/composables/useCourseOffer'
import { certificateOffer } from '@/utils/courseForm'
import { getFullNames } from '@/utils/userNames'

type Kind = 'none' | 'free' | 'paid'

/** No certificate, a free one or a paid one. Evaluation is set in Settings. */
const {
	resource,
	isMissing,
	needsPaymentsApp,
	setField,
	setCertificate,
	setPaidCertificate,
} = useCourseOffer()

const kind = computed<Kind>(() => certificateOffer(resource.doc) ?? 'none')

function setKind(value: Kind): void {
	setPaidCertificate(value === 'paid')
	// Left as it was when the certificate could not be sold.
	if (value !== 'paid' || resource.doc?.paid_certificate)
		setCertificate(value !== 'none')
}

const labels: Record<Kind, string> = {
	none: __('None'),
	free: __('Free'),
	paid: __('Paid'),
}

// A paid course already charges, so its certificate can only be free.
const options = computed(() => {
	const kinds: Kind[] = resource.doc?.paid_course
		? ['none', 'free']
		: ['none', 'free', 'paid']
	return kinds.map((value) => ({ label: labels[value], value }))
})

const evaluatorName = ref<string>('')
watch(
	() => resource.doc?.evaluator,
	async (evaluator) => {
		evaluatorName.value = ''
		if (!evaluator) return
		const names = await getFullNames([evaluator])
		if (resource.doc?.evaluator === evaluator)
			evaluatorName.value = names[evaluator]
	},
	{ immediate: true }
)

const evaluatorLabel = computed<string>(() => {
	if (!resource.doc?.evaluation) return ''
	if (!resource.doc.evaluator) return __('No evaluator yet')
	return evaluatorName.value
		? __('Evaluated by {0}').format(evaluatorName.value)
		: ''
})
</script>
