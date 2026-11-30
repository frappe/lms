<template>
	<div class="">
		<CollapsibleSection :label="__('Visibility')">
			<div class="flex flex-col gap-y-4">
				<BooleanSwitch
					size="sm"
					v-model="doc.upcoming"
					:label="__('Upcoming')"
					:description="__('Not yet open for enrollment.')"
					@update:modelValue="markDirty()"
				/>
<<<<<<< HEAD
				<BooleanSwitch
					size="sm"
					v-model="doc.featured"
					:label="__('Featured')"
					:description="__('Highlight on the homepage.')"
					@update:modelValue="markDirty()"
				/>
				<BooleanSwitch
					size="sm"
					v-model="selfEnrollment"
					:label="__('Self enrollment')"
					:description="__('Let users enroll themselves.')"
				/>
				<BooleanSwitch
					size="sm"
					v-model="doc.enforce_lesson_completion"
					:label="__('Enforce Lesson Completion')"
					:description="
						__('Students must complete each lesson before the next one opens.')
					"
					@update:modelValue="markDirty()"
				/>
			</div>
		</CollapsibleSection>
=======
			</template>
		</SettingRow>
		<CountryPrices
			v-if="doc.paid_course || doc.paid_certificate"
			:prices="doc.prices"
			:enabled="doc.enable_country_prices"
			:amount="doc.course_price"
			:currency="doc.currency"
			@update:prices="(rows) => setField('prices', rows)"
			@update:enabled="(on) => setField('enable_country_prices', on)"
		/>
	</SettingsGroup>
>>>>>>> 2a1573f (feat(pricing): edit country prices in course and batch settings and start new ones in the primary currency)

<<<<<<< HEAD
		<CollapsibleSection :label="__('Pricing and certification')">
			<div class="flex flex-col gap-y-4">
				<BooleanSwitch
					size="sm"
					:modelValue="Boolean(doc?.paid_course)"
					:label="__('Paid course')"
					:description="__('Charge learners to enroll in this course.')"
					@update:modelValue="setPaidCourse"
				/>

				<template v-if="doc?.paid_course">
					<Link
						v-model="doc.currency"
						doctype="Currency"
						query="lms.lms.api.search_currencies"
						:label="__('Currency')"
						:filters="{ enabled: 1 }"
						:placeholder="__('Select currency')"
						variant="outline"
						:required="true"
						@update:modelValue="markDirty()"
					/>
					<FormControl
						v-model="doc.course_price"
						type="number"
						min="0"
						:label="__('Course price')"
						variant="outline"
						:required="true"
						@input="markDirty()"
					/>
					<div class="border-t -mx-5" />
					<BooleanSwitch
						size="sm"
						v-model="doc.enable_certification"
						:label="__('Completion certificate')"
						:description="
							__('Issue a free certificate when learners complete the course.')
						"
						@update:modelValue="markDirty()"
					/>
				</template>
