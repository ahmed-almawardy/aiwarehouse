/**
 * Arabic name for a picked colour: the perceptually nearest entry (CIE Lab distance) of a named palette.
 *
 * Names and anchor HEX values follow the backend vocabulary (product_command_rules.resolve_color_hex,
 * color_matching.AR_COLORS), so a variant saved as "أسود" is found again by chat commands such as
 * "بيع الأسود". The picked HEX itself is stored unchanged next to the name.
 */
const PALETTE: ReadonlyArray<readonly [name: string, hex: string]> = [
  ['أسود', '#000000'], ['أبيض', '#FFFFFF'], ['أوف وايت', '#FAF9F6'], ['عاجي', '#FFFFF0'], ['كريمي', '#FFFDD0'],
  ['رمادي', '#808080'], ['فضي', '#C0C0C0'], ['فحمي', '#36454F'], ['جرافيت', '#383838'], ['تيتانيوم', '#878681'],
  ['أحمر', '#D32F2F'], ['نبيتي', '#800020'], ['عنابي', '#800000'], ['وردي', '#EC407A'], ['روز جولد', '#B76E79'],
  ['فوشيا', '#FF00FF'], ['برتقالي', '#F57C00'], ['أصفر', '#FBC02D'], ['ذهبي', '#D4AF37'], ['شامبين', '#F7E7CE'],
  ['بيج', '#D7CCC8'], ['بني', '#795548'], ['برونزي', '#CD7F32'], ['نحاسي', '#B87333'], ['أخضر', '#388E3C'],
  ['أخضر غامق', '#006400'], ['زيتي', '#808000'], ['نعناعي', '#98FF98'], ['تركواز', '#008080'], ['سماوي', '#00BCD4'],
  ['لبني', '#ADD8E6'], ['أزرق', '#1976D2'], ['أزرق غامق', '#00008B'], ['كحلي', '#1A237E'], ['بنفسجي', '#7B1FA2'],
  ['لافندر', '#E6E6FA'],
  // Extra anchors (a name may appear more than once) so pure web colours land on the everyday name.
  ['أحمر', '#FF0000'], ['أخضر', '#00FF00'], ['أزرق', '#0000FF'], ['برتقالي', '#FFA500'], ['ذهبي', '#FFD700'],
  ['بني', '#8B4513'], ['بيج', '#F5F5DC'], ['بنفسجي', '#8000FF'],
]

type Lab = readonly [number, number, number]

function hexToLab(hex: string): Lab | null {
  const match = /^#?([0-9a-f]{6})$/i.exec(hex.trim())
  if (!match) return null
  const value = Number.parseInt(match[1]!, 16)
  const [r, g, b] = [(value >> 16) & 255, (value >> 8) & 255, value & 255].map(channel => {
    const c = channel / 255
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }) as [number, number, number]
  // sRGB (D65) -> XYZ, normalised by the reference white
  const xyz = [
    (r * 0.4124 + g * 0.3576 + b * 0.1805) / 0.95047,
    r * 0.2126 + g * 0.7152 + b * 0.0722,
    (r * 0.0193 + g * 0.1192 + b * 0.9505) / 1.08883,
  ].map(t => (t > 216 / 24389 ? Math.cbrt(t) : (841 / 108) * t + 4 / 29)) as [number, number, number]
  return [116 * xyz[1] - 16, 500 * (xyz[0] - xyz[1]), 200 * (xyz[1] - xyz[2])]
}

const PALETTE_LAB = PALETTE.map(([name, hex]) => [name, hexToLab(hex)!] as const)

/** Arabic colour name for a `#RRGGBB` value, or '' when the value is not a colour. */
export function arabicColorName(hex: string): string {
  const lab = hexToLab(hex)
  if (!lab) return ''
  let best = ''
  let bestDistance = Number.POSITIVE_INFINITY
  for (const [name, [l, a, b]] of PALETTE_LAB) {
    const distance = (lab[0] - l) ** 2 + (lab[1] - a) ** 2 + (lab[2] - b) ** 2
    if (distance < bestDistance) {
      best = name
      bestDistance = distance
    }
  }
  return best
}
