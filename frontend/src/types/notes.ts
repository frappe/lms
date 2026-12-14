export type Note = {
	highlighted_text?: string
	color?: string
	name: string
	note?: string | null
	lesson?: string
	member?: string
}

export type Notes = {
	data: Note[] | null
	reload: () => void
}
