<template>
	<Dialog v-model:open="show" size="lg" bare>
		<template #default>
			<div class="flex min-h-[26rem] flex-col p-6">
				<template v-if="showPast">
					<Button
						ref="backButton"
						variant="ghost"
						size="md"
						:label="__('Past attempts')"
						class="-ms-2 mb-2 self-start"
						@click="closePast()"
					>
						<template #prefix>
							<span class="lucide-chevron-left size-4 rtl:rotate-180" />
						</template>
					</Button>
					<div
						class="max-h-96 divide-y divide-outline-gray-2 overflow-y-auto"
						tabindex="0"
						role="region"
						:aria-label="__('Past attempts')"
					>
						<div
							v-for="attempt in pastAttempts"
							:key="attempt.name"
							class="py-5"
						>
							<div class="flex items-center justify-between gap-x-2">
								<Rating
									:modelValue="attempt.rating * 5"
									:aria-label="__('Rating')"
									disabled
								/>
								<Badge :theme="attempt.status == 'Pass' ? 'green' : 'red'">
									{{ __(attempt.status) }}
								</Badge>
							</div>
							<p
								v-if="attempt.summary"
								class="mt-2 whitespace-pre-line text-p-base text-ink-gray-8"
							>
								{{ attempt.summary }}
							</p>
							<p class="mt-1 text-p-sm text-ink-gray-6">
								{{
									[
										attempt.evaluator_name,
										dayjs(attempt.date).format('DD MMM YYYY'),
									]
										.filter(Boolean)
										.join(', ')
								}}
							</p>
						</div>
					</div>
				</template>

				<template v-else>
					<div class="mb-6 flex items-start justify-between gap-x-4">
						<div class="min-w-0 text-p-sm text-ink-gray-6">
							<h2 class="mb-1 truncate text-xl-semibold text-ink-gray-9">
								{{ event.member_name }}
							</h2>
							<a
								v-if="event.batch_name"
								:href="`/lms/batches/${event.batch_name}#dashboard`"
								v-external
								class="block w-fit hover:underline"
							>
								{{ event.batch_title }}
							</a>
							<a
								v-else
								:href="`/lms/courses/${event.course}`"
								v-external
								class="block w-fit hover:underline"
							>
								{{ event.course_title }}
							</a>
							<div
								:title="
									event.timezone && formatTimezone(event.timezone, event.date)
								"
							>
								{{ dayjs(event.date).format('DD MMM YYYY') }},
								{{ formatTime(event.start_time) }} -
								{{ formatTime(event.end_time) }}
							</div>
						</div>
						<Button
							v-if="certificate.name"
							@click="openCertificate(certificate)"
						>
							<template #prefix>
								<span class="lucide-file-text h-4 w-4" />
							</template>
							{{ __('View Certificate') }}
						</Button>
						<Button
							v-else-if="userIsEvaluator() && event.venue"
							@click="openCallLink(event.venue)"
						>
							<template #prefix>
								<span class="lucide-video h-4 w-4" />
							</template>
							{{ __('Join') }}
						</Button>
					</div>

					<Tabs
						:tabs="tabs"
						v-model="activeTab"
						class="grow"
						:class="tabs.length < 2 && '[&_[role=tablist]]:hidden'"
					>
						<template #tab-panel="{ tab }">
							<div
								v-if="tab.value === 'evaluation'"
								class="flex flex-col space-y-5"
								:class="tabs.length > 1 && 'pt-5'"
							>
								<div class="flex items-center justify-between gap-x-4">
									<Rating
										v-model="evaluation.rating"
										:aria-label="__('Rating')"
										size="lg"
										:disabled="!canSaveEvaluation"
									/>
									<div class="w-36">
										<FormControl
											type="select"
											:options="statusOptions"
											v-model="evaluation.status"
											:aria-label="__('Status')"
											:disabled="!canSaveEvaluation"
										/>
									</div>
								</div>
								<FormControl
									type="textarea"
									v-model="evaluation.summary"
									:aria-label="__('Summary')"
									:placeholder="__('How did it go?')"
									:rows="8"
									:disabled="!canSaveEvaluation"
								/>
								<div class="flex items-center justify-between gap-x-2">
									<Button
										v-if="pastAttempts.length"
										ref="pastButton"
										variant="ghost"
										class="-ms-2"
										:label="__('Past attempts')"
										@click="openPast()"
									>
										<template #suffix>
											<span
												class="lucide-chevron-right size-4 rtl:rotate-180"
											/>
										</template>
									</Button>
									<Button
										v-if="canSaveEvaluation"
										variant="solid"
										class="ms-auto"
										:loading="gradingEvaluation"
										@click="saveEvaluation()"
									>
										{{ __('Save') }}
									</Button>
								</div>
							</div>
							<div v-else class="flex flex-col space-y-4 pt-5">
								<BooleanSwitch
									size="sm"
									v-model="certificate.published"
									:label="__('Published')"
									:description="
										__('Make this certificate visible to the participant.')
									"
									:disabled="!canSaveCertificate"
								/>
								<Link
									v-model="certificate.template"
									:label="__('Template')"
									doctype="Print Format"
									:disabled="!canSaveCertificate"
									:filters="{
										doc_type: 'LMS Certificate',
									}"
								/>
								<FormControl
									type="date"
									:format="dateFormat"
									v-model="certificate.issue_date"
									:disabled="!canSaveCertificate"
									:label="__('Issue Date')"
								/>
								<FormControl
									type="date"
									:format="dateFormat"
									v-model="certificate.expiry_date"
									:disabled="!canSaveCertificate"
									:label="__('Expiry Date')"
								/>
								<Button
									v-if="canSaveCertificate"
									variant="solid"
									class="self-end"
									:loading="issuingCertificate"
									@click="saveCertificate()"
								>
									{{ __('Save') }}
								</Button>
							</div>
						</template>
					</Tabs>
				</template>
			</div>
		</template>
	</Dialog>
