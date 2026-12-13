/**
 * Browser previews of files chosen but not saved yet (photos and videos): one object URL per File, shared by every
 * component that shows it, and released when the file is removed or the dialog closes.
 */
const previews: Map<File, string> = new Map()

export function previewOf(file: File): string {
  let url = previews.get(file)
  if (!url) {
    url = URL.createObjectURL(file)
    previews.set(file, url)
  }
  return url
}

export function releasePreview(file: File | null | undefined) {
  const url = file && previews.get(file)
  if (!url) return
  URL.revokeObjectURL(url)
  previews.delete(file!)
}

export function releaseAllPreviews() {
  for (const url of previews.values()) URL.revokeObjectURL(url)
  previews.clear()
}