<<<<<<< HEAD

				<template v-else>
					<div class="border-t -mx-5" />
					<BooleanSwitch
						size="sm"
						v-model="doc.enable_certification"
						:label="__('Completion certificate')"
						:description="
							__('Issue a free certificate when learners complete the course.')
						"
						@update:modelValue="markDirty()"
					/>
					<BooleanSwitch
						size="sm"
						:modelValue="doc.paid_certificate"
						:label="__('Paid certificate')"
						:description="
							__(
								'Sell an evaluator-graded certificate alongside this free course.'
							)
						"
						@update:modelValue="setPaidCertificate"
					/>
					<template v-if="doc.paid_certificate">
						<Link
							v-model="doc.currency"
							doctype="Currency"
							query="lms.lms.api.search_currencies"
							:label="__('Currency')"
							:filters="{ enabled: 1 }"
							:placeholder="__('Select currency')"
							variant="outline"
							:required="true"
							@update:modelValue="markDirty()"
						/>
						<FormControl
							v-model="doc.course_price"
							type="number"
							min="0"
							:label="__('Certificate price')"
							variant="outline"
							:required="true"
							@input="markDirty()"
						/>
						<Link
							ref="evaluatorLinkRef"
							v-model="doc.evaluator"
							doctype="Course Evaluator"
							:label="__('Evaluator')"
							:placeholder="__('Select evaluator')"
							variant="outline"
							:onCreate="openEvaluatorModal"
							@update:modelValue="markDirty()"
						/>
						<FormControl
							v-model="doc.timezone"
							type="combobox"
							:label="__('Timezone')"
							:options="timezoneOptions"
							:placeholder="__('Select timezone')"
							variant="outline"
							@update:modelValue="markDirty()"
						/>
					</template>
				</template>

				<div
					v-if="doc?.enable_certification || doc?.paid_certificate"
					class="flex flex-wrap items-center gap-1 text-p-sm text-ink-gray-6"
				>
					<span>
						{{
							__(
								'Certificates render from a Print Format. Build or customize templates from the desk.'
							)
						}}
					</span>
					<button
						type="button"
						class="font-medium text-ink-gray-8 underline"
						@click="openPrintFormats"
					>
						{{ __('Manage templates') }}
					</button>
				</div>
			</div>
		</CollapsibleSection>
	</div>

	<NewMemberModal
		v-model="showMemberModal"
		:defaultRoles="['batch_evaluator']"
		@created="onEvaluatorCreated"
	/>

	<Dialog
		v-model:open="showPaymentsAppModal"
		:title="__('Payments app required')"
		:actions="[
			{
				label: __('Get the Payments app'),
				variant: 'solid',
				onClick: ({ close }: any) => {
					openPaymentsApp()
					close()
				},
			},
		]"
	>
		<template #default>
			<p class="text-p-base text-ink-gray-7">
				{{
					__(
						'Selling a paid course or certificate needs the Payments app. Install it from the Frappe Marketplace, then turn on pricing here.'
					)
				}}
			</p>
		</template>
	</Dialog>
</template>

<script setup lang="ts">
import { Dialog, FormControl, createResource } from 'frappe-ui'
import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'
import { computed, inject, ref } from 'vue'
import CollapsibleSection from '@/components/CollapsibleSection.vue'
import Link from '@/components/Controls/Link.vue'
import NewMemberModal from '@/components/Modals/NewMemberModal.vue'
import { useSettings } from '@/stores/settings'
import type { CourseFormContext, Resource } from '@/types'
import { openExternal } from '@/utils/openExternal'
import { hasCloudSettings } from '@/composables/cloudSettings'
import { openSettings } from '@/utils'
=======
			</SettingRow>
		</template>
		<template v-if="certificate !== 'none'">
=======
	<SettingsGroup :title="__('Certificate')" icon="lucide-award">
		<SettingSwitch
			:label="__('Certificate')"
			:summary="certificateSummary"
			:modelValue="Boolean(doc.enable_certification)"
			@update:modelValue="setCertificate"
		/>
		<template v-if="doc.enable_certification">
			<template v-if="!doc.paid_course">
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
			</template>
			<SettingSwitch
				:label="__('1-on-1 evaluation')"
				:summary="__('An evaluator meets each learner before the certificate.')"
				:modelValue="Boolean(doc.evaluation)"
				@update:modelValue="(on) => setField('evaluation', on ? 1 : 0)"
			/>
			<template v-if="doc.evaluation">
				<SettingRow
					:label="__('Evaluators')"
					:summary="gradersSummary(doc.people)"
				/>
				<SettingField
					v-model="doc.timezone"
					type="combobox"
					:label="__('Timezone')"
					:summary="__('Evaluation slots are shown in this timezone.')"
					:options="timezoneOptions"
					:placeholder="__('Select timezone')"
					@update:modelValue="markDirty()"
				/>
			</template>
>>>>>>> b4696e9 (feat(certificates): award a course certificate with or without a 1-on-1 evaluation, free or paid)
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
import { createResource } from 'frappe-ui'
import { computed } from 'vue'
import SettingAction from '@/components/InlineEdit/SettingAction.vue'
import SettingField from '@/components/InlineEdit/SettingField.vue'
import SettingRow from '@/components/InlineEdit/SettingRow.vue'
import SettingSwitch from '@/components/InlineEdit/SettingSwitch.vue'
import PriceInput from '@/components/InlineEdit/PriceInput.vue'
import CountryPrices from '@/components/InlineEdit/CountryPrices.vue'
import PaymentsAppDialog from '@/components/PaymentsAppDialog.vue'
import { useCourseOffer } from '@/composables/useCourseOffer'
import SettingsGroup from '@/components/InlineEdit/SettingsGroup.vue'
import type { Resource } from '@/types'
import type { LMSCourse } from '@/types/lms/LMSCourse'
import { openExternal } from '@/utils/openExternal'
import { gradersSummary } from '@/utils/people'
>>>>>>> 2b6c0bd (feat(people): manage owner and People roles in course and batch settings)

