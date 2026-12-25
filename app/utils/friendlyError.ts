/**
 * Every failure a person sees is in plain words, in the page's language: what happened and what to do next.
 * - A server message a person can meet is translated (SERVER_MESSAGES).
 * - Any other failure gets the plain message of its kind (signed out, not allowed, not found, too big …).
 * - The technical text is never shown; it goes to the browser console for whoever fixes the problem.
 * Messages live in i18n/errors.ts.
 */
import { messages } from '../i18n/messages'
import { ApiError } from './apiError'

const pageLanguage = (): 'ar' | 'en' =>
  (typeof document !== 'undefined' && document.documentElement.lang?.startsWith('ar') ? 'ar' : 'en')

/** A message in the page's language (outside components, where useAppPreferences is not at hand). */
export function say(key: string): string {
  return messages[pageLanguage()]?.[key] ?? messages.en[key] ?? key
}

/** Server messages (English, as the API words them) → plain messages. Order matters: the first match wins. */
const SERVER_MESSAGES: Array<[RegExp, string]> = [
  [/^(a )?sku or barcode (is )?already (used|exists)|^barcode already assigned/i, 'srv_skuOrBarcodeTaken'],
  [/^a merchant with this name already exists/i, 'srv_merchantNameTaken'],
  [/^this name is already used/i, 'srv_nameTaken'],
  [/^an account with this email already exists/i, 'srv_emailTaken'],
  [/^an account with this phone number already exists/i, 'srv_phoneTaken'],
  [/^incorrect email or password/i, 'srv_wrongLogin'],
  [/^your account is awaiting administrator approval/i, 'srv_accountPending'],
  [/^registration is temporarily unavailable/i, 'srv_registrationClosed'],
  [/^too many wrong passwords/i, 'srv_tooManyPasswords'],
  [/^wrong room password/i, 'srv_wrongRoomPassword'],
  [/^this room is full/i, 'srv_roomFull'],
  [/^this call room no longer exists/i, 'srv_roomGone'],
  [/^join the call first|^you are not in this call/i, 'srv_joinCallFirst'],
  [/^that participant has left the call/i, 'srv_participantLeft'],
  [/^only the room creator/i, 'srv_closeRoomOnlyCreator'],
  [/^the product needs at least one photo/i, 'srv_photoRequired'],
  [/^every variant needs at least one photo/i, 'srv_variantPhotoRequired'],
  [/^add at least one variant before sending/i, 'srv_addVariantFirst'],
  [/^enter the requested product price and quantity/i, 'srv_priceQuantityRequired'],
  [/^image (exceeds|dimensions are too large)/i, 'srv_imageTooBig'],
  [/^invalid or unsupported image/i, 'srv_imageUnreadable'],
  [/^audio recording is empty/i, 'srv_audioEmpty'],
  [/^audio recording exceeds/i, 'srv_audioTooBig'],
  [/^unsupported audio format/i, 'srv_audioFormat'],
  [/^(write a message|provide a message)/i, 'srv_messageEmpty'],
  [/^messages cannot exceed/i, 'srv_messageTooLong'],
  [/^you cannot start a direct chat with yourself/i, 'srv_chatSelf'],
  [/^enter a barcode or attach a barcode photo/i, 'srv_barcodeOrPhoto'],
  [/^(product )?barcode not found/i, 'srv_barcodeUnknown'],
  [/^this request has already been/i, 'srv_alreadyDecided'],
  [/^you cannot deactivate or remove your own superadmin/i, 'srv_selfSuperadmin'],
  [/^at least one (active )?superadmin account must remain/i, 'srv_keepOneSuperadmin'],
  [/^(a superadmin account must remain an admin|only users with the admin role can be superadmins)/i, 'srv_superadminMustBeAdmin'],
  [/^password must be/i, 'srv_passwordLength'],
  [/^room name must be/i, 'srv_roomNameLength'],
  [/^system merchants cannot be renamed/i, 'srv_systemMerchant'],
  [/^select a merchant/i, 'srv_selectMerchant'],
  [/^upload failed/i, 'srv_uploadFailed'],
  [/^report (artifact is no longer available|not found)/i, 'srv_reportGone'],
  [/^the product could not be created/i, 'srv_productCreateFailed'],
  [/^(account session is no longer active|your account session is no longer active|invalid or expired session|sign in required|user session not found|active user not found)/i, 'err_signedOut'],
  [/^(only |this operation is restricted|.* is restricted to|your account cannot|the dev assistant is available only)/i, 'srv_onlyAdminDev'],
]

/** Plain message for a failure: HTTP status (undefined when the server could not be reached) and the server's own text. */
export function friendlyError(status: number | undefined, technical = ''): string {
  if (technical) console.warn('[AI Warehouse]', status ?? 'no connection', technical) // for whoever fixes it
  const text = technical.trim()
  for (const [pattern, key] of SERVER_MESSAGES) if (pattern.test(text)) return say(key)
  if (status === undefined) return say('err_network')
  if (status === 401) return say('err_signedOut')
  if (status === 403) return say('err_forbidden')
  if (status === 404 || status === 410) return say('err_notFound')
  if (status === 409) return say('err_conflict')
  if (status === 413) return say('err_tooLarge')
  if (status === 429) return say('err_tooMany')
  if (status === 408 || status === 504) return say('err_slow')
  if (status >= 500) return say('err_server')
  if (status >= 400) return say('err_checkInput')
  return say('err_unknown')
}

/** A failed `$fetch` (the sign-in and sign-up pages, before there is a session) as the same error every other request gives. */
export function fetchError(cause: unknown): ApiError {
  const { statusCode, data } = cause as { statusCode?: number; data?: { detail?: unknown } }
  const detail = data?.detail
  const technical = !statusCode ? String(cause) : typeof detail === 'string' ? detail : JSON.stringify(detail ?? '')
  return new ApiError(friendlyError(statusCode, technical), { status: statusCode, detail })
}