</template>
<script setup>
import {
	Badge,
	Button,
	Dialog,
	FormControl,
	Rating,
	Tabs,
	toast,
} from 'frappe-ui'
import { useFrappe, useFrappePostCall, useFrappeMutation } from '@/data'

import BooleanSwitch from '@/components/Controls/BooleanSwitch.vue'
import { inject, reactive, watch, ref, computed, nextTick } from 'vue'
import { formatTime } from '@/utils'
import { formatTimezone } from '@/utils/timezone'
import { getDateFormat } from '@/utils/format'
import Link from '@/components/Controls/Link.vue'
import { openExternal } from '@/utils/openExternal'
import { can } from '@/data/can'

const show = defineModel()
const user = inject('$user')
const dayjs = inject('$dayjs')
const activeTab = ref('evaluation')
const dateFormat = getDateFormat()
const showCertification = ref(false)
const showPast = ref(false)
const backButton = ref(null)
const pastButton = ref(null)
const evaluation = reactive({})
const certificate = reactive({})

const props = defineProps({
	event: {
		type: [Object, null],
		required: true,
	},
})

const userIsEvaluator = () => {
	return user.data && user.data.name == props.event.evaluator
}

const { call } = useFrappe()

// The server's rule for this booking, and the DocPerm a refusal would come from.
const grants = reactive({ can_grade: false, can_issue_certificate: false })
const canSaveEvaluation = computed(
	() =>
		grants.can_grade &&
		can('LMS Certificate Evaluation', evaluation.name ? 'write' : 'create')
)
const canSaveCertificate = computed(
	() =>
		grants.can_issue_certificate &&
		can('LMS Certificate', certificate.name ? 'write' : 'create')
)

// An evaluator may not read Property Setter, where the default lives.
const defaultTemplate = ref(null)
const loadDefaultTemplate = () =>
	call
		.get('lms.lms.certificates.issuing.get_default_template')
		.then(({ message }) => {
			defaultTemplate.value = message
			if (!certificate.template) certificate.template = message
		})

const openCallLink = (link) => {
	openExternal(link)
}

const { call: gradeEvaluation, loading: gradingEvaluation } = useFrappePostCall(
	'lms.lms.doctype.lms_certificate_evaluation.lms_certificate_evaluation.grade_evaluation'
)

// Found from the request, so the page holds no member user ID.
const loadOutcome = () =>
	call
		.get('lms.lms.evaluations.requests.get_evaluation_outcome', {
			request: props.event.name,
		})
		.then(({ message }) => applyOutcome(message))

