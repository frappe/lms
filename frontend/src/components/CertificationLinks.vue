<template>
	<Button
		v-if="certification && certification.certificate"
		@click="downloadCertificate"
	>
		<template #prefix>
			<span class="lucide-graduation-cap size-4" />
		</template>
		{{ __('View Certificate') }}
	</Button>
	<div
		v-else-if="
			certification &&
			certification.membership &&
			!user.data?.can_review_assessments
		"
	>
		<Button
			v-if="
				certification.paid_certificate &&
				!certification.membership.purchased_certificate
			"
			:route="{
				name: 'Billing',
				params: {
					type: 'certificate',
					name: courseName,
				},
			}"
			class="w-full"
		>
			<template #prefix>
				<span class="lucide-credit-card size-4" />
			</template>
			{{ __('Buy certificate') }}
		</Button>
		<Button
			v-else-if="certification.can_book_evaluation"
			:route="{
				name: 'CourseCertification',
				params: {
					courseName: courseName,
				},
			}"
			class="w-full"
		>
			<template #prefix>
				<span class="lucide-calendar-check size-4" />
			</template>
			{{ __('Book evaluation') }}
		</Button>
	</div>
</template>
<script setup lang="ts">
import { Button } from 'frappe-ui'
import { computed, inject } from 'vue'
import { useFrappeGetCall } from '@/data'
import type { CertificationInfo, SessionUser } from '@/types'
import { openExternal } from '@/utils/openExternal'

const user = inject<SessionUser>('$user')!

const props = defineProps<{
	courseName: string
}>()

const certificationCall = useFrappeGetCall<{ message: CertificationInfo }>(
	() =>
		user.data ? 'lms.lms.certificates.issuing.get_certification_details' : null,
	() => ({ course: props.courseName })
)
const certification = computed(() => certificationCall.data.value?.message)

const downloadCertificate = () => {
	const cert = certification.value?.certificate
	if (!cert) return
	openExternal(
		`/api/method/frappe.utils.print_format.download_pdf?doctype=LMS+Certificate&name=${
			cert.name
		}&format=${encodeURIComponent(cert.template)}&no_letterhead=1`
	)
}
</script>
