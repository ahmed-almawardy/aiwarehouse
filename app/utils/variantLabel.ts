/** "Black · Classic · XL · 2": a variant's colour, then its style, size and label when it has them (the same label the API
 *  puts in stock-out orders and barcode labels). Two sizes (or two labels) of one colour read apart everywhere. */
export const variantLabel = (item: { color_name?: string | null; style?: string | null; size?: string | null; label?: string | null }) =>
  [item.color_name, item.style, item.size, item.label].map(part => (part ?? '').trim()).filter(Boolean).join(' · ')
