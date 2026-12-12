import { getCurrentInstance, onBeforeUnmount, ref } from 'vue'
import { useFrappe } from '@/data'
import { pickVoice } from '@/composables/useVoice'
import { VOICES, type CharacterKey } from '@/utils/characters'

/**
 * Reads replies aloud sentence by sentence, with the sentence being spoken as a live
 * caption. A hosted voice (lms.lms.ai.api.speech) is used when the site has one; the
 * browser's speechSynthesis otherwise. Replies queue, so a burst of messages is read
 * in full and in order — not just the newest one.
 *
 * Audio for the next sentences is fetched while the current one plays, and the caption
 * changes only when its audio actually starts, so the voice and the caption stay
 * together and the gap between sentences is the fetch time left over, usually none.
 */

const PROVIDER_KEY = 'lms.goals.voice-provider'

/** A dev override: 'browser', or a provider name. Learners never choose this. */
export const preferredProvider = (): string | null => {
	try {
		return window.localStorage.getItem(PROVIDER_KEY)
	} catch {
		return null
	}
}

let hostedProviders: string[] | null = null

/** The hosted voices the site offers, asked once per page. */
export async function speechProviders(): Promise<string[]> {
	if (hostedProviders === null) {
		try {
			const { message } = await useFrappe().call.get<{
				message: string[] | null
			}>('lms.lms.ai.api.speech_providers')
			hostedProviders = message || []
		} catch {
			hostedProviders = []
		}
	}
	return hostedProviders
}

/** Citations and markdown are for the eye; the voice reads plain sentences. A citation is
 * any bracketed source, with a page ([Manual · p.3]) or without one ([Manual V 2.1]). */
