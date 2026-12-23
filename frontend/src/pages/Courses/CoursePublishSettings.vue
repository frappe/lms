<template>
	<SettingsGroup :title="__('Access')" icon="lucide-door-open">
		<SettingSwitch
			v-for="row in accessRows"
			:key="row.label"
			:label="row.label"
			:summary="row.summary"
			:modelValue="row.value"
			@update:modelValue="row.set"
		/>
	</SettingsGroup>

	<!-- A course built with AI puts how it teaches and what passing means right after who may
	     join, ahead of pricing and the rest. -->
	<slot />

	<!-- Only a Moderator sets prices; the server refuses anyone else. -->
	<SettingsGroup
		v-if="canPublish"
		:title="__('Pricing')"
		icon="lucide-credit-card"
	>
		<SettingSwitch
			:label="__('Paid course')"
			:summary="__('Learners pay to enroll.')"
			:modelValue="Boolean(doc.paid_course)"
			@update:modelValue="setPaidCourse"
		/>
		<SettingRow v-if="doc.paid_course" :label="__('Course price')">
			<template #control>
				<PriceInput
					:currency="doc.currency"
					:amount="doc.course_price"
					:missing="isMissing?.('price')"
					@update:currency="(value) => setField('currency', value)"
					@update:amount="(value) => setField('course_price', value)"
				/>
			</template>
		</SettingRow>
		<CountryPrices
			v-if="doc.paid_course"
			v-bind="countryPrices"
			v-on="countryPriceEvents"
		/>
	</SettingsGroup>

	<SettingsGroup :title="__('Certificate')" icon="lucide-award">
		<SettingSwitch
			:label="__('Certificate')"
			:summary="certificateSummary"
			:disabled="isCertificateLocked"
			:modelValue="Boolean(doc.enable_certification)"
			@update:modelValue="setCertificate"
		/>
		<template v-if="doc.enable_certification">
			<template v-if="!doc.paid_course && canPublish">
				<SettingSwitch
					:label="__('Paid certificate')"
					:summary="__('Learners buy the certificate. The course stays free.')"
					:modelValue="Boolean(doc.paid_certificate)"
					@update:modelValue="setPaidCertificate"
				/>
				<SettingRow
					v-if="doc.paid_certificate"
					:label="__('Certificate price')"
				>
					<template #control>
						<PriceInput
							:currency="doc.currency"
							:amount="doc.course_price"
							:missing="isMissing?.('price')"
							@update:currency="(value) => setField('currency', value)"
							@update:amount="(value) => setField('course_price', value)"
						/>
					</template>
				</SettingRow>
				<CountryPrices
					v-if="doc.paid_certificate"
					v-bind="countryPrices"
					v-on="countryPriceEvents"
				/>
			</template>
			<SettingSwitch
				:label="__('Evaluation')"
				:info="__('Evaluators are the Graders you add in People.')"
				:summary="
					doc.evaluation && !hasGrader
						? __('Add a Grader under People so learners can book.')
						: __('An evaluator meets each learner before the certificate.')
				"
				:modelValue="Boolean(doc.evaluation)"
				@update:modelValue="(on) => setField('evaluation', on ? 1 : 0)"
			/>
			<template v-if="doc.evaluation">
				<SettingField
					v-model="doc.timezone"
					type="combobox"
					:label="__('Timezone')"
					:summary="__('Evaluation slots are shown in this timezone.')"
					:options="timezoneOptions"
					:placeholder="__('Select timezone')"
					@update:modelValue="markDirty()"
				/>
				<SettingField
					:modelValue="doc.max_evaluations || ''"
					type="number"
					:label="__('Maximum evaluations')"
					:summary="__('How many each learner can book.')"
					:placeholder="__('No limit')"
					@update:modelValue="
						(value) => setField('max_evaluations', Number(value) || 0)
					"
				/>
			</template>
			<SettingAction
				:label="__('Certificate template')"
				:summary="__('Certificates render from a Print Format.')"
				:action="__('Manage templates')"
				@click="openPrintFormats"
			/>
		</template>
	</SettingsGroup>

	<PaymentsAppDialog v-model="needsPaymentsApp" />
</template>

