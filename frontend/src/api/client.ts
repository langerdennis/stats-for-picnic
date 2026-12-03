export type BucketType =
  | 'produce'
  | 'protein'
  | 'whole_food'
  | 'staple'
  | 'treat_snack'
  | 'beverage'
  | 'household'

export interface ScoreDriver {
  picnic_id: string
  name: string
  bucket: string
  nova_group: number | null
  reason: string
  impact: 'positive' | 'negative'
  weight_g: number
}

export interface SubScores {
  protein_score: number
  fresh_score: number
  nova_score: number
  snack_score: number
}

export interface GoalCheck {
  key: 'protein' | 'fresh' | 'nova' | 'snacks'
  label: string
  met: boolean
  detail: string
}

export interface QualityTier {
  label: string
  tone: 'sage' | 'neutral' | 'amber'
  goals_met: number
  goals_total: number
  goals: GoalCheck[]
}

export interface BasketScoreResult {
  score: number
  protein_per_1000_kcal: number
  fresh_share_pct: number
  nova_1_2_share_pct: number
  snack_share_pct: number
  total_food_weight_g: number
  included_item_count: number
  ignored_item_count: number
  sub_scores: SubScores
  tier: QualityTier
  positive_drivers: ScoreDriver[]
  negative_drivers: ScoreDriver[]
  insight_text: string
}

export interface ScoringTargets {
  protein_per_1000_kcal: number
  fresh_share_pct: number
  nova_1_2_share_pct: number
  snack_share_pct: number
}

export interface CartQuickWin {
  picnic_id: string
  name: string
  bucket: string
  unit_quantity: string | null
  score_delta: number
  projected_score: number
  reason: string
  image_url: string
}

export interface CartRemoveWin {
  picnic_id: string
  name: string
  bucket: string
  score_delta: number
  projected_score: number
  reason: string
  image_url: string
}

export interface PicnicSearchItem {
  picnic_id: string
  name: string
  unit_quantity: string | null
  price_cents: number
  image_url: string | null
  bucket: string | null
  nova_group: number | null
  in_catalog: boolean
}

export interface WeekTrendPoint {
  iso_week: string
  score: number
  protein_per_1000_kcal: number | null
  fresh_share_pct: number | null
  nova_1_2_share_pct: number | null
  snack_share_pct: number | null
}

export interface MealieRecipe {
  mealie_id: string
  slug: string
  name: string
  image_url: string | null
  health_score: number | null
  score_summary: string | null
  protein_level: string | null
  veggie_level: string | null
  nova_estimate: number | null
  scored_source: string | null
  ingredients: string[]
}

export interface MealiePlanEntry {
  id: number
  plan_date: string
  iso_week: string
  entry_type: string
  title: string
  recipe: MealieRecipe | null
}

export interface DashboardResponse {
  demo_mode: boolean
  picnic_status: string
  mealie_configured: boolean
  current_week_iso: string
  current_week_metrics: BasketScoreResult | null
  delta_vs_avg: number | null
  avg_8_weeks: number | null
  healthy_streak_weeks: number
  best_8_week_score: number | null
  is_personal_best: boolean
  pending_enrichment_count: number
  trend_8_weeks: WeekTrendPoint[]
  live_cart_score: number | null
  live_cart_item_count: number
  live_cart_total_cents: number
  next_slot_start: string | null
  next_slot_end: string | null
  next_slot_cutoff: string | null
  delivery_slots: DeliverySlot[]
  top_cart_quick_win: CartQuickWin | null
  weekly_mealie_entries: MealiePlanEntry[]
  last_sync_at: string | null
}

export interface DeliverySlot {
  slot_id: string
  window_start: string
  window_end: string | null
  cut_off_time: string | null
  is_available: boolean
  selected: boolean
}

export interface OIDCStatus {
  enabled: boolean
  authenticated: boolean
  provider_name: string
  user_email: string | null
  user_name: string | null
}

