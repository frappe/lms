export {}

declare global {
	function __(
		text: string,
		replace?: (string | number)[],
		context?: string | null
	): string

	interface String {
		format(...args: any[]): string
	}

	// Set on the page by the server; absent unless the site is in read-only mode.
	interface Window {
		read_only_mode?: boolean
		/** Set by Frappe's Flow launcher on pages of users who may use Flow. */
		flow?: { toggle: () => void }
		// Session CSRF token from the boot (guests too); for beacons, which cannot set headers.
		csrf_token?: string
		/** Bytes per request for an upload bigger than this; site config `file_chunk_size`. */
		file_chunk_size?: number
		/** Bytes; System Settings `max_file_size`. */
		max_file_size?: number
		// Frappe 17's upload_file takes chunks; before it, lms.lms.uploads.upload_file does.
		frappe_takes_upload_chunks?: boolean
	}
}

declare module 'vue' {
	interface ComponentCustomProperties {
		__: (
			text: string,
			replace?: (string | number)[],
			context?: string | null
		) => string
	}
}
