import type { Socket } from 'socket.io-client'

// Lesson blocks are apps of their own; they share the page's one connection. Kept apart from
// socket.js, which reads the bench's config, so a block mounts without it, as in tests.
let shared: Socket | null = null

export const sharedSocket = (): Socket | null => shared

export const shareSocket = (socket: Socket): void => {
	shared = socket
}