export interface DeliveryItem {
  id: number
  picnic_id: string
  display_name: string
  quantity: number
  price_cents: number
  unit_quantity: string | null
  bucket: string | null
  nova_group: number | null
  ignored: boolean
  is_food: boolean
  protein_g_per_100g: number | null
  kcal_per_100g: number | null
  image_url: string | null
}

export interface Delivery {
  delivery_id: string
  status: string
  delivery_time: string | null
  iso_week: string
  total_price_cents: number
  item_count: number
  score: number | null
  protein_per_1000_kcal: number | null
  fresh_share_pct: number | null
  nova_1_2_share_pct: number | null
  snack_share_pct: number | null
  items: DeliveryItem[]
  metrics: BasketScoreResult | null
}

export interface CartItem {
  picnic_id: string
  name: string
  quantity: number
  price_cents: number
  unit_quantity: string | null
  bucket: string
  nova_group: number | null
  ignored: boolean
  is_food: boolean
  protein_g_per_100g: number | null
  kcal_per_100g: number | null
  image_url: string | null
}

export interface RestockSuggestion {
  picnic_id: string
  name: string
  unit_quantity: string | null
  bucket: string
  image_url: string
  hits_in_recent_deliveries: number
  recent_deliveries_checked: number
}

export interface Cart {
  fetched_at: string | null
  total_price_cents: number
  item_count: number
  next_slot_start: string | null
  next_slot_end: string | null
  next_slot_cutoff: string | null
  delivery_slots: DeliverySlot[]
  items: CartItem[]
  metrics: BasketScoreResult
  delta_vs_avg: number | null
  avg_8_weeks: number | null
  is_personal_best: boolean
  quick_wins: CartQuickWin[]
  remove_wins: CartRemoveWin[]
  restock_suggestions: RestockSuggestion[]
}

export interface Product {
  picnic_id: string
  name: string
  unit_quantity: string | null
  parsed_weight_g: number | null
  picnic_category: string | null
  image_id: string | null
  image_url: string | null
  gtin: string | null
  is_food: boolean
  bucket: BucketType
  kcal_per_100g: number | null
  protein_g_per_100g: number | null
  carbs_g_per_100g: number | null
  sugar_g_per_100g: number | null
  fat_g_per_100g: number | null
  fiber_g_per_100g: number | null
  nova_group: number | null
  nutriscore_grade: string | null
  enrichment_source: string
  enrichment_confidence: number | null
  enriched_at: string | null
  ignored: boolean
  ignored_reason: string | null
  manual_override: boolean
  purchase_count: number
  last_purchased_at: string | null
}

export interface SyncRun {
  id: number
  source: string
  started_at: string
  finished_at: string | null
  status: string
  summary: string | null
  error: string | null
}

export interface SettingsStatus {
  app_data_dir: string
  demo_mode: boolean
  picnic_status: string
  picnic_country_code: string
  picnic_has_token: boolean
  picnic_username_masked: string
  picnic_2fa_pending: boolean
  mealie_configured: boolean
  mealie_url: string
  mealie_token_masked: string
  llm_configured: boolean
  llm_base_url: string
  llm_model: string
  llm_use_responses_api: boolean
  llm_api_key_masked: string
  api_key_enabled: boolean
  api_key_masked: string
  sync_interval_minutes: number
  scoring_targets: ScoringTargets
  oidc_enabled: boolean
  oidc_issuer_url: string
  oidc_client_id: string
  oidc_has_secret: boolean
  oidc_allowed_emails: string
  oidc_provider_name: string
  recent_sync_runs: SyncRun[]
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  })
  if (!res.ok) {
    let message = `HTTP ${res.status}`
    try {
      const errBody = await res.json()
      if (res.status === 401 && errBody?.oidc_required && typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('sfp:oidc-required'))
      }
      if (errBody?.detail) {
        message = typeof errBody.detail === 'string' ? errBody.detail : JSON.stringify(errBody.detail)
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(message)
  }
  return res.json() as Promise<T>
}

export type StatsRange = '30d' | '90d' | '1y' | 'all'

