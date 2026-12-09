import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, reactive } from 'vue'
import type { LMSCourse } from '@/types/lms/LMSCourse'

// Turning a stored paid certificate on or off changes what is sold, which the server
// allows only a Moderator. The form must not offer it to anyone else.
const { form } = vi.hoisted(() => ({ form: { value: null as unknown } }))
vi.mock('@/composables/useRecordForm', () => ({
	injectCourseForm: () => form.value,
}))
vi.mock('@/composables/usePaymentsApp', () => ({
	usePaymentsApp: () => ({ needsPaymentsApp: false, canSell: () => true }),
}))

import { useCourseOffer } from '@/composables/useCourseOffer'

function setUp(stored: Partial<LMSCourse>, isModerator: boolean) {
	const resource = reactive({
		doc: { ...stored } as LMSCourse,
		originalDoc: { ...stored } as LMSCourse,
	})
	form.value = {
		resource,
		evaluator: null,
		markDirty: vi.fn(),
		isMissing: null,
	}
	let offer!: ReturnType<typeof useCourseOffer>
	mount(
		defineComponent({
			setup() {
				offer = useCourseOffer()
				return () => null
			},
		}),
		{ global: { provide: { $user: { data: { is_moderator: isModerator } } } } }
	)
	return { offer, doc: resource.doc }
}

const PAID = { enable_certification: 1, paid_certificate: 1 } as const

describe('useCourseOffer certificate lock', () => {
	it('tells the certificate box who may price a certificate', () => {
		expect(setUp({}, false).offer.isModerator.value).toBe(false)
		expect(setUp({}, true).offer.isModerator.value).toBe(true)
	})

	it('keeps a paid certificate on for an instructor', () => {
		const { offer, doc } = setUp(PAID, false)
		expect(offer.isCertificateLocked.value).toBe(true)
		offer.setCertificate(false)
		expect(doc.enable_certification).toBe(1)
		expect(doc.paid_certificate).toBe(1)
	})

	it('lets a Moderator turn a paid certificate off, clearing its price', () => {
		const { offer, doc } = setUp(PAID, true)
		expect(offer.isCertificateLocked.value).toBe(false)
		offer.setCertificate(false)
		expect(doc.enable_certification).toBe(0)
		expect(doc.paid_certificate).toBe(0)
	})

	it('lets an instructor turn a free certificate off', () => {
		const { offer, doc } = setUp({ enable_certification: 1 }, false)
		expect(offer.isCertificateLocked.value).toBe(false)
		offer.setCertificate(false)
		expect(doc.enable_certification).toBe(0)
	})
})
