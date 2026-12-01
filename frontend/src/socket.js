import { io } from 'socket.io-client'
import { socketio_port } from '../../../../sites/common_site_config.json'

// Lesson blocks are apps of their own; they share the page's one connection.
let shared = null
export const sharedSocket = () => shared

export function initSocket() {
	let host = window.location.hostname
	let siteName = window.site_name || host
	let port = window.location.port ? `:${socketio_port}` : ''
	let protocol = port ? 'http' : 'https'
	let url = `${protocol}://${host}${port}/${siteName}`

	let socket = io(url, {
		withCredentials: true,
		reconnectionAttempts: 5,
	})
	shared = socket
	return socket
}
