import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { toast } from 'frappe-ui'
import { translate } from './helpers/translate'
import ScormUploadDialog from '@/components/Modals/ScormUploadDialog.vue'

vi.stubGlobal('__', translate)

const { callMock, uploadZipMock } = vi.hoisted(() => ({
	callMock: vi.fn(),
	uploadZipMock: vi.fn(),
}))

vi.mock('@/utils/zipUpload', () => ({ uploadZip: uploadZipMock }))
vi.mock('@/utils/', () => ({ getFileSize: () => '1 MB' }))
vi.mock('frappe-ui', () => ({
	call: callMock,
	toast: { success: vi.fn(), error: vi.fn() },
	Dialog: {
		props: ['open', 'title'],
		template: `<div v-if="open"><slot /><slot name="actions" /></div>`,
	},
	Button: {
		inheritAttrs: false,
		template: `<button v-bind="$attrs"><slot /></button>`,
	},
}))

const addPackage = async () => {
	const wrapper = mount(ScormUploadDialog, {
		props: { courseName: 'COURSE-1', open: true },
		global: { mocks: { __: translate } },
	})
	const input = wrapper.find('input[type="file"]')
	Object.defineProperty(input.element, 'files', {
		value: [new File(['zip-bytes'], 'big-package.zip')],
		configurable: true,
	})
	await input.trigger('change')
	await wrapper.find('[data-testid="scorm-submit"]').trigger('click')
	await flushPromises()
}

describe('ScormUploadDialog', () => {
	beforeEach(() => vi.clearAllMocks())

	// upload_file sent a package in one request, which the web server refused (413) when large.
	it('uploads each package in chunks before adding its chapter', async () => {
		const saved = { name: 'FILE-1', file_name: 'big-package.zip' }
		uploadZipMock.mockResolvedValueOnce(saved)
		callMock.mockResolvedValueOnce({})

		await addPackage()

		expect(uploadZipMock).toHaveBeenCalledWith(expect.any(File))
		expect(callMock).toHaveBeenCalledWith(
			'lms.lms.api.upsert_chapter',
			expect.objectContaining({ scorm_package: saved, is_scorm_package: 1 }),
		)
	})

	it('shows why a package upload failed', async () => {
		uploadZipMock.mockRejectedValueOnce(new Error('File size exceeded'))

		await addPackage()

		expect(toast.error).toHaveBeenCalledWith(
			'big-package.zip: File size exceeded',
		)
		expect(callMock).not.toHaveBeenCalledWith(
			'lms.lms.api.upsert_chapter',
			expect.anything(),
		)
	})
})
