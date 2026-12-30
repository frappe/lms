/**
 * An exercise whose answer key Lumi said was wrong, keyed to the learner's own answer instead,
 * so it shows as right everywhere it is drawn.
 */
export function withLearnerKey(
	moment: Record<string, any>,
	result: Record<string, any>
): Record<string, any> {
	switch (moment?.kind) {
		case 'order':
			return Array.isArray(result.order) ? { ...moment, steps: result.order } : moment
		case 'fill':
			return Array.isArray(result.filled) ? { ...moment, answers: result.filled } : moment
		case 'build':
			return {
				...moment,
				slots: (moment.slots || []).map((slot: Record<string, any>, i: number) => ({
					...slot,
					answer: result.filled?.[i] ?? slot.answer,
				})),
			}
		case 'match':
			return {
				...moment,
				pairs: (moment.pairs || []).map((pair: Record<string, any>, i: number) => ({
					...pair,
					right: result.matched?.[i] ?? pair.right,
				})),
			}
		case 'sort':
			return {
				...moment,
				items: (moment.items || []).map((item: Record<string, any>, i: number) => ({
					...item,
					bucket: result.placed?.[i] ?? item.bucket,
				})),
			}
		case 'choose':
		case 'bet':
			return {
				...moment,
				options: (moment.options || []).map((option: unknown, i: number) => ({
					...(typeof option === 'string' ? { text: option } : (option as object)),
					correct: i === result.picked,
				})),
			}
		case 'spot':
			return {
				...moment,
				segments: (moment.segments || []).map((segment: Record<string, any>, i: number) => ({
					...segment,
					is_issue: (result.picked || []).includes(i),
				})),
			}
		case 'rate':
			return typeof result.value === 'number' ? { ...moment, answer: result.value } : moment
		default:
			return moment
	}
}
