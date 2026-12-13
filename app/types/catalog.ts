export type SearchMode = 'image' | 'barcode' | 'database'

export interface ProductImage {
  url?: string
  path?: string
  variant?: string
}

export interface CatalogProductProp {
  id: string
  price: string | number
  quantity: number
  color_name: string
  color_hex: string
  currency: string
  batch_total_value?: string
  created_at?: string | null
  updated_at?: string | null
  merchant_stocks?: Array<{
    merchant_id: string
    merchant_name?: string | null
    quantity: number
  }>
}

export interface CatalogProduct {
  id?: string
  product_id?: string
  sku?: string | null
  brand?: string | null
  name?: string
  description_ar?: string | null
  description_en?: string | null
  price?: number | string
  currency?: string
  quantity?: number
  color_name?: string | null
  color_hex?: string | null
  product_props?: CatalogProductProp[]
  inventory_value?: string | null
  inventory_value_currency?: string | null
  inventory_value_by_currency?: Array<{ currency: string; amount: string }>
  barcode?: string | null
  barcode_format?: string | null
  confidence?: number
  similarity_score?: number
  score_percent?: number
  relation?: string
  image?: string
  image_path?: string
  images?: Array<string | ProductImage>
}

export interface BarcodeScanRow {
  barcode?: string
  format?: string
  product?: CatalogProduct | null
}

export interface GeneratedImage {
  url?: string
  path?: string
  variant?: string
}

export interface SearchResponse {
  type?: string
  image?: string
  reason?: string
  confidence?: number
  similarity_score?: number
  score_percent?: number
  match_threshold_percent?: number
  answer?: string
  role?: string
  available_tables?: string[]
  relation?: string
  product?: CatalogProduct | null
  product_prop?: CatalogProductProp | null
  product_props?: CatalogProductProp[]
  products?: CatalogProduct[]
  results?: BarcodeScanRow[]
  images?: GeneratedImage[]
  description?: unknown
  result?: SearchResponse
  detail?: string
  period?: string
  period_label?: string
  timezone?: string
  start_at?: string
  end_at?: string
  event_count?: number
  truncated?: boolean
  summary?: Record<string, number>
  chart_data?: Array<{ key: string; label: string; count: number }>
  events_preview?: Array<{
    id: string
    product_name: string
    sku?: string | null
    event_label: string
    created_at?: string | null
    quantity_before?: number | null
    quantity_after?: number | null
    price_before?: string | null
    price_after?: string | null
  }>
  downloads?: { pdf?: string; excel?: string; chart?: string }
  message?: string
  approval_id?: string
  approval_status?: string
  product_name?: string
}

export interface ChatMessage {
  id: string
  role: 'assistant' | 'user'
  text: string
  createdAt?: string
  mode?: SearchMode
  barcode?: string
  attachmentName?: string
  attachmentUrl?: string
  response?: SearchResponse
  error?: boolean
}

export interface ConversationSummary {
  id: string
  title: string
  updated_at: string
  created_at?: string
  preview?: string | null
}

export interface ConversationDetail extends ConversationSummary {
  messages: Array<{
    id: string
    role: 'assistant' | 'user' | 'system'
    content: string
    mode?: SearchMode | null
    barcode?: string | null
    created_at?: string
    attachment_url?: string | null
    attachment_name?: string | null
    response?: SearchResponse | null
    error?: boolean
  }>
}

export interface ChatTurnResponse {
  conversation?: ConversationSummary
  conversation_id?: string
  user_message?: ConversationDetail['messages'][number]
  assistant_message?: ConversationDetail['messages'][number]
  result?: SearchResponse
  response?: SearchResponse
}

export interface UserMemory {
  id: string
  content: string
  category?: string
  created_at?: string
  updated_at?: string
}

export interface MemorySettings {
  enabled: boolean
}

export type UserRole = 'admin' | 'dev' | 'moderator' | 'normal'

export interface CurrentUser {
  id: string
  email: string
  phone?: string | null
  role: UserRole
  is_superadmin: boolean
}

export interface AdminUser {
  id: string
  email: string
  phone?: string | null
  role: UserRole
  is_superadmin: boolean
  is_active: boolean
  created_at?: string | null
}

export type ProductForm = {
  name: string
  brand: string
  merchant: string
  descriptionAr: string
  descriptionEn: string
}


export interface EntityAutocompleteItem {
  id: string
  label: string
  description?: string
}



export interface ProductBatchDraft {
  key: number
  /** Set for a batch that already exists (product editor in edit mode); absent for a new batch. */
  id?: string
  /** Existing batches: units held by merchant balances (the quantity floor), current photo and the loaded values. */
  allocated?: number
  photoUrl?: string | null
  original?: { quantity: number; colorName: string; colorHex: string; price: string; descriptionAr: string; descriptionEn: string }
  // Vue's v-model on type="number" can produce numbers at runtime.
  quantity: string | number
  colorName: string
  colorHex: string
  price: string | number
  priceManuallySet: boolean
  descriptionAr: string
  descriptionEn: string
  photo: File | null
}
