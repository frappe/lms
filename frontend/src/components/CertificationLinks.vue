<template>
	<Button
		v-if="certification.data && certification.data.certificate"
		@click="downloadCertificate"
	>
		<template #prefix>
			<span class="lucide-graduation-cap size-4" />
		</template>
		{{ __('View Certificate') }}
	</Button>
	<div
		v-else-if="
			certification.data &&
			certification.data.membership &&
			user.data?.is_student
		"
	>
		<Button
			v-if="
				certification.data.paid_certificate &&
				!certification.data.membership.purchased_certificate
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
			v-else-if="certification.data.can_book_evaluation"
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
import { Button, createResource } from 'frappe-ui'
import { inject } from 'vue'
import type { CertificationInfo, Resource, SessionUser } from '@/types'
import { openExternal } from '@/utils/openExternal'

const user = inject<SessionUser>('$user')!

const props = defineProps<{
	courseName: string
}>()

const certification = createResource({
	url: 'lms.lms.doctype.lms_certificate.lms_certificate.get_certification_details',
	method: 'GET',
	makeParams() {
		return {
			course: props.courseName,
		}
	},
	auto: user.data ? true : false,
}) as Resource<CertificationInfo | null>

const downloadCertificate = () => {
	const cert = certification.data?.certificate
	if (!cert) return
	openExternal(
		`/api/method/frappe.utils.print_format.download_pdf?doctype=LMS+Certificate&name=${
			cert.name
		}&format=${encodeURIComponent(cert.template)}&no_letterhead=1`
	)
}
</script>