export interface StatsSummary {
  delivery_count: number
  total_spend_cents: number
  avg_spend_per_delivery_cents: number
  avg_spend_per_week_cents: number
  total_item_units: number
  unique_products: number
  total_food_weight_kg: number
  avg_score: number | null
  healthy_spend_share_pct: number
  snack_spend_share_pct: number
  food_spend_cents: number
  non_food_spend_cents: number
  repeat_purchase_share_pct: number
}

export interface BucketSpendPoint {
  bucket: string
  spend_cents: number
  share_pct: number
  weight_kg: number
  unit_count: number
}

export interface PeriodSpendScorePoint {
  period_key: string
  label: string
  spend_cents: number
  delivery_count: number
  avg_score: number | null
}

export interface ProductPricePoint {
  date: string
  unit_price_cents: number
}

export interface ProductStatItem {
  picnic_id: string
  name: string
  bucket: string
  unit_quantity: string | null
  image_url: string
  total_spend_cents: number
  total_units: number
  delivery_hits: number
  total_weight_kg: number
  avg_unit_price_cents: number
  latest_unit_price_cents: number
  price_change_pct: number | null
  price_history: ProductPricePoint[]
}

export interface PriceChangeItem {
  picnic_id: string
  name: string
  bucket: string
  image_url: string
  first_price_cents: number
  latest_price_cents: number
  delta_cents: number
  delta_pct: number
  first_date: string
  latest_date: string
  price_history: ProductPricePoint[]
}

export interface ProteinValueItem {
  picnic_id: string
  name: string
  bucket: string
  image_url: string
  protein_g_per_euro: number
  protein_g_per_unit: number
  avg_unit_price_cents: number
  total_units: number
}

export interface WeekdayCount {
  day: string
  count: number
}

export interface ShoppingHabits {
  avg_days_between_deliveries: number | null
  favorite_weekday: string | null
  weekday_distribution: WeekdayCount[]
  largest_delivery_cents: number
  smallest_delivery_cents: number
  heaviest_product_name: string | null
  heaviest_product_kg: number
  most_bought_product_name: string | null
  most_bought_product_units: number
}

export interface StatsResponse {
  range: StatsRange
  summary: StatsSummary
  buckets: BucketSpendPoint[]
  periods: PeriodSpendScorePoint[]
  products: ProductStatItem[]
  price_changes: PriceChangeItem[]
  protein_value_leaders: ProteinValueItem[]
  habits: ShoppingHabits
}

