export interface LMSPrice {
	name?: string
	idx?: number
	/**	Country : Link - Country	*/
	country: string
	/**	Price Type : Select	*/
	price_type: 'Fixed' | 'Percent Off'
	/**	Amount : Currency	*/
	amount?: number
	/**	Currency : Link - Currency	*/
	currency?: string | null
	/**	Percent Off : Percent	*/
	percent_off?: number
}