<script setup lang="ts">
import { computed, inject } from 'vue'
import { useFrappeGetCall } from '@/data'
import SettingAction from '@/components/InlineEdit/SettingAction.vue'
import SettingField from '@/components/InlineEdit/SettingField.vue'
import SettingRow from '@/components/InlineEdit/SettingRow.vue'
import SettingSwitch from '@/components/InlineEdit/SettingSwitch.vue'
import PriceInput from '@/components/InlineEdit/PriceInput.vue'
import CountryPrices from '@/components/InlineEdit/CountryPrices.vue'
import PaymentsAppDialog from '@/components/PaymentsAppDialog.vue'
import { useCourseOffer } from '@/composables/useCourseOffer'
import SettingsGroup from '@/components/InlineEdit/SettingsGroup.vue'
import type { SessionUser } from '@/types'
import type { LMSCourse } from '@/types/lms/LMSCourse'
import { openExternal } from '@/utils/openExternal'
import { membersWith } from '@/utils/people'

/** The Access, Pricing and Certificate sections of the Settings tab. */
const {
	resource,
	markDirty,
	isMissing,
	needsPaymentsApp,
	setField,
	setPaidCourse,
	setCertificate,
	setPaidCertificate,
	isCertificateLocked,
} = useCourseOffer()
const user = inject<SessionUser>('$user')
const canPublish = computed(() => Boolean(user?.data?.can_publish))

const doc = computed(() => resource.doc!)
// A course sells either itself or its certificate, both at course_price.
const countryPrices = computed(() => ({
	prices: doc.value.prices,
	enabled: doc.value.enable_country_prices,
	amount: doc.value.course_price,
	currency: doc.value.currency,
}))
const countryPriceEvents = {
	'update:prices': (rows: LMSCourse['prices']) => setField('prices', rows),
	'update:enabled': (on: number | boolean | undefined) =>
		setField('enable_country_prices', on),
}
const hasGrader = computed(
	() => membersWith(doc.value.people, 'Grader').length > 0
)

type Flag = 'upcoming' | 'featured' | 'enforce_lesson_completion'

function setFlag(field: Flag | 'disable_self_learning', value: boolean): void {
	;(doc.value as LMSCourse)[field] = value ? 1 : 0
	markDirty()
}

const flagRow = (field: Flag, label: string, summary: string) => ({
	label,
	summary,
	value: Boolean(doc.value[field]),
	set: (value: boolean) => setFlag(field, value),
})

const accessRows = computed(() => [
	{
		label: __('Self enrollment'),
		summary: doc.value.disable_self_learning
			? __('Off: you enroll people from the Dashboard.')
			: __('Learners enroll themselves.'),
		value: !doc.value.disable_self_learning,
		set: (value: boolean) => setFlag('disable_self_learning', !value),
	},
	flagRow(
		'enforce_lesson_completion',
		__('Lessons in sequence'),
		__('Each lesson opens only after the previous one is complete.')
	),
	flagRow(
		'upcoming',
		__('Upcoming'),
		__('Show the course before it opens. Learners can ask to be notified.')
	),
	// Only a Moderator features a course; the server resets it for anyone else.
	...(canPublish.value
		? [
				flagRow(
					'featured',
					__('Featured'),
					__('Highlight the course on the homepage.')
				),
		  ]
		: []),
])

const certificateSummary = computed<string>(() => {
	if (isCertificateLocked.value)
		return __('The certificate is paid. Only a Moderator can turn it off.')
	if (!doc.value.enable_certification) return __('No certificate.')
	return doc.value.evaluation
		? __('Learners book an evaluation; an evaluator passing them issues it.')
		: __('Learners get it when they complete the course.')
})

const timezones = useFrappeGetCall<{ message: { all_timezones: string[] } }>(
	'frappe.geo.country_info.get_country_timezone_info',
	undefined,
	undefined,
	undefined,
	'POST'
)

const timezoneOptions = computed<{ label: string; value: string }[]>(() =>
	(timezones.data.value?.message.all_timezones ?? []).map((zone) => ({
		label: zone,
		value: zone,
	}))
)

function openPrintFormats(): void {
	openExternal('/app/print-format?doc_type=LMS Certificate')
}
</script>
