import { beforeEach, describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import dayjs from 'dayjs'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import CourseReviews from '@/components/CourseReviews.vue'
// @ts-expect-error tsc reads no .vue files (there is no vue-tsc)
import ReviewModal from '@/components/Modals/ReviewModal.vue'
import { installFrappe, message, methodOf } from './helpers/frappe'
import type { MockRequest } from './helpers/frappe'

const REVIEWS = 'lms.lms.doctype.lms_course_review.lms_course_review'
let requests: MockRequest[]
const calls = () => requests.map((r) => [r.method, methodOf(r).split('?')[0]])

beforeEach(() => {
	;({ requests } = installFrappe((req) =>
		methodOf(req).includes('get_reviews') ? message([]) : message(null)
	))
})

describe('course reviews', () => {
	it('reads the reviews, the own one only for a member, and both again after a save', async () => {
		const wrapper = mount(CourseReviews, {
			props: { courseName: 'posh', membership: { member: 'a@b.c' } as any },
			global: {
				provide: { $dayjs: dayjs },
				stubs: { ReviewModal: true, RouterLink: true },
			},
		})
		await flushPromises()
		expect(calls().sort()).toEqual([
			['GET', `${REVIEWS}.get_own_review`],
			['GET', `${REVIEWS}.get_reviews`],
		])
		wrapper.findComponent(ReviewModal).vm.$emit('saved')
		await flushPromises()
		expect(requests).toHaveLength(4)
	})

	it('skips the own review for someone not enrolled', async () => {
		mount(CourseReviews, {
			// Another course: swrv dedupes a key fetched moments ago, across tests too.
			props: { courseName: 'other', membership: null },
			global: {
				provide: { $dayjs: dayjs },
				stubs: { ReviewModal: true, RouterLink: true },
			},
		})
		await flushPromises()
		expect(calls()).toEqual([['GET', `${REVIEWS}.get_reviews`]])
	})

	it('saves the review with the rating as a fraction', async () => {
		const wrapper = mount(ReviewModal, {
			props: {
				modelValue: true,
				courseName: 'posh',
				ownReview: { name: 'R1', review: 'Good', rating: 0.8 } as any,
			},
			global: {
				stubs: {
					Rating: true,
					FormControl: true,
					Dialog: {
						props: ['actions'],
						template:
							'<button @click="actions[0].onClick({ close: () => {} })" />',
					},
				},
			},
		})
		await wrapper.find('button').trigger('click')
		await flushPromises()
		expect(calls()).toEqual([['POST', `${REVIEWS}.save_review`]])
		expect(JSON.parse(requests[0].data)).toEqual({
			course: 'posh',
			review: 'Good',
			rating: 0.8,
		})
		expect(wrapper.emitted('saved')).toHaveLength(1)
	})
})
