import { computed, inject, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { useFrappe } from '@/data'
import type { Socket } from 'socket.io-client'
import { withLearnerKey } from '@/utils/momentKey'
import { resourceErrorMessage } from '@/utils/resource'

export interface Moment {
	id: string
	moment: Record<string, any>
	/** The tutor said its answer key was wrong, so it is keyed to the learner's answer. */
	keyFixed?: boolean
}

/**
 * What to key an exercise by where it is drawn. Most kinds copy the answer key once when they
 * mount, so one whose key was fixed is drawn again.
 */
export const momentKey = (moment: Moment): string =>
	moment.keyFixed ? `${moment.id}:key-fixed` : moment.id

/**
 * The copy of an exercise the messages hold now. A caller that kept the one it showed first,
 * as the voice stage does, would miss a key fixed since.
 */
export const currentMoment = (
	messages: { moments: Moment[] }[],
	shown: Moment | null
): Moment | null => {
	if (!shown) return null
	const current = messages
		.flatMap((message) => message.moments)
		.find((item) => item.id === shown.id)
	return current ?? shown
}

export interface ChatMessage {
	key: string
	role: 'user' | 'assistant'
	text: string
	tools: string[]
	moments: Moment[]
	/** Which turn it belongs to: every message from the learner, shown or hidden, starts one. */
	turn: number
	/** When it was sent, in seconds since the epoch. */
	ts?: number
}

/** A learner's answer to an interactive moment travels as a user message with this prefix. */
export const MOMENT_RESULT = 'MOMENT_RESULT '
/** Sent, never shown, when a lesson turn left the learner nothing to answer. Kept in step with goals.py. */
export const KEEP_GOING = 'KEEP_GOING'
/** The key of a message shown while the server has not yet sent its copy back. */
export const SENDING = 'sending'
const hidden = (text: string) =>
	text.startsWith(MOMENT_RESULT) || text.startsWith(KEEP_GOING)
// The server's note on a role-play's last reply; never shown. Kept in step with goals.py.
const SYSTEM_NOTE = '\n\n[SYSTEM NOTE] '
// The start of a show_moment the server refused. Kept in step with tools.py.
const NOT_SHOWN = 'NOT_SHOWN '
// The start of a my_key_was_wrong that changed nothing. Kept in step with tools.py.
const NOT_FIXED = 'NOT_FIXED '
// Notes Flow adds to a learner's message for the model alone: today's date on a chat that
// began on an earlier day, and what it remembers. The learner never typed them.
const FLOW_NOTES = /\n?<(today|memory)>[\s\S]*?<\/\1>/g
const typed = (text: string) => text.replace(FLOW_NOTES, '').trimEnd()

interface FlowRow {
	type: string
	seq?: number
	ts?: number
	content?: unknown
	text?: string
	name?: string
	reason?: string
	message?: string
	session_id?: string
	subagent_id?: string | null
	tool_call_id?: string
	/** On a tool_result: the call failed, such as arguments that did not fit the tool. */
	is_error?: boolean
}

const API = 'frappe.flow.api.api'
// How long a running reply may stay silent before the log is read to see where it stands.
const SILENCE_MS = 15000

/** Model provider errors are long and technical; say what happened and what to do. */
const friendly = (message?: string | null): string | null => {
	if (!message) return null
	const text = message.toLowerCase()
	if (text.includes('rate limit') || text.includes('429'))
		return __(
			'The AI is busy right now. Wait a minute, then send your message again.'
		)
	return __('The AI could not reply this time. Try sending your message again.')
}

const textOf = (content: unknown): string => {
	if (typeof content === 'string') return content
	if (!Array.isArray(content)) return ''
	return content
		.filter((block) => block?.type === 'text')
		.map((block) => block.text)
		.join('')
}

const toolsOf = (content: unknown): string[] =>
	Array.isArray(content)
		? content
				.filter((block) => block?.type === 'tool_call')
				.map((block) => block.name)
		: []

// Flow names an app's tools `<app>__<tool>`; sessions from before that use the bare name.
const isTool = (name: unknown, tool: string): boolean =>
	name === tool || (typeof name === 'string' && name.endsWith(`__${tool}`))

const momentsOf = (content: unknown): Moment[] =>
	Array.isArray(content)
		? content
				.filter(
					(block) =>
						block?.type === 'tool_call' && isTool(block.name, 'show_moment')
				)
				.map((block) => ({
					id: block.id,
					moment: (block.arguments || {}).moment || block.arguments,
				}))
		: []

/**
 * One Flow session as a chat: the transcript so far, the reply streaming in, and send().
 * `hideFirstMessage` drops the opening message the server sent for the learner, such as a
 * role-play brief.
 */
export function useFlowChat(
	session: Ref<string | null | undefined>,
	{
		hideFirstMessage = false,
		runMethod = `${API}.run`,
	}: {
		hideFirstMessage?: boolean
		/** The method a reply is sent through; a role-play adds its own rules on top. */
		runMethod?: string
	} = {}
) {
	const socket = inject<Socket>('$socket')
	const { call } = useFrappe()
	const rows = ref<FlowRow[]>([])
	const partial = ref('')
	const activeTool = ref<string | null>(null)
	const running = ref(false)
	const error = ref<string | null>(null)
	const loading = ref(false)
	let cursor = 0
	let subscribed: string | null = null
	let poller: ReturnType<typeof setInterval> | null = null
	let sending = false
	let lastEventAt = 0
	let watchdog: ReturnType<typeof setInterval> | null = null
	// What the learner just sent, shown at once. The server's copy of it comes back a moment
	// later, sometimes seconds, and until then the chat looked as if nothing was sent.
	const justSent = ref<string | null>(null)
	let justSentAt = 0

	// What the server said to each tool call. A moment shows only once the server took it:
	// one refused, because the learner has not agreed to exercises yet, never appears, and nor
	// does one whose call failed, which the model sends again.
	const toolReplies = computed(() => {
		const replies = new Map<string, string>()
		const failed = new Set<string>()
		for (const row of rows.value)
			if (row.type === 'tool_result' && row.tool_call_id) {
				replies.set(row.tool_call_id, textOf(row.content))
				if (row.is_error) failed.add(row.tool_call_id)
			}
		return { replies, failed }
	})
	const shown = (moment: Moment) => {
		const reply = toolReplies.value.replies.get(moment.id)
		return (
			reply !== undefined &&
			!reply.startsWith(NOT_SHOWN) &&
			!toolReplies.value.failed.has(moment.id)
		)
	}

	// Exercises whose answer key the tutor said was wrong: the learner's answer stands.
	const keyFixed = computed(() => {
		const ids = new Set<string>()
		for (const row of rows.value) {
			if (row.type !== 'assistant_message' || !Array.isArray(row.content))
				continue
			for (const block of row.content) {
				if (
					block?.type !== 'tool_call' ||
					!isTool(block.name, 'my_key_was_wrong')
				)
					continue
				const moment = (block.arguments || {}).moment
				const reply = toolReplies.value.replies.get(block.id)
				if (
					typeof moment === 'string' &&
					reply !== undefined &&
					!reply.startsWith(NOT_FIXED)
				)
					ids.add(moment)
			}
		}
		return ids
	})
	const withFixedKey = (moment: Moment): Moment => {
		const result = results.value[moment.id]
		return keyFixed.value.has(moment.id) && result
			? {
					...moment,
					moment: withLearnerKey(moment.moment, result),
					keyFixed: true,
			  }
			: moment
	}

	const messages = computed<ChatMessage[]>(() => {
		const out: ChatMessage[] = []
		let firstUserSkipped = !hideFirstMessage
		// A reply that starts with a tool call and writes its words in the next message is one
		// message on screen. A learner's message, shown or not, ends that: a reply after an
		// exercise answer is a new message, never the end of the turn before it.
		let mergeable = false
		let turn = 0
		// An exercise on screen ends the turn: words written after it, before the learner
		// answers, react to an answer they have not given, so they are never shown.
		let exerciseShown = false
		for (const row of rows.value) {
			if (row.subagent_id) continue
			if (row.type === 'user_message') {
				mergeable = false
				exerciseShown = false
				turn += 1
				if (!firstUserSkipped) {
					firstUserSkipped = true
					continue
				}
				const text = typed(textOf(row.content).split(SYSTEM_NOTE)[0])
				if (hidden(text)) continue
				out.push({
					key: `u${row.seq}`,
					role: 'user',
					text,
					tools: [],
					moments: [],
					turn,
					ts: row.ts,
				})
			} else if (row.type === 'assistant_message') {
				const text = exerciseShown ? '' : textOf(row.content)
				exerciseShown ||= momentsOf(row.content).some(shown)
				const last = out[out.length - 1]
				if (mergeable && last?.role === 'assistant' && !last.text) {
					last.text = text
					last.tools.push(...toolsOf(row.content))
					last.moments.push(
						...momentsOf(row.content).filter(shown).map(withFixedKey)
					)
				} else {
					mergeable = true
					out.push({
						key: `a${row.seq}`,
						role: 'assistant',
						text,
						tools: toolsOf(row.content),
						moments: momentsOf(row.content).filter(shown).map(withFixedKey),
						turn,
						ts: row.ts,
					})
				}
			}
		}
		if (justSent.value !== null && !hidden(justSent.value))
			out.push({
				key: SENDING,
				role: 'user',
				text: justSent.value,
				tools: [],
				moments: [],
				turn: turn + 1,
				ts: justSentAt,
			})
		return out.filter(
			(message) =>
				message.text || message.moments.length || message.role === 'user'
		)
	})

	/** The turn being written now: one per message from the learner, shown or hidden. */
	const turn = computed(
		() =>
			rows.value.filter(
				(row) => !row.subagent_id && row.type === 'user_message'
			).length
	)

	/** Each answered moment's result, keyed by the moment's id. */
	const results = computed<Record<string, Record<string, any>>>(() => {
		const found: Record<string, Record<string, any>> = {}
		for (const row of rows.value) {
			if (row.type !== 'user_message') continue
			const text = typed(textOf(row.content).split(SYSTEM_NOTE)[0])
			if (!text.startsWith(MOMENT_RESULT)) continue
			try {
				const result = JSON.parse(text.slice(MOMENT_RESULT.length))
				if (result.id)
					found[result.id] = keyFixed.value.has(result.id)
						? { ...result, correct: true }
						: result
			} catch {
				// a malformed result is just not shown as answered
			}
		}
		return found
	})

	// Whether this turn already shows an exercise, so the words streaming after it stay hidden.
	const exerciseOnScreen = computed(() => {
		const last = messages.value[messages.value.length - 1]
		return Boolean(
			last?.role === 'assistant' &&
				last.turn === turn.value &&
				last.moments.length
		)
	})

	const apply = (row: FlowRow) => {
		lastEventAt = Date.now()
		if (row.subagent_id) return
		if (typeof row.seq === 'number') {
			if (row.seq <= cursor) return
			cursor = row.seq
			rows.value.push(row)
			// The server's copy has arrived: it takes the place of the one shown meanwhile.
			if (row.type === 'user_message') justSent.value = null
		}
		switch (row.type) {
			case 'run_started':
				running.value = true
				error.value = null
				break
			case 'text_delta':
				if (!exerciseOnScreen.value) partial.value += row.text ?? ''
				activeTool.value = null
				break
			case 'tool_call_started':
				activeTool.value = row.name ?? null
				break
			case 'assistant_message':
				partial.value = ''
				break
			case 'run_error':
				error.value = friendly(row.message)
				break
			case 'run_ended':
				running.value = false
				partial.value = ''
				activeTool.value = null
				break
		}
	}

	const load = async () => {
		if (!session.value) return
		loading.value = true
		try {
			// The active view is a snapshot; catching up from a cursor needs every row since it.
			// Through Learning: Flow refuses website users, and learners often are.
			const { message: data } = await call.post('lms.lms.ai.api.session_entries', {
				session: session.value,
				since: cursor,
				path: cursor ? 'all' : 'active',
			})
			const entries = (data.entries ?? []).sort(
				(a: FlowRow, b: FlowRow) => (a.seq ?? 0) - (b.seq ?? 0)
			)
			entries.forEach(apply)
			partial.value = ''
			for (const event of data.preview ?? []) apply(event)
			// A load that started before a send cannot see the new turn yet, so it may not end it.
			running.value = Boolean(data.running) || sending
		} finally {
			loading.value = false
		}
	}

	const onEvent = (event: FlowRow) => {
		if (event?.session_id !== session.value) return
		if (typeof event.seq === 'number' && event.seq > cursor + 1) {
			load()
			return
		}
		apply(event)
	}

	const onResync = (notice: { session?: string }) => {
		if (notice?.session === session.value) load()
	}

	// A relay that never answers (socketio down, or still connecting) must not hold the
	// transcript back: after a moment we read the log without it and poll while a reply runs.
	const subscribe = (name: string) =>
		new Promise<boolean>((resolve) => {
			if (!socket) return resolve(false)
			let late = false
			const timer = setTimeout(() => {
				late = true
				resolve(false)
			}, 2000)
			socket.emit('flow:subscribe', name, (ack: { subscribed?: boolean }) => {
				clearTimeout(timer)
				if (!late) return resolve(ack?.subscribed === true)
				// The relay answered after we gave up on it: adopt the subscription if this is
				// still the session on screen, otherwise let the server drop it.
				if (ack?.subscribed && session.value === name) subscribed = name
				else if (ack?.subscribed) socket.emit('flow:unsubscribe', name)
			})
		})

	const unsubscribe = () => {
		if (subscribed && socket) socket.emit('flow:unsubscribe', subscribed)
		subscribed = null
	}

	const start = async (name: string | null | undefined) => {
		unsubscribe()
		rows.value = []
		justSent.value = null
		partial.value = ''
		cursor = 0
		running.value = false
		error.value = null
		if (!name) return
		if (await subscribe(name)) subscribed = name
		await load()
	}

	// Without the live relay (an old socketio process, or the access check failed), read the
	// log every few seconds while a reply is on its way instead of waiting forever.
	watch(running, (busy) => {
		if (busy && !subscribed && !poller) poller = setInterval(load, 2000)
		if (!busy && poller) {
			clearInterval(poller)
			poller = null
		}
	})

	// A reply whose end never reaches us (a dropped socket event) would leave the chat thinking
	// forever. While a reply runs and nothing has arrived for a while, the log decides.
	watch(running, (busy) => {
		if (busy && !watchdog) {
			lastEventAt = Date.now()
			watchdog = setInterval(() => {
				if (!sending && Date.now() - lastEventAt > SILENCE_MS) {
					lastEventAt = Date.now()
					void load()
				}
			}, SILENCE_MS / 3)
		}
		if (!busy && watchdog) {
			clearInterval(watchdog)
			watchdog = null
		}
	})

	/** `spoken`: the learner said it aloud. A lesson's reply method counts it; Flow's own takes no
	 * such argument, so it goes only to a method of the lesson's. */
	const send = async (
		text: string,
		{ spoken = false }: { spoken?: boolean } = {}
	) => {
		if (!session.value || !text.trim()) return
		running.value = true
		error.value = null
		sending = true
		justSentAt = Date.now() / 1000
		justSent.value = text
		try {
			await call.post(runMethod, {
				session: session.value,
				message: text,
				...(spoken && runMethod !== `${API}.run` ? { spoken: 1 } : {}),
			})
			sending = false
			await load()
		} catch (err) {
			// Refused by the server: it was never sent. A failed read after it was taken is not
			// that, and the message stays until the server's copy comes.
			if (sending) justSent.value = null
			running.value = false
			error.value = resourceErrorMessage(err)
		} finally {
			sending = false
		}
	}

	socket?.on('flow:event', onEvent)
	socket?.on('flow:resync', onResync)
	watch(session, start, { immediate: true })

	onBeforeUnmount(() => {
		socket?.off('flow:event', onEvent)
		socket?.off('flow:resync', onResync)
		unsubscribe()
		if (poller) clearInterval(poller)
		if (watchdog) clearInterval(watchdog)
	})

	return {
		messages,
		turn,
		results,
		partial,
		activeTool,
		running,
		error,
		loading,
		send,
		reload: load,
	}
}
