import type {
	AuthCredentials,
	AuthResponse,
	FileArgs,
	Filter,
	FrappeDoc,
	GetDocListArgs,
} from './types'
import type { Transport, UploadOptions } from './transport'

/** `/api/resource` calls. */
export function createDb(transport: Transport) {
	const resource = (doctype: string, name?: string | null) =>
		`/api/resource/${doctype}${name === undefined ? '' : `/${name ? encodeURIComponent(name) : name}`}`

	return {
		getDoc: <T = any>(doctype: string, docname = ''): Promise<FrappeDoc<T>> =>
			transport
				.request('GET', resource(doctype, docname))
				.then((body) => body.data),

		getDocList<T = any, K = FrappeDoc<T>>(
			doctype: string,
			args?: GetDocListArgs<K>,
		): Promise<T[]> {
			const json = (value: unknown) =>
				value ? JSON.stringify(value) : undefined
			const params = args && {
				fields: json(args.fields),
				filters: json(args.filters),
				or_filters: json(args.orFilters),
				order_by: args.orderBy
					? `${String(args.orderBy.field)} ${args.orderBy.order ?? 'asc'}`
					: '',
				group_by: args.groupBy,
				limit: args.limit,
				limit_start: args.limit_start,
				as_dict: args.asDict ?? true,
			}
			return transport
				.request('GET', resource(doctype), { params })
				.then((body) => body.data)
		},

		getCount: <T = any>(
			doctype: string,
			filters?: Filter<T>[],
			debug = false,
		): Promise<number> =>
			transport
				.request('GET', '/api/method/frappe.client.get_count', {
					params: {
						doctype,
						filters: filters ? JSON.stringify(filters) : '[]',
						debug: debug || undefined,
					},
				})
				.then((body) => body.message),

		createDoc: <T = any>(doctype: string, value: T): Promise<FrappeDoc<T>> =>
			transport
				.request('POST', resource(doctype), { body: { ...value } })
				.then((body) => body.data),

		updateDoc: <T = any>(
			doctype: string,
			docname: string | null,
			value: Partial<T>,
		): Promise<FrappeDoc<T>> =>
			transport
				.request('PUT', resource(doctype, docname), { body: { ...value } })
				.then((body) => body.data),

		deleteDoc: (
			doctype: string,
			docname?: string | null,
		): Promise<{ message: 'ok' }> =>
			transport.request('DELETE', resource(doctype, docname)),
	}
}

/** `/api/method` calls; each resolves the whole response body. */
export function createCall(transport: Transport) {
	const path = (method: string) => `/api/method/${method}`
	return {
		get: <T = any>(method: string, params?: Record<string, any>): Promise<T> =>
			transport.request('GET', path(method), { params }),
		post: <T = any>(method: string, params?: any): Promise<T> =>
			transport.request('POST', path(method), { body: { ...params } }),
		put: <T = any>(method: string, params?: any): Promise<T> =>
			transport.request('PUT', path(method), { body: { ...params } }),
		delete: <T = any>(method: string, params?: any): Promise<T> =>
			transport.request('DELETE', path(method), { params }),
	}
}

export function createAuth(transport: Transport) {
	return {
		loginWithUsernamePassword: (
			credentials: AuthCredentials,
		): Promise<AuthResponse> => {
			const { username, password, otp, tmp_id, device } = credentials as any
			return transport.request('POST', '/api/method/login', {
				body: { usr: username, pwd: password, otp, tmp_id, device },
			})
		},
		getLoggedInUser: (): Promise<string> =>
			transport
				.request('GET', '/api/method/frappe.auth.get_logged_user')
				.then((body) => body.message),
		logout: async (): Promise<void> => {
			await transport.request('POST', '/api/method/logout', { body: {} })
		},
	}
}

/** Resolves the whole response body, `{ message: File }`. */
export function createFile(transport: Transport) {
	return {
		uploadFile<T = any>(
			file: File,
			args: FileArgs<T>,
			options: UploadOptions = {},
			apiPath = 'upload_file',
		): Promise<any> {
			const form = new FormData()
			if (file) form.append('file', file, file.name)
			const { isPrivate, folder, file_url, doctype, docname, fieldname } = args
			if (isPrivate !== undefined)
				form.append('is_private', isPrivate ? '1' : '0')
			if (folder) form.append('folder', folder)
			if (file_url) form.append('file_url', file_url)
			if (doctype && docname) {
				form.append('doctype', doctype)
				form.append('docname', docname)
				if (fieldname) form.append('fieldname', fieldname)
			}
			for (const [key, value] of Object.entries(args.otherData ?? {}))
				form.append(key, value as string)
			return transport.upload(`/api/method/${apiPath}`, form, options)
		},
	}
}

export type FrappeDB = ReturnType<typeof createDb>
export type FrappeCall = ReturnType<typeof createCall>
export type FrappeAuth = ReturnType<typeof createAuth>
export type FrappeFileUpload = ReturnType<typeof createFile>