<<<<<<< HEAD
const { resource, markDirty } = inject<CourseFormContext>('courseForm')!
const dayjs = inject('$dayjs') as typeof import('dayjs')
=======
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
} = useCourseOffer()
>>>>>>> b4696e9 (feat(certificates): award a course certificate with or without a 1-on-1 evaluation, free or paid)

<<<<<<< HEAD
const settingsStore = useSettings()
// Only block when we positively know the app is missing; if settings haven't
// loaded yet, let it through (the backend validation is the hard guard).
const paymentsAppMissing = computed<boolean>(
	() =>
		!!settingsStore.settings.data &&
		!settingsStore.settings.data.is_payments_app_installed
)

const doc = computed(() => resource.doc)
const evaluatorLinkRef = ref<{ reload: () => void } | null>(null)
const showMemberModal = ref<boolean>(false)
const showPaymentsAppModal = ref<boolean>(false)
=======
const doc = computed(() => resource.doc!)
>>>>>>> 2b6c0bd (feat(people): manage owner and People roles in course and batch settings)

const publishedOnLabel = computed<string>(() =>
	doc.value?.published_on
		? dayjs(doc.value.published_on).format('DD MMM YYYY')
		: ''
)

const selfEnrollment = computed<boolean>({
	get: () => !resource.doc?.disable_self_learning,
	set: (val: boolean) => {
		if (!resource.doc) return
		resource.doc.disable_self_learning = val ? 0 : 1
		markDirty()
	},
})

function setPaidCourse(val: boolean) {
	if (!resource.doc) return
	if (val && paymentsAppMissing.value) {
		showPaymentsAppModal.value = true
		return
	}
	resource.doc.paid_course = val ? 1 : 0
	// A paid course is already monetized: the paid-certificate flow only
	// applies to free courses, so clear it when switching to paid.
	if (val) resource.doc.paid_certificate = 0
	markDirty()
}

function setPaidCertificate(val: boolean) {
	if (!resource.doc) return
	if (val && paymentsAppMissing.value) {
		showPaymentsAppModal.value = true
		return
	}
	resource.doc.paid_certificate = val ? 1 : 0
	markDirty()
}

function openPaymentsApp() {
	if (hasCloudSettings()) openSettings('cloud-marketplace')
	else openExternal('https://frappecloud.com/marketplace/apps/payments')
}

const certificateSummary = computed<string>(() => {
	if (!doc.value.enable_certification) return __('No certificate.')
	return doc.value.evaluation
		? __(
				'Learners book a 1-on-1 evaluation; an evaluator passing them issues it.'
		  )
		: __('Learners get it when they complete the course.')
})

const timezoneResource = createResource({
	url: 'frappe.geo.country_info.get_country_timezone_info',
	auto: true,
	transform: (data: { all_timezones: string[] }) => data.all_timezones,
}) as Resource<string[] | null>

const timezoneOptions = computed<{ label: string; value: string }[]>(() =>
	(timezoneResource.data || []).map((tz) => ({ label: tz, value: tz }))
)

<<<<<<< HEAD
function openEvaluatorModal() {
	showMemberModal.value = true
}

function openPrintFormats() {
	openExternal('/app/print-format?doc_type=LMS Certificate')
}

function onEvaluatorCreated(created: { name: string }) {
	if (!resource.doc) return
	resource.doc.evaluator = created.name
	evaluatorLinkRef.value?.reload()
	markDirty()
}
=======
function openPrintFormats(): void {
	openExternal('/app/print-format?doc_type=LMS Certificate')
}
>>>>>>> 2b6c0bd (feat(people): manage owner and People roles in course and batch settings)
</script>