export const speechText = (text: string): string =>
	(text || '')
		.replace(/\[[^\]]*\](?!\()/g, '')
		.replace(/[*_#`>]/g, '')
		.replace(/\s+/g, ' ')
		// A citation cut from before a full stop leaves a space the caption would show.
		.replace(/\s+([.,!?;:])/g, '$1')
		.trim()

// The voice server makes about 45 characters a second and one request at a time, so chunks
// stay short: a long one holds up everything queued behind it.
const CHUNK_LENGTH = 120
// The opening words go out on their own, cut at a pause, so the voice starts within a second.
const FIRST_CHUNK = 60
// How long one chunk's audio may take to arrive before the browser voice says it instead.
const FETCH_TIMEOUT_MS = 12000
// A clip that never reports its end is let go this long after it should have finished.
const END_GRACE_MS = 1500
// The longest a chunk can take to say, for a clip or browser voice that never reports anything.
const MAX_CHUNK_MS = 30000

// The chunk playing and the one after it. More only queues work on the server that a
// barge-in throws away, and the next reply then waits behind it.
const PREFETCH = 2

/** Sentences to speak one at a time, so captions track the voice without timestamps.
 * Short neighbouring sentences travel together: each request to the voice costs a round
 * trip, and a run of five-word sentences is where the gaps were heard. */
export const splitSentences = (text: string): string[] => {
	const parts = speechText(text)
		.split(/(?<=[.!?])\s+/)
		.map((part) => part.trim())
		.filter(Boolean)
	if (parts[0] && parts[0].length > FIRST_CHUNK)
		parts.splice(0, 1, ...atPause(parts[0]))
	const chunks: string[] = []
	for (const part of parts) {
		const last = chunks[chunks.length - 1]
		// The first sentence always goes alone: a short request comes back in under a second,
		// so the voice starts while the longer chunks behind it are still being made.
		if (
			last &&
			chunks.length > 1 &&
			last.length + part.length + 1 <= CHUNK_LENGTH
		)
			chunks[chunks.length - 1] = `${last} ${part}`
		else chunks.push(part)
	}
	return chunks
}

/** A long opening sentence split at its first semicolon or colon past a few words, so the
 * first request is short. A comma is not split on: each part is its own clip, and the gap
 * between them sounds like a pause the sentence never had. */
const atPause = (sentence: string): string[] => {
	const match = /^(.{20,}?[;:])\s+(.+)$/.exec(sentence)
	return match && match[1].length <= FIRST_CHUNK
		? [match[1], match[2]]
		: [sentence]
}

/** Words the voices get wrong, spelled the way they are said. Captions keep the real spelling. */
const SAY_AS: [RegExp, string][] = [[/\bFrappe\b/g, 'Frappay']]
export const pronounce = (sentence: string): string =>
	SAY_AS.reduce((text, [word, said]) => text.replace(word, said), sentence)
		// The voice reads a dash or a quote mark as a pause: "thank-you" is said as two
		// words, a spaced dash as a comma, and quotes are dropped.
		.replace(/\s[—–-]\s/g, ', ')
		.replace(/(\p{L})-(?=\p{L})/gu, '$1 ')
		.replace(/["“”]/g, '')

/** One chunk's audio from the hosted voice, or null when the browser voice speaks. */
const requestAudio = async (
	sentence: string,
	character: CharacterKey
): Promise<Response | null> => {
	const provider = preferredProvider()
	if (provider === 'browser' || !(await speechProviders()).length) return null
	return fetch('/api/method/lms.lms.ai.api.speech', {
		method: 'POST',
		// A voice that does not answer must not hold the lesson: the browser voice takes over.
		signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
		headers: {
			'Content-Type': 'application/json',
			'X-Frappe-CSRF-Token':
				(window as unknown as { csrf_token?: string }).csrf_token || '',
		},
		body: JSON.stringify({
			text: pronounce(sentence),
			character,
			provider: provider || undefined,
		}),
	})
}

/** Has the voice made a reply's first chunks before it is read out. The server keeps the
 * audio it makes, so reading the reply later plays them at once. */
export const warmSpeech = (text: string, character: CharacterKey) => {
	for (const sentence of splitSentences(text).slice(0, PREFETCH))
		requestAudio(sentence, character).catch(() => null)
}

interface QueueItem {
	sentence: string
	character: CharacterKey
	/** The audio being fetched ahead; null means the browser voice carries it. */
	url?: Promise<string | null>
}

export function useSpeech() {
	const speaking = ref(false)
	const caption = ref('')
	/** Sentences still waiting after the one being spoken. */
	const remaining = ref(0)
	const queue: QueueItem[] = []
	const blobUrls = new Set<string>()
	let generation = 0
	let audio: HTMLAudioElement | null = null

	const enqueue = (text: string, character: CharacterKey = 'lumi') => {
		const sentences = splitSentences(text)
		if (!sentences.length) return
		for (const sentence of sentences) queue.push({ sentence, character })
		remaining.value = queue.length
		if (!speaking.value) void drain(generation)
	}

	const stop = () => {
		generation += 1
		queue.length = 0
		remaining.value = 0
		audio?.pause()
		audio = null
		for (const url of blobUrls) URL.revokeObjectURL(url)
		blobUrls.clear()
		if ('speechSynthesis' in window) window.speechSynthesis.cancel()
		speaking.value = false
		caption.value = ''
	}

	const drain = async (token: number) => {
		speaking.value = true
		try {
			while (queue.length && token === generation) {
				for (const item of queue.slice(0, PREFETCH))
					item.url ||= fetchAudio(item)
				const item = queue.shift()!
				remaining.value = queue.length
				const url = await item.url!
				if (token !== generation) return
				caption.value = item.sentence
				if (url) await playUrl(url, token)
				else await playBrowser(item.sentence, item.character, token)
			}
		} finally {
			if (token === generation) {
				speaking.value = false
				caption.value = ''
			}
		}
	}

	const fetchAudio = async (item: QueueItem): Promise<string | null> => {
		try {
			const response = await requestAudio(item.sentence, item.character)
			if (!response?.ok) return null
			const url = URL.createObjectURL(await response.blob())
			blobUrls.add(url)
			return url
		} catch {
			// The provider hiccuped; the browser voice carries this sentence.
			return null
		}
	}

	const playUrl = async (url: string, token: number) => {
		try {
			if (token !== generation) return
			audio = new Audio(url)
			const clip = audio
			await new Promise<void>((resolve) => {
				// Some players never send `ended` (a stalled stream, a device change); the
				// lesson waits for this clip, so it is let go once it should have finished.
				let timer = setTimeout(resolve, MAX_CHUNK_MS)
				clip.onloadedmetadata = () => {
					if (!Number.isFinite(clip.duration)) return
					clearTimeout(timer)
					timer = setTimeout(resolve, clip.duration * 1000 + END_GRACE_MS)
				}
				const done = () => {
					clearTimeout(timer)
					resolve()
				}
				clip.onended = done
				clip.onerror = done
				// Autoplay can be refused on a reload with no gesture yet; skip the audio,
				// keep the caption.
				clip.play().catch(done)
			})
		} finally {
			URL.revokeObjectURL(url)
			blobUrls.delete(url)
		}
	}

	const playBrowser = (
		sentence: string,
		character: CharacterKey,
		token: number
	) =>
		new Promise<void>((resolve) => {
			if (!('speechSynthesis' in window) || token !== generation)
				return resolve()
			const utterance = new SpeechSynthesisUtterance(pronounce(sentence))
			const profile = VOICES[character]
			const voice = pickVoice(profile)
			if (voice) {
				utterance.voice = voice
				utterance.lang = voice.lang
			}
			utterance.pitch = profile.pitch
			utterance.rate = profile.rate
			// Browsers sometimes drop `end` for a long utterance; it is let go after it should
			// have finished, at about fifteen characters a second.
			const timer = setTimeout(
				resolve,
				Math.min(MAX_CHUNK_MS, (sentence.length / 15) * 1000 + END_GRACE_MS * 2)
			)
			const done = () => {
				clearTimeout(timer)
				resolve()
			}
			utterance.onend = done
			utterance.onerror = done
			window.speechSynthesis.speak(utterance)
		})

	// Tests build this outside a component; there, the caller stops it.
	if (getCurrentInstance()) onBeforeUnmount(stop)

	return { speaking, caption, remaining, enqueue, stop }
}