export const api = {
  getDashboard: () => request<DashboardResponse>('/api/v1/dashboard'),
  getDeliveries: () => request<Delivery[]>('/api/v1/deliveries'),
  getStats: (range: StatsRange = '90d') =>
    request<StatsResponse>(`/api/v1/stats?range=${encodeURIComponent(range)}`),
  getCart: () => request<Cart>('/api/v1/cart'),
  refreshCart: () => request<Cart>('/api/v1/cart/refresh', { method: 'POST' }),
  addToCart: (product_id: string, count = 1) =>
    request<Cart>('/api/v1/cart/add', {
      method: 'POST',
      body: JSON.stringify({ product_id, count }),
    }),
  removeFromCart: (product_id: string, count = 1) =>
    request<Cart>('/api/v1/cart/remove', {
      method: 'POST',
      body: JSON.stringify({ product_id, count }),
    }),
  getOIDCStatus: () => request<OIDCStatus>('/api/auth/oidc/status'),
  logoutOIDC: () => request<{ status: string }>('/api/auth/oidc/logout', { method: 'POST' }),
  saveOIDCSettings: (payload: {
    enabled: boolean
    issuer_url: string
    client_id: string
    client_secret?: string
    clear_client_secret?: boolean
    allowed_emails: string
    provider_name: string
  }) =>
    request<{ status: string; message: string }>('/api/v1/settings/oidc', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  testOIDC: () =>
    request<{ status: string; issuer?: string }>('/api/v1/settings/oidc/test', {
      method: 'POST',
    }),
  getStaples: (filter: 'all' | 'high_protein' | 'fresh' | 'favorites' = 'all', q = '') =>
    request<Product[]>(
      `/api/v1/staples?filter=${encodeURIComponent(filter)}&q=${encodeURIComponent(q)}`,
    ),
  searchPicnic: (q: string) =>
    request<PicnicSearchItem[]>(`/api/v1/picnic/search?q=${encodeURIComponent(q)}`),
  getProducts: (params: { q?: string; bucket?: string; ignored?: string } = {}) => {
    const sp = new URLSearchParams()
    if (params.q) sp.set('q', params.q)
    if (params.bucket && params.bucket !== 'all') sp.set('bucket', params.bucket)
    if (params.ignored && params.ignored !== 'all') sp.set('ignored', params.ignored)
    const qs = sp.toString()
    return request<Product[]>(`/api/v1/products${qs ? `?${qs}` : ''}`)
  },
  updateProduct: (
    picnicId: string,
    patch: {
      ignored?: boolean
      ignored_reason?: string | null
      bucket?: BucketType
      nova_group?: number
      is_food?: boolean
      parsed_weight_g?: number
      kcal_per_100g?: number
      protein_g_per_100g?: number
      sugar_g_per_100g?: number
    },
  ) =>
    request<Product>(`/api/v1/products/${encodeURIComponent(picnicId)}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),
  reEnrichProduct: (picnicId: string) =>
    request<Product>(`/api/v1/products/${encodeURIComponent(picnicId)}/re-enrich`, {
      method: 'POST',
    }),
  enrichProductsNow: () =>
    request<{
      status: string
      processed: number
      rule_non_food: number
      openfoodfacts: number
      llm: number
      remaining_pending: number
    }>('/api/v1/products/enrich', { method: 'POST' }),
  getMealieWeek: (isoWeek: string) =>
    request<MealiePlanEntry[]>(`/api/v1/mealie/week?iso_week=${encodeURIComponent(isoWeek)}`),
  getSettings: () => request<SettingsStatus>('/api/v1/settings'),
  saveAppSettings: (payload: {
    demo_mode?: boolean
    sync_interval_minutes?: number
    api_key?: string
    clear_api_key?: boolean
    scoring_targets?: ScoringTargets
  }) =>
    request<{ status: string; message: string }>('/api/v1/settings/app', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  clearDemoData: () =>
    request<{ status: string; message: string }>('/api/v1/settings/demo/clear', {
      method: 'POST',
    }),
  picnicLogin: (payload: { country_code: 'DE' | 'NL'; username: string; password: string }) =>
    request<{ status: string; message: string; channels?: string[] }>('/api/v1/auth/picnic/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  picnic2FAGenerate: (channel: 'SMS' | 'EMAIL') =>
    request<{ status: string; message: string }>('/api/v1/auth/picnic/2fa/generate', {
      method: 'POST',
      body: JSON.stringify({ channel }),
    }),
  picnic2FAVerify: (code: string) =>
    request<{ status: string; message: string }>('/api/v1/auth/picnic/2fa/verify', {
      method: 'POST',
      body: JSON.stringify({ code }),
    }),
  picnicDisconnect: () =>
    request<{ status: string; message: string }>('/api/v1/auth/picnic/disconnect', {
      method: 'POST',
    }),
  saveMealieSettings: (payload: { mealie_url: string; mealie_api_token?: string }) =>
    request<{ status: string; message: string }>('/api/v1/settings/mealie', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  testMealie: () =>
    request<{ status: string; username?: string }>('/api/v1/settings/mealie/test', {
      method: 'POST',
    }),
  saveLLMSettings: (payload: {
    llm_base_url: string
    llm_api_key?: string
    llm_model: string
    llm_use_responses_api: boolean
  }) =>
    request<{ status: string; message: string }>('/api/v1/settings/llm', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  testLLM: () =>
    request<{ status: string; model?: string; sample_bucket?: string }>('/api/v1/settings/llm/test', {
      method: 'POST',
    }),
  triggerSync: () =>
    request<{ status: string; results: Record<string, unknown> }>('/api/v1/sync', {
      method: 'POST',
    }),
  getDealsOverview: () => request<DealsOverviewResponse>('/api/v1/deals/overview'),
  getDealsOffers: (params?: {
    chain?: string
    q?: string
    only_matched?: boolean
    only_healthy?: boolean
    hide_app_only?: boolean
    limit?: number
  }) => {
    const qs = new URLSearchParams()
    if (params?.chain && params.chain !== 'all') qs.set('chain', params.chain)
    if (params?.q) qs.set('q', params.q)
    if (params?.only_matched) qs.set('only_matched', 'true')
    if (params?.only_healthy) qs.set('only_healthy', 'true')
    if (params?.hide_app_only) qs.set('hide_app_only', 'true')
    if (params?.limit) qs.set('limit', String(params.limit))
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<BrochureOfferItem[]>(`/api/v1/deals/offers${suffix}`)
  },
  saveDealsLocation: (payload: {
    postal_code: string
    street?: string
    city?: string
    radius_km?: number
    sync_brochures?: boolean
  }) =>
    request<DealsOverviewResponse>('/api/v1/deals/location', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  syncDeals: () =>
    request<DealsOverviewResponse>('/api/v1/deals/sync', {
      method: 'POST',
    }),
  updateDealsSettings: (payload: {
    radius_km?: number
    transport_mode?: TransportMode
    fuel_consumption?: number
    fuel_price_eur?: number
    wear_eur_per_km?: number
    hourly_time_value_eur?: number
    default_shop_minutes?: number
    minutes_per_item?: number
    include_app_prices?: boolean
    use_cart_boost?: boolean
  }) =>
    request<DealsOverviewResponse>('/api/v1/deals/settings', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  patchDealsStore: (
    storeId: number,
    payload: { enabled?: boolean; estimated_shop_minutes?: number },
  ) =>
    request<DealsOverviewResponse>(`/api/v1/deals/stores/${storeId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  dismissOfferMatch: (matchId: number) =>
    request<DealsOverviewResponse>(`/api/v1/deals/matches/${matchId}/dismiss`, {
      method: 'PATCH',
    }),
  importDeals: (raw_text: string) =>
    request<DealsOverviewResponse>('/api/v1/deals/import', {
      method: 'POST',
      body: JSON.stringify({ raw_text }),
    }),
}

export type TransportMode = 'car' | 'ev' | 'bike' | 'walk'

export interface DealsConfig {
  configured: boolean
  postal_code: string
  street: string
  city: string
  lat: number | null
  lon: number | null
  radius_km: number
  transport_mode: TransportMode
  fuel_consumption: number
  fuel_price_eur: number
  wear_eur_per_km: number
  hourly_time_value_eur: number
  default_shop_minutes: number
  minutes_per_item: number
  include_app_prices: boolean
  use_cart_boost: boolean
  last_sync_at: string | null
}

export interface ProviderDiagnostic {
  provider_name: string
  status: string
  message: string
  brochure_count: number
  offer_count: number
  fetched_at: string | null
}

export interface MatchedOffer {
  match_id: number
  offer_id: number
  chain: string
  chain_label: string
  offer_title: string
  brand: string | null
  description: string | null
  category: string | null
  price_cents: number
  regular_price_cents: number | null
  unit_price_text: string | null
  requires_app: boolean
  app_condition: string | null
  valid_from: string | null
  valid_until: string | null
  image_url: string | null
  brochure_url: string | null
  page_number: number | null
  picnic_id: string
  picnic_name: string
  picnic_bucket: string
  picnic_unit_quantity: string | null
  picnic_purchase_count: number
  picnic_ref_price_cents: number
  estimated_savings_cents: number
  weighted_savings_cents: number
  savings_pct: number
  habit_weight: number
  in_live_cart: boolean
  match_type: string
  match_source: string
  confidence: number
  reason: string
}

export interface RankedSupermarket {
  supermarket_id: number
  chain: string
  chain_label: string
  name: string
  address: string | null
  distance_km: number
  round_trip_km: number
  drive_minutes_one_way: number
  drive_minutes_round_trip: number
  distance_source: string
  estimated_shop_minutes: number
  in_store_minutes: number
  total_duration_minutes: number
  enabled: boolean
  brochure_count: number
  total_offer_count: number
  matched_product_count: number
  cart_match_count: number
  healthy_match_count: number
  gross_savings_cents: number
  max_gross_savings_cents: number
  fuel_cost_cents: number
  time_cost_cents: number
  net_benefit_cents: number
  recommendation_score: number
  verdict: string
  brochure_url: string | null
  top_matches: MatchedOffer[]
}

export interface PicnicBaseline {
  distance_km: number
  fuel_cost_cents: number
  total_duration_minutes: number
  time_cost_cents: number
  net_benefit_cents: number
  summary: string
}

export interface BrochureItem {
  id: number
  chain: string
  chain_label: string
  title: string
  valid_from: string | null
  valid_until: string | null
  source_provider: string
  viewer_url: string | null
  cover_image_url: string | null
  offer_count: number
  matched_offer_count: number
  fetched_at: string
}

export interface BrochureOfferItem {
  id: number
  brochure_id: number
  chain: string
  chain_label: string
  title: string
  brand: string | null
  description: string | null
  category: string | null
  price_cents: number
  regular_price_cents: number | null
  unit_price_text: string | null
  requires_app: boolean
  app_condition: string | null
  valid_from: string | null
  valid_until: string | null
  image_url: string | null
  brochure_url: string | null
  page_number: number | null
  matched_picnic_id: string | null
  matched_picnic_name: string | null
  matched_picnic_bucket: string | null
  estimated_savings_cents: number | null
  savings_pct: number | null
  in_live_cart: boolean
}

export interface DealsOverviewResponse {
  demo_mode: boolean
  config: DealsConfig
  recommended_choice: 'supermarket' | 'picnic' | 'unconfigured'
  recommended_supermarket: RankedSupermarket | null
  recommendation_headline: string
  recommendation_detail: string
  picnic_baseline: PicnicBaseline
  supermarkets: RankedSupermarket[]
  brochures: BrochureItem[]
  top_deals: MatchedOffer[]
  providers: ProviderDiagnostic[]
  total_brochures: number
  total_offers: number
  total_matches: number
}

export function formatEuro(cents: number): string {
  return (cents / 100).toLocaleString('de-DE', {
    style: 'currency',
    currency: 'EUR',
  })
}

export function formatShortDate(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString('de-DE', {
    weekday: 'short',
    day: '2-digit',
    month: '2-digit',
  })
}

function formatHHMM(d: Date): string {
  return d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' })
}

export function formatSlotWindow(startIso: string | null, endIso?: string | null): string {
  if (!startIso) return '—'
  const start = new Date(startIso)
  if (Number.isNaN(start.getTime())) return '—'
  const dayPart = start.toLocaleDateString('de-DE', {
    weekday: 'short',
    day: '2-digit',
    month: '2-digit',
  })
  const startTime = formatHHMM(start)
  if (endIso) {
    const end = new Date(endIso)
    if (!Number.isNaN(end.getTime())) {
      return `${dayPart} · ${startTime}–${formatHHMM(end)}`
    }
  }
  return `${dayPart} · ab ${startTime}`
}

export function formatSlotChip(startIso: string, endIso?: string | null): {
  day: string
  time: string
} {
  const start = new Date(startIso)
  if (Number.isNaN(start.getTime())) return { day: '—', time: '' }
  const day = start.toLocaleDateString('de-DE', {
    weekday: 'short',
    day: '2-digit',
    month: '2-digit',
  })
  const startH = formatHHMM(start)
  if (endIso) {
    const end = new Date(endIso)
    if (!Number.isNaN(end.getTime())) {
      return { day, time: `${startH}–${formatHHMM(end)}` }
    }
  }
  return { day, time: startH }
}

export function formatSlotCutoff(cutoffIso: string | null | undefined): string | null {
  if (!cutoffIso) return null
  const d = new Date(cutoffIso)
  if (Number.isNaN(d.getTime())) return null
  const day = d.toLocaleDateString('de-DE', { weekday: 'short' })
  return `Schluss ${day} ${formatHHMM(d)}`
}