const applyOutcome = (data) => {
	grants.can_grade = data.can_grade
	grants.can_issue_certificate = data.can_issue_certificate
	evaluation.name = data.evaluation?.name ?? null
	for (const key in data.evaluation) {
		if (key in evaluation) evaluation[key] = data.evaluation[key]
		if (key == 'rating') evaluation.rating = data.evaluation.rating * 5
		if (evaluation.status == 'Pass') showCertification.value = true
	}
	if (!data.certificate) {
		certificate.template = defaultTemplate.value ?? null
		return
	}
	for (const key in data.certificate) {
		if (key in certificate) certificate[key] = data.certificate[key]
	}
	certificate.name = data.certificate.name
	showCertification.value = true
}

const attempts = ref([])
const loadAttempts = () =>
	call
		.get('lms.lms.evaluations.requests.get_evaluation_attempts', {
			request: props.event.name,
		})
		.then(({ message }) => (attempts.value = message))

const startOf = (booking) => dayjs(`${booking.date} ${booking.start_time}`)

const pastAttempts = computed(() =>
	(attempts.value || []).filter((attempt) =>
		startOf(attempt).isBefore(startOf(props.event))
	)
)

// Each view takes the other's place, so the focused button would go with it.
const openPast = async () => {
	showPast.value = true
	await nextTick()
	backButton.value?.$el?.focus?.()
}

const closePast = async () => {
	showPast.value = false
	await nextTick()
	pastButton.value?.$el?.focus?.()
}

const evaluationSave = useFrappeMutation({
	run: () =>
		gradeEvaluation({
			request: props.event.name,
			status: evaluation.status,
			rating: evaluation.rating,
			summary: evaluation.summary,
		}),
	onSuccess: ({ message }) => {
		evaluation.name = message
		if (evaluation.status == 'Pass') {
			showCertification.value = true
		} else {
			show.value = false
		}
		toast.success(__('Evaluation saved successfully'))
	},
	onError(err) {
		toast.warning(__(err.messages?.[0] || err))
	},
})

const saveEvaluation = () => {
	if (gradingEvaluation.value) return
	evaluationSave.run()
}

const { call: issueCertificate, loading: issuingCertificate } =
	useFrappePostCall('lms.lms.certificates.staff.issue_certificate')

const certificateSave = useFrappeMutation({
	run: () =>
		issueCertificate({
			request: props.event.name,
			published: certificate.published,
			issue_date: certificate.issue_date,
			expiry_date: certificate.expiry_date,
			template: certificate.template,
		}),
	onSuccess: ({ message }) => {
		certificate.name = message
		toast.success(__('Certificate saved successfully'))
	},
	onError(err) {
		toast.error(__(err.messages?.[0] || err))
	},
})

const saveCertificate = () => {
	if (issuingCertificate.value) return
	certificateSave.run()
}

watch(show, () => {
	if (show.value) {
		activeTab.value = 'evaluation'
		showCertification.value = false
		showPast.value = false
		evaluation.rating = 0
		evaluation.status = 'Pending'
		evaluation.summary = ''
		evaluation.name = null
		grants.can_grade = grants.can_issue_certificate = false
		// The last learner's attempts must not show while these load.
		attempts.value = []
		// Someone only viewing the schedule may not see them.
		loadAttempts().catch(() => {})

		certificate.published = true
		certificate.issue_date = dayjs().format('YYYY-MM-DD')
		certificate.expiry_date = null
		certificate.template = null
		certificate.name = null
		showCertification.value = false
		activeTab.value = 'evaluation'
		if (userIsEvaluator()) loadDefaultTemplate().catch(() => {})
		loadOutcome().catch(() => {})
	}
})

const openCertificate = (certificate) => {
	openExternal(
		`/api/method/frappe.utils.print_format.download_pdf?doctype=LMS+Certificate&name=${
			certificate.name
		}&format=${encodeURIComponent(certificate.template)}&no_letterhead=1`
	)
}

const statusOptions = computed(() => {
	return [
		{
			value: 'Pending',
			label: __('Pending'),
		},
		{
			value: 'In Progress',
			label: __('In Progress'),
		},
		{
			value: 'Pass',
			label: __('Pass'),
		},
		{
			value: 'Fail',
			label: __('Fail'),
		},
	]
})

const tabs = computed(() => {
	const tabsArray = [
		{
			value: 'evaluation',
			label: __('Attempts'),
		},
	]

	if (showCertification.value) {
		tabsArray.push({
			value: 'certification',
			label: __('Certificate'),
		})
	}

	return tabsArray
})
</script>
