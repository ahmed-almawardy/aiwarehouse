/** "Black · Classic · XL": a variant's colour, then its style and size when it has them (the same label the API puts in
 *  stock-out orders and barcode labels). Two sizes of one colour read apart everywhere a variant is named. */
export const variantLabel = (item: { color_name?: string | null; style?: string | null; size?: string | null }) =>
  [item.color_name, item.style, item.size].map(part => (part ?? '').trim()).filter(Boolean).join(' · ')
