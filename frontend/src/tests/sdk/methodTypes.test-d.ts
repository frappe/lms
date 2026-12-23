import { ref } from 'vue'
import {
	frappeQuery,
	useFrappeGetCall,
	useFrappeMutation,
	useFrappePostCall,
} from '@/data/sdk'

const course = ref('c-1')
const typed = useFrappeGetCall(
	'lms.lms.certificates.issuing.create_certificate',
	{ course },
)
const message: string | undefined = typed.data.value?.message.template
// @ts-expect-error a known method rejects an unknown param
useFrappeGetCall('lms.lms.certificates.issuing.create_certificate', {
	cours: 'c-1',
})
useFrappeGetCall({
	// @ts-expect-error and checks the options form too
	method: 'lms.lms.certificates.issuing.create_certificate',
	params: { cours: 'c-1' },
})

const untyped = useFrappeGetCall('lms.not_typed.anything', { whatever: 1 })
const anything: number = untyped.data.value.message

const post = useFrappePostCall(
	'lms.lms.certificates.issuing.create_certificate',
)
// @ts-expect-error useFrappePostCall types `call`
void post.call({ cours: 'c-1' })

// @ts-expect-error frappeQuery checks params too
frappeQuery({
	key: ['outline'],
	method: 'lms.lms.certificates.issuing.create_certificate',
	params: { cours: 'c-1' },
})

const save = useFrappeMutation({
	method: 'lms.lms.certificates.issuing.create_certificate',
})
// @ts-expect-error and useFrappeMutation types `run`
void save.run({ cours: 'c-1' })

export { message, anything }
