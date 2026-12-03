import {
  Bike,
  BookOpen,
  Car,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  ExternalLink,
  Footprints,
  Fuel,
  MapPin,
  RefreshCw,
  Search,
  ShoppingBag,
  SlidersHorizontal,
  Sparkles,
  Store,
  Tag,
  Truck,
  Upload,
  X,
  Zap,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import {
  api,
  formatEuro,
  type BrochureOfferItem,
  type DealsOverviewResponse,
  type RankedSupermarket,
  type TransportMode,
} from '../api/client'
import { BucketBadge } from './BucketBadge'

type DealsSection = 'ranking' | 'brochures' | 'offers'

const TRANSPORT_OPTIONS: {
  key: TransportMode
  label: string
  icon: typeof Car
}[] = [
  { key: 'car', label: 'Auto', icon: Car },
  { key: 'ev', label: 'E-Auto', icon: Zap },
  { key: 'bike', label: 'Fahrrad', icon: Bike },
  { key: 'walk', label: 'Zu Fuß', icon: Footprints },
]

function formatSignedEuro(cents: number): string {
  if (cents > 0) return `+${formatEuro(cents)}`
  return formatEuro(cents)
}

function formatDateDE(iso: string | null): string {
  if (!iso) return ''
  const parts = iso.split('-')
  if (parts.length !== 3) return iso
  return `${parts[2]}.${parts[1]}.`
}

export function DealsView() {
  const [data, setData] = useState<DealsOverviewResponse | null>(null)
  const [section, setSection] = useState<DealsSection>('ranking')
  const [loading, setLoading] = useState(true)
  const [syncing, setSyncing] = useState(false)
  const [savingLocation, setSavingLocation] = useState(false)
  const [savingWeights, setSavingWeights] = useState(false)
  const [locationOpen, setLocationOpen] = useState(false)
  const [weightsOpen, setWeightsOpen] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const [expandedStoreId, setExpandedStoreId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)

  // Location form (PLZ + optional Straße)
  const [plz, setPlz] = useState('')
  const [street, setStreet] = useState('')
  const [radiusKm, setRadiusKm] = useState(8)

  // Weighting drafts (live sliders)
  const [timeValue, setTimeValue] = useState(15)
  const [fuelConsumption, setFuelConsumption] = useState(7.0)
  const [fuelPrice, setFuelPrice] = useState(1.75)
  const [wearPerKm, setWearPerKm] = useState(0.0)
  const [minutesPerItem, setMinutesPerItem] = useState(1.0)

  // Import text
  const [importText, setImportText] = useState('')
  const [importing, setImporting] = useState(false)

  // Offers explorer filters
  const [offersList, setOffersList] = useState<BrochureOfferItem[]>([])
  const [offersLoading, setOffersLoading] = useState(false)
  const [offerQuery, setOfferQuery] = useState('')
  const [offerChain, setOfferChain] = useState('all')
  const [onlyMatched, setOnlyMatched] = useState(false)
  const [onlyHealthy, setOnlyHealthy] = useState(false)
  const [hideAppOnly, setHideAppOnly] = useState(false)

  const showToast = (msg: string) => {
    setToast(msg)
    setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 3200)
  }

  const syncDraftsFromData = (res: DealsOverviewResponse) => {
    setPlz(res.config.postal_code || '')
    setStreet(res.config.street || '')
    setRadiusKm(res.config.radius_km || 8)
    setTimeValue(res.config.hourly_time_value_eur)
    setFuelConsumption(res.config.fuel_consumption)
    setFuelPrice(res.config.fuel_price_eur)
    setWearPerKm(res.config.wear_eur_per_km)
    setMinutesPerItem(res.config.minutes_per_item)
    if (!res.config.configured) {
      setLocationOpen(true)
    }
    if (res.supermarkets.length > 0 && expandedStoreId === null) {
      setExpandedStoreId(res.supermarkets[0].supermarket_id)
    }
  }

  const loadOverview = async () => {
    try {
      setError(null)
      const res = await api.getDealsOverview()
      setData(res)
      syncDraftsFromData(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Angebote konnten nicht geladen werden')
    } finally {
      setLoading(false)
    }
  }

  const loadOffers = async () => {
    setOffersLoading(true)
    try {
      const items = await api.getDealsOffers({
        chain: offerChain,
        q: offerQuery,
        only_matched: onlyMatched,
        only_healthy: onlyHealthy,
        hide_app_only: hideAppOnly,
      })
      setOffersList(items)
    } catch {
      // handled softly
    } finally {
      setOffersLoading(false)
    }
  }

  useEffect(() => {
    void loadOverview()
  }, [])

  useEffect(() => {
    if (section !== 'offers') return
    const timer = setTimeout(() => {
      void loadOffers()
    }, 150)
    return () => clearTimeout(timer)
  }, [section, offerQuery, offerChain, onlyMatched, onlyHealthy, hideAppOnly, data?.total_offers, data?.total_matches])

  const openChainOffers = (chain: string) => {
    setOfferChain(chain)
    setOfferQuery('')
    setOnlyMatched(false)
    setOnlyHealthy(false)
    setSection('offers')
  }

  const handleSaveLocation = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!plz.trim()) return
    setSavingLocation(true)
    setError(null)
    try {
      const res = await api.saveDealsLocation({
        postal_code: plz.trim(),
        street: street.trim(),
        radius_km: radiusKm,
        sync_brochures: true,
      })
      setData(res)
      syncDraftsFromData(res)
      setLocationOpen(false)
      showToast(
        `${res.supermarkets.length} Märkte · ${res.total_brochures} Prospekte · ${res.total_offers} Angebote für PLZ ${res.config.postal_code} geladen`,
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Standort konnte nicht gespeichert werden')
    } finally {
      setSavingLocation(false)
    }
  }

  const handleSyncBrochures = async () => {
    setSyncing(true)
    setError(null)
    try {
      const res = await api.syncDeals()
      setData(res)
      syncDraftsFromData(res)
      showToast(`${res.total_brochures} Prospekte & ${res.total_matches} Treffer aktualisiert`)
      if (section === 'offers') void loadOffers()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Prospekt-Sync fehlgeschlagen')
    } finally {
      setSyncing(false)
    }
  }

  const patchWeights = async (patch: Parameters<typeof api.updateDealsSettings>[0]) => {
    setSavingWeights(true)
    try {
      const res = await api.updateDealsSettings(patch)
      setData(res)
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Gewichtung konnte nicht gespeichert werden')
    } finally {
      setSavingWeights(false)
    }
  }

  const handleApplyNumericWeights = async () => {
    await patchWeights({
      hourly_time_value_eur: timeValue,
      fuel_consumption: fuelConsumption,
      fuel_price_eur: fuelPrice,
      wear_eur_per_km: wearPerKm,
      minutes_per_item: minutesPerItem,
    })
    showToast('Gewichtung neu berechnet')
  }

  const handleToggleStore = async (store: RankedSupermarket) => {
    try {
      const res = await api.patchDealsStore(store.supermarket_id, { enabled: !store.enabled })
      setData(res)
      showToast(store.enabled ? `${store.name} ausgeblendet` : `${store.name} wieder aktiviert`)
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Änderung fehlgeschlagen')
    }
  }

  const handleUpdateShopMinutes = async (store: RankedSupermarket, minutes: number) => {
    const clamped = Math.max(5, Math.min(90, minutes))
    try {
      const res = await api.patchDealsStore(store.supermarket_id, {
        estimated_shop_minutes: clamped,
      })
      setData(res)
    } catch {
      // ignore minor debounce glitches
    }
  }

  const handleDismissMatch = async (matchId: number, title: string) => {
    try {
      const res = await api.dismissOfferMatch(matchId)
      setData(res)
      showToast(`„${title}“ als unpassend ausgeblendet`)
      if (section === 'offers') void loadOffers()
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Konnte nicht ausgeblendet werden')
    }
  }

  const handleImportOffers = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!importText.trim()) return
    setImporting(true)
    try {
      const res = await api.importDeals(importText)
      setData(res)
      setImportText('')
      setImportOpen(false)
      showToast(`Angebote importiert · jetzt ${res.total_matches} Treffer`)
      if (section === 'offers') void loadOffers()
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Import fehlgeschlagen')
    } finally {
      setImporting(false)
    }
  }

  if (loading) {
    return (
      <div className="space-y-3 animate-pulse">
        <div className="h-36 rounded-2xl bg-white border border-[#E5E4DF]" />
        <div className="h-52 rounded-2xl bg-white border border-[#E5E4DF]" />
      </div>
    )
  }

  const cfg = data?.config
  const best = data?.recommended_supermarket
  const hasLocation = Boolean(cfg?.configured)

  return (
    <div className="space-y-4">
      {toast && (
        <div className="fixed bottom-20 md:bottom-6 right-4 z-50 bg-[#18181B] text-white text-xs font-medium px-4 py-2.5 rounded-xl shadow-lg">
          {toast}
        </div>
      )}

      {error && (
        <div className="bg-[#D97706]/10 border border-[#D97706]/30 text-[#92400E] rounded-2xl px-4 py-3 text-xs flex items-center justify-between gap-2">
          <span>{error}</span>
          <button
            type="button"
            onClick={() => setError(null)}
            className="text-[#92400E] hover:opacity-70 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Location Summary & Action Strip */}
      <section className="bg-white border border-[#E5E4DF] rounded-2xl p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-9 h-9 rounded-xl bg-[#2E7D5B]/10 text-[#2E7D5B] flex items-center justify-center shrink-0">
              <MapPin className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <div className="text-sm font-semibold text-[#18181B] flex items-center gap-2 flex-wrap">
                {hasLocation ? (
                  <span>
                    {cfg?.postal_code} {cfg?.city || ''}
                    {cfg?.street ? ` · ${cfg.street}` : ''}
                  </span>
                ) : (
                  <span>Standort noch nicht hinterlegt</span>
                )}
                {hasLocation && (
                  <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-[#FAF9F6] border border-[#E5E4DF] text-zinc-600">
                    Umkreis {cfg?.radius_km} km
                  </span>
                )}
              </div>
              <p className="text-xs text-zinc-500">
                {hasLocation
                  ? `${data?.supermarkets.filter((s) => s.enabled).length ?? 0} Märkte · ${data?.total_brochures ?? 0} Prospekte · ${data?.total_offers ?? 0} Angebote · ${data?.total_matches ?? 0} Treffer zu deinem Kaufverhalten`
                  : 'PLZ & optional Straße reichen – deine Straße bleibt verschlüsselt auf deinem Server.'}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5 flex-wrap">
            <button
              type="button"
              onClick={() => setLocationOpen((o) => !o)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-[#E5E4DF] bg-[#FAF9F6] hover:bg-zinc-100 text-xs font-medium text-[#18181B] transition cursor-pointer"
            >
              <MapPin className="w-3.5 h-3.5 text-[#2E7D5B]" />
              {hasLocation ? 'Adresse' : 'Standort eingeben'}
            </button>
            <button
              type="button"
              onClick={() => setWeightsOpen((o) => !o)}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border text-xs font-medium transition cursor-pointer ${
                weightsOpen
                  ? 'bg-[#18181B] text-white border-[#18181B]'
                  : 'border-[#E5E4DF] bg-[#FAF9F6] hover:bg-zinc-100 text-[#18181B]'
              }`}
            >
              <SlidersHorizontal className="w-3.5 h-3.5" />
              Gewichtung
            </button>
            {hasLocation && (
              <button
                type="button"
                disabled={syncing}
                onClick={handleSyncBrochures}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#2E7D5B] hover:bg-[#256649] text-white text-xs font-medium transition cursor-pointer disabled:opacity-50"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
                {syncing ? 'Suche…' : 'Prospekte suchen'}
              </button>
            )}
          </div>
        </div>

        {/* Location Setup Form */}
        {locationOpen && (
          <form
            onSubmit={handleSaveLocation}
            className="pt-3 border-t border-[#ECEBE6] grid grid-cols-1 sm:grid-cols-12 gap-2.5 items-end"
          >
            <div className="sm:col-span-3">
              <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                Postleitzahl *
              </label>
              <input
                type="text"
                required
                placeholder="z. B. 50667"
                value={plz}
                onChange={(e) => setPlz(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-[#E5E4DF] bg-[#FAF9F6] text-sm focus:outline-none focus:border-[#2E7D5B]"
              />
            </div>
            <div className="sm:col-span-5">
              <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                Straße <span className="text-zinc-400">(optional, ohne Hausnummer)</span>
              </label>
              <input
                type="text"
                placeholder="z. B. Hauptstraße"
                value={street}
                onChange={(e) => setStreet(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-[#E5E4DF] bg-[#FAF9F6] text-sm focus:outline-none focus:border-[#2E7D5B]"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                Umkreis: {radiusKm} km
              </label>
              <input
                type="range"
                min={1}
                max={25}
                step={1}
                value={radiusKm}
                onChange={(e) => setRadiusKm(Number(e.target.value))}
                className="w-full accent-[#2E7D5B]"
              />
            </div>
            <div className="sm:col-span-2">
              <button
                type="submit"
                disabled={savingLocation || !plz.trim()}
                className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-[#18181B] hover:bg-zinc-800 text-white text-xs font-medium cursor-pointer disabled:opacity-50"
              >
                <Check className="w-3.5 h-3.5" />
                {savingLocation ? 'Lädt…' : 'Speichern'}
              </button>
            </div>
          </form>
        )}

        {/* Weighting & Cost Controls */}
        {weightsOpen && cfg && (
          <div className="pt-3 border-t border-[#ECEBE6] space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 flex-wrap">
                {TRANSPORT_OPTIONS.map((opt) => {
                  const Icon = opt.icon
                  const active = cfg.transport_mode === opt.key
                  return (
                    <button
                      key={opt.key}
                      type="button"
                      disabled={savingWeights}
                      onClick={() => {
                        const preset: Parameters<typeof api.updateDealsSettings>[0] = {
                          transport_mode: opt.key,
                        }
                        if (opt.key === 'ev' && fuelPrice > 1.0) {
                          preset.fuel_consumption = 18.0
                          preset.fuel_price_eur = 0.35
                          setFuelConsumption(18.0)
                          setFuelPrice(0.35)
                        } else if (opt.key === 'car' && fuelPrice < 0.8) {
                          preset.fuel_consumption = 7.0
                          preset.fuel_price_eur = 1.75
                          setFuelConsumption(7.0)
                          setFuelPrice(1.75)
                        }
                        void patchWeights(preset)
                      }}
                      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border transition cursor-pointer ${
                        active
                          ? 'bg-[#2E7D5B] text-white border-[#2E7D5B]'
                          : 'bg-[#FAF9F6] text-zinc-700 border-[#E5E4DF] hover:bg-zinc-100'
                      }`}
                    >
                      <Icon className="w-3.5 h-3.5" />
                      {opt.label}
                    </button>
                  )
                })}
              </div>

              <div className="flex items-center gap-3 flex-wrap text-xs">
                <label className="inline-flex items-center gap-1.5 cursor-pointer text-zinc-700">
                  <input
                    type="checkbox"
                    checked={cfg.include_app_prices}
                    onChange={(e) => void patchWeights({ include_app_prices: e.target.checked })}
                    className="accent-[#2E7D5B] rounded"
                  />
                  App-Preise (Lidl Plus etc.)
                </label>
                <label className="inline-flex items-center gap-1.5 cursor-pointer text-zinc-700">
                  <input
                    type="checkbox"
                    checked={cfg.use_cart_boost}
                    onChange={(e) => void patchWeights({ use_cart_boost: e.target.checked })}
                    className="accent-[#2E7D5B] rounded"
                  />
                  Warenkorb höher gewichten
                </label>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 bg-[#FAF9F6] border border-[#ECEBE6] rounded-xl p-3">
              <div>
                <div className="flex justify-between text-[11px] font-medium text-zinc-700 mb-1">
                  <span>Suchradius</span>
                  <span className="tabular-nums font-semibold">{radiusKm} km</span>
                </div>
                <input
                  type="range"
                  min={1}
                  max={25}
                  step={1}
                  value={radiusKm}
                  onChange={(e) => setRadiusKm(Number(e.target.value))}
                  onMouseUp={() => void patchWeights({ radius_km: radiusKm })}
                  onTouchEnd={() => void patchWeights({ radius_km: radiusKm })}
                  className="w-full accent-[#2E7D5B]"
                />
                <div className="text-[10px] text-zinc-400">Verkleinert/erweitert Märkte direkt</div>
              </div>

              <div>
                <div className="flex justify-between text-[11px] font-medium text-zinc-700 mb-1">
                  <span>Zeitwert (Einkaufsdauer)</span>
                  <span className="tabular-nums font-semibold">{timeValue.toFixed(0)} €/h</span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={50}
                  step={1}
                  value={timeValue}
                  onChange={(e) => setTimeValue(Number(e.target.value))}
                  onMouseUp={() => void handleApplyNumericWeights()}
                  onTouchEnd={() => void handleApplyNumericWeights()}
                  className="w-full accent-[#2E7D5B]"
                />
                <div className="text-[10px] text-zinc-400">0 € = Zeit egal · 15–25 € = realistisch</div>
              </div>

              {(cfg.transport_mode === 'car' || cfg.transport_mode === 'ev') && (
                <>
                  <div>
                    <div className="flex justify-between text-[11px] font-medium text-zinc-700 mb-1">
                      <span>{cfg.transport_mode === 'ev' ? 'Verbrauch (kWh/100 km)' : 'Verbrauch (l/100 km)'}</span>
                      <span className="tabular-nums font-semibold">{fuelConsumption.toFixed(1)}</span>
                    </div>
                    <input
                      type="range"
                      min={cfg.transport_mode === 'ev' ? 10 : 3}
                      max={cfg.transport_mode === 'ev' ? 30 : 15}
                      step={0.5}
                      value={fuelConsumption}
                      onChange={(e) => setFuelConsumption(Number(e.target.value))}
                      onMouseUp={() => void handleApplyNumericWeights()}
                      onTouchEnd={() => void handleApplyNumericWeights()}
                      className="w-full accent-[#2E7D5B]"
                    />
                  </div>
                  <div>
                    <div className="flex justify-between text-[11px] font-medium text-zinc-700 mb-1">
                      <span>{cfg.transport_mode === 'ev' ? 'Strompreis (€/kWh)' : 'Spritpreis (€/l)'}</span>
                      <span className="tabular-nums font-semibold">{fuelPrice.toFixed(2)} €</span>
                    </div>
                    <input
                      type="range"
                      min={cfg.transport_mode === 'ev' ? 0.15 : 1.2}
                      max={cfg.transport_mode === 'ev' ? 0.8 : 2.6}
                      step={0.05}
                      value={fuelPrice}
                      onChange={(e) => setFuelPrice(Number(e.target.value))}
                      onMouseUp={() => void handleApplyNumericWeights()}
                      onTouchEnd={() => void handleApplyNumericWeights()}
                      className="w-full accent-[#2E7D5B]"
                    />
                  </div>
                </>
              )}

              <div>
                <div className="flex justify-between text-[11px] font-medium text-zinc-700 mb-1">
                  <span>Zeit je Artikel im Markt</span>
                  <span className="tabular-nums font-semibold">{minutesPerItem.toFixed(1)} Min.</span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={3}
                  step={0.5}
                  value={minutesPerItem}
                  onChange={(e) => setMinutesPerItem(Number(e.target.value))}
                  onMouseUp={() => void handleApplyNumericWeights()}
                  onTouchEnd={() => void handleApplyNumericWeights()}
                  className="w-full accent-[#2E7D5B]"
                />
                <div className="flex items-center justify-between mt-1">
                  <span className="text-[10px] text-zinc-400">
                    Verschleiß: {wearPerKm.toFixed(2)} €/km
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleApplyNumericWeights()}
                    className="text-[10px] font-semibold text-[#2E7D5B] hover:underline cursor-pointer"
                  >
                    Anwenden
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}
      </section>

      {/* Recommendation Hero Card */}
      {data && hasLocation && (
        <section
          className={`rounded-2xl border p-4 sm:p-5 space-y-3 ${
            data.recommended_choice === 'supermarket'
              ? 'bg-[#2E7D5B]/[0.06] border-[#2E7D5B]/30'
              : 'bg-white border-[#E5E4DF]'
          }`}
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1 min-w-0 flex-1">
              <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-[#2E7D5B]">
                {data.recommended_choice === 'supermarket' ? (
                  <>
                    <Sparkles className="w-3.5 h-3.5" />
                    Bester Supermarkt für dein Kaufverhalten
                  </>
                ) : (
                  <>
                    <Truck className="w-3.5 h-3.5" />
                    Wirtschaftlichkeits-Vergleich vs. Picnic
                  </>
                )}
              </div>
              <h3 className="text-base sm:text-lg font-semibold text-[#18181B]">
                {data.recommendation_headline}
              </h3>
              <p className="text-xs text-zinc-600 leading-relaxed">{data.recommendation_detail}</p>
            </div>

            {best && (
              <div className="shrink-0 bg-white border border-[#E5E4DF] rounded-2xl px-4 py-2.5 text-right">
                <div className="text-[10px] uppercase tracking-wide text-zinc-500 font-medium">
                  Netto vs. Picnic
                </div>
                <div
                  className={`text-xl font-bold tabular-nums ${
                    best.net_benefit_cents > 0 ? 'text-[#2E7D5B]' : 'text-zinc-700'
                  }`}
                >
                  {formatSignedEuro(best.net_benefit_cents)}
                </div>
                <div className="text-[10px] text-zinc-500 tabular-nums">
                  Score {best.recommendation_score}/100
                </div>
              </div>
            )}
          </div>

          {best && (
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1">
              <div className="bg-white/90 border border-[#E5E4DF] rounded-xl px-3 py-2">
                <div className="text-[10px] text-zinc-500">Erwartete Ersparnis</div>
                <div className="text-sm font-semibold text-[#2E7D5B] tabular-nums">
                  +{formatEuro(best.gross_savings_cents)}
                </div>
                <div className="text-[10px] text-zinc-400 tabular-nums">
                  max. {formatEuro(best.max_gross_savings_cents)} ({best.matched_product_count} Treffer)
                </div>
              </div>
              <div className="bg-white/90 border border-[#E5E4DF] rounded-xl px-3 py-2">
                <div className="text-[10px] text-zinc-500">Entfernung & Sprit</div>
                <div className="text-sm font-semibold text-[#18181B] tabular-nums">
                  −{formatEuro(best.fuel_cost_cents)}
                </div>
                <div className="text-[10px] text-zinc-400 tabular-nums">
                  {best.distance_km.toFixed(1)} km einfach ({best.round_trip_km.toFixed(1)} km gesamt)
                </div>
              </div>
              <div className="bg-white/90 border border-[#E5E4DF] rounded-xl px-3 py-2">
                <div className="text-[10px] text-zinc-500">Dauer & Zeitwert</div>
                <div className="text-sm font-semibold text-[#18181B] tabular-nums">
                  −{formatEuro(best.time_cost_cents)}
                </div>
                <div className="text-[10px] text-zinc-400 tabular-nums">
                  {Math.round(best.total_duration_minutes)} Min. ({Math.round(best.drive_minutes_round_trip)} Fahrt + {Math.round(best.in_store_minutes)} Markt)
                </div>
              </div>
              <div className="bg-white/90 border border-[#E5E4DF] rounded-xl px-3 py-2">
                <div className="text-[10px] text-zinc-500">Picnic Baseline</div>
                <div className="text-sm font-semibold text-[#18181B] tabular-nums">0,00 €</div>
                <div className="text-[10px] text-zinc-400 tabular-nums">
                  0 km · 0 € Sprit · ~{Math.round(data.picnic_baseline.total_duration_minutes)} Min. App
                </div>
              </div>
            </div>
          )}
        </section>
      )}

      {/* Inner Sub-Nav: Ranking | Prospekte | Alle Angebote */}
      {hasLocation && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex p-1 rounded-xl bg-white border border-[#E5E4DF] gap-1">
            {(
              [
                { key: 'ranking', label: `Supermärkte (${data?.supermarkets.length ?? 0})`, icon: Store },
                { key: 'brochures', label: `Prospekte (${data?.total_brochures ?? 0})`, icon: BookOpen },
                { key: 'offers', label: `Alle Angebote (${data?.total_offers ?? 0})`, icon: Tag },
              ] as const
            ).map((item) => {
              const Icon = item.icon
              const active = section === item.key
              return (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => setSection(item.key)}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition cursor-pointer ${
                    active ? 'bg-[#18181B] text-white' : 'text-zinc-600 hover:bg-[#FAF9F6]'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  {item.label}
                </button>
              )
            })}
          </div>

          <button
            type="button"
            onClick={() => setImportOpen((o) => !o)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-[#E5E4DF] bg-white hover:bg-[#FAF9F6] text-xs font-medium text-zinc-700 cursor-pointer"
          >
            <Upload className="w-3.5 h-3.5 text-[#2E7D5B]" />
            Angebote importieren
          </button>
        </div>
      )}

      {/* Manual Import Fallback Drawer */}
      {importOpen && (
        <form
          onSubmit={handleImportOffers}
          className="bg-white border border-[#E5E4DF] rounded-2xl p-4 space-y-2.5"
        >
          <div className="flex items-center justify-between">
            <div>
              <h4 className="text-sm font-semibold text-[#18181B]">
                Prospekt-Angebote manuell importieren (Text oder JSON)
              </h4>
              <p className="text-xs text-zinc-500">
                Eine Zeile pro Angebot:{' '}
                <code className="bg-[#FAF9F6] px-1.5 py-0.5 rounded">
                  Supermarkt | Produktname Gewicht | Preis | Streichpreis | Hinweis
                </code>
              </p>
            </div>
            <button
              type="button"
              onClick={() => setImportOpen(false)}
              className="text-zinc-400 hover:text-zinc-700 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          <textarea
            rows={4}
            value={importText}
            onChange={(e) => setImportText(e.target.value)}
            placeholder={
              'Lidl | Arla Skyr Natur 500 g | 1,19 € | 1,89 € | Lidl Plus\nREWE | Bio Brokkoli 500 g | 1,29 € | 2,29 €'
            }
            className="w-full px-3 py-2 rounded-xl border border-[#E5E4DF] bg-[#FAF9F6] text-xs font-mono focus:outline-none focus:border-[#2E7D5B]"
          />
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={importing || !importText.trim()}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#2E7D5B] hover:bg-[#256649] text-white text-xs font-medium cursor-pointer disabled:opacity-50"
            >
              <Upload className="w-3.5 h-3.5" />
              {importing ? 'Importiere…' : 'Importieren & abgleichen'}
            </button>
          </div>
        </form>
      )}

      {/* SECTION 1: Ranked Supermarkets */}
      {hasLocation && section === 'ranking' && data && (
        <div className="space-y-3">
          {data.supermarkets.map((store, idx) => {
            const expanded = expandedStoreId === store.supermarket_id
            const isPositive = store.net_benefit_cents > 0 && store.enabled
            return (
              <div
                key={store.supermarket_id}
                className={`bg-white border rounded-2xl overflow-hidden transition ${
                  !store.enabled
                    ? 'opacity-60 border-[#E5E4DF]'
                    : idx === 0 && isPositive
                      ? 'border-[#2E7D5B]/45'
                      : 'border-[#E5E4DF]'
                }`}
              >
                <div className="p-4 flex flex-wrap items-center justify-between gap-3">
                  <button
                    type="button"
                    onClick={() =>
                      setExpandedStoreId(expanded ? null : store.supermarket_id)
                    }
                    className="flex items-center gap-3 text-left min-w-0 flex-1 cursor-pointer"
                  >
                    <div
                      className={`w-9 h-9 rounded-xl flex items-center justify-center font-bold text-xs shrink-0 tabular-nums ${
                        idx === 0 && isPositive
                          ? 'bg-[#2E7D5B] text-white'
                          : 'bg-[#FAF9F6] border border-[#E5E4DF] text-zinc-700'
                      }`}
                    >
                      #{idx + 1}
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-sm font-semibold text-[#18181B] truncate">
                          {store.name}
                        </span>
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-[#FAF9F6] border border-[#E5E4DF] text-zinc-600">
                          {store.chain_label}
                        </span>
                        {store.cart_match_count > 0 && (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-medium bg-[#2E7D5B]/10 text-[#2E7D5B]">
                            <ShoppingBag className="w-2.5 h-2.5" />
                            {store.cart_match_count} im Warenkorb
                          </span>
                        )}
                      </div>
                      <div className="text-xs text-zinc-500 flex items-center gap-2.5 flex-wrap mt-0.5 tabular-nums">
                        <span className="inline-flex items-center gap-1">
                          <MapPin className="w-3 h-3" />
                          {store.distance_km.toFixed(1)} km
                        </span>
                        <span className="inline-flex items-center gap-1">
                          <Fuel className="w-3 h-3" />
                          {formatEuro(store.fuel_cost_cents)}
                        </span>
                        <span className="inline-flex items-center gap-1">
                          <Clock className="w-3 h-3" />
                          {Math.round(store.total_duration_minutes)} Min.
                        </span>
                        <span>· {store.total_offer_count} Angebote</span>
                        <span>· {store.matched_product_count} Treffer</span>
                      </div>
                    </div>
                  </button>

                  <div className="flex items-center gap-3 shrink-0">
                    <div className="text-right">
                      <div
                        className={`text-sm font-bold tabular-nums ${
                          store.net_benefit_cents > 0 ? 'text-[#2E7D5B]' : 'text-zinc-600'
                        }`}
                      >
                        {formatSignedEuro(store.net_benefit_cents)}
                      </div>
                      <div className="text-[10px] text-zinc-400 tabular-nums">
                        Brutto +{formatEuro(store.gross_savings_cents)}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        setExpandedStoreId(expanded ? null : store.supermarket_id)
                      }
                      className="p-1.5 rounded-lg hover:bg-[#FAF9F6] text-zinc-400 cursor-pointer"
                    >
                      {expanded ? (
                        <ChevronUp className="w-4 h-4" />
                      ) : (
                        <ChevronDown className="w-4 h-4" />
                      )}
                    </button>
                  </div>
                </div>

                {expanded && (
                  <div className="px-4 pb-4 pt-2 border-t border-[#ECEBE6] space-y-3 bg-[#FAF9F6]/60">
                    {/* Transparent Cost Breakdown & Store Controls */}
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <div className="text-zinc-600">
                        {store.address && <span className="mr-2">{store.address} ·</span>}
                        <span className="font-medium text-[#18181B]">{store.verdict}</span>
                      </div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <label className="inline-flex items-center gap-1.5 text-[11px] text-zinc-600 bg-white border border-[#E5E4DF] rounded-lg px-2 py-1">
                          <span>Einkaufszeit:</span>
                          <input
                            type="number"
                            min={5}
                            max={90}
                            defaultValue={store.estimated_shop_minutes}
                            onBlur={(e) =>
                              void handleUpdateShopMinutes(store, Number(e.target.value) || 20)
                            }
                            className="w-10 text-center font-semibold text-[#18181B] focus:outline-none"
                          />
                          <span>Min.</span>
                        </label>
                        {store.total_offer_count > 0 && (
                          <button
                            type="button"
                            onClick={() => openChainOffers(store.chain)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white border border-[#E5E4DF] text-[11px] font-medium text-[#18181B] hover:bg-zinc-100 cursor-pointer"
                          >
                            <Tag className="w-3 h-3 text-[#2E7D5B]" />
                            {store.total_offer_count} Angebote
                          </button>
                        )}
                        {store.brochure_url && (
                          <a
                            href={store.brochure_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white border border-[#E5E4DF] text-[11px] font-medium text-[#2E7D5B] hover:bg-[#2E7D5B]/5"
                          >
                            Online-Prospekt
                            <ExternalLink className="w-3 h-3" />
                          </a>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleToggleStore(store)}
                          className="px-2.5 py-1 rounded-lg bg-white border border-[#E5E4DF] text-[11px] font-medium text-zinc-600 hover:text-[#18181B] cursor-pointer"
                        >
                          {store.enabled ? 'Ausblenden' : 'Aktivieren'}
                        </button>
                      </div>
                    </div>

                    {/* Matched Offers for this Store */}
                    {store.top_matches.length === 0 ? (
                      <div className="text-xs text-zinc-500 bg-white border border-[#E5E4DF] rounded-xl p-3 flex flex-wrap items-center justify-between gap-2">
                        <span>
                          {store.total_offer_count > 0
                            ? `Für ${store.chain_label} sind ${store.total_offer_count} Prospekt-Angebote geladen, aber noch keine direkten Treffer zu deiner Picnic-Kaufhistorie.`
                            : `Für ${store.chain_label} wurden aktuell keine Angebote gefunden, die zu deiner Picnic-Kaufhistorie passen.`}
                        </span>
                        {store.total_offer_count > 0 && (
                          <button
                            type="button"
                            onClick={() => openChainOffers(store.chain)}
                            className="text-[11px] font-semibold text-[#2E7D5B] hover:underline cursor-pointer shrink-0"
                          >
                            Alle {store.total_offer_count} Angebote ansehen →
                          </button>
                        )}
                      </div>
                    ) : (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                        {store.top_matches.map((m) => (
                          <div
                            key={m.match_id}
                            className="bg-white border border-[#E5E4DF] rounded-xl p-3 flex items-start justify-between gap-2.5"
                          >
                            <div className="min-w-0 space-y-1">
                              <div className="text-xs font-semibold text-[#18181B] leading-snug">
                                {m.offer_title}
                              </div>
                              <div className="text-[11px] text-zinc-500">
                                Passt zu <span className="text-zinc-700 font-medium">{m.picnic_name}</span>
                                {m.picnic_purchase_count > 0 && ` (${m.picnic_purchase_count}× gekauft)`}
                              </div>
                              <div className="flex items-center gap-1.5 flex-wrap pt-0.5">
                                <BucketBadge bucket={m.picnic_bucket} />
                                {m.in_live_cart && (
                                  <span className="px-1.5 py-0.5 rounded-md text-[10px] font-semibold bg-[#2E7D5B]/10 text-[#2E7D5B]">
                                    Im Warenkorb
                                  </span>
                                )}
                                {m.requires_app && (
                                  <span className="px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-[#D97706]/12 text-[#92400E]">
                                    {m.app_condition || 'App-Preis'}
                                  </span>
                                )}
                                {m.unit_price_text && (
                                  <span className="text-[10px] text-zinc-400">{m.unit_price_text}</span>
                                )}
                              </div>
                            </div>

                            <div className="text-right shrink-0 space-y-1">
                              <div className="text-sm font-bold text-[#18181B] tabular-nums">
                                {formatEuro(m.price_cents)}
                              </div>
                              {m.picnic_ref_price_cents > 0 && (
                                <div className="text-[10px] text-zinc-400 line-through tabular-nums">
                                  Picnic {formatEuro(m.picnic_ref_price_cents)}
                                </div>
                              )}
                              {m.estimated_savings_cents > 0 && (
                                <div className="text-[11px] font-semibold text-[#2E7D5B] tabular-nums">
                                  −{formatEuro(m.estimated_savings_cents)} ({Math.round(m.savings_pct)}%)
                                </div>
                              )}
                              <button
                                type="button"
                                title="Unpassende Zuordnung ausblenden"
                                onClick={() => void handleDismissMatch(m.match_id, m.offer_title)}
                                className="text-[10px] text-zinc-400 hover:text-zinc-700 cursor-pointer"
                              >
                                Ausblenden
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {/* SECTION 2: Brochures & Provider Diagnostics */}
      {hasLocation && section === 'brochures' && data && (
        <div className="space-y-3">
          {data.brochures.length === 0 ? (
            <div className="bg-white border border-[#E5E4DF] rounded-2xl p-6 text-center space-y-2">
              <p className="text-sm font-medium text-[#18181B]">
                Noch keine Online-Prospekte geladen
              </p>
              <p className="text-xs text-zinc-500">
                Starte oben „Prospekte suchen“ oder importiere eigene Angebote als Text/JSON.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
              {data.brochures.map((b) => (
                <div
                  key={b.id}
                  className="bg-white border border-[#E5E4DF] rounded-2xl p-4 flex flex-col justify-between gap-3"
                >
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-[#2E7D5B]/10 text-[#2E7D5B]">
                        {b.chain_label}
                      </span>
                      <span className="text-[10px] uppercase tracking-wide text-zinc-400">
                        {b.source_provider}
                      </span>
                    </div>
                    <h4 className="text-sm font-semibold text-[#18181B] leading-snug">{b.title}</h4>
                    {(b.valid_from || b.valid_until) && (
                      <p className="text-xs text-zinc-500">
                        Gültig {formatDateDE(b.valid_from)} – {formatDateDE(b.valid_until)}
                      </p>
                    )}
                  </div>

                  <div className="pt-2 border-t border-[#ECEBE6] flex items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => openChainOffers(b.chain)}
                      className="text-xs text-zinc-600 hover:text-[#18181B] tabular-nums cursor-pointer text-left"
                    >
                      <strong>{b.offer_count}</strong> Angebote ·{' '}
                      <span className="text-[#2E7D5B] font-medium">
                        {b.matched_offer_count} passend
                      </span>
                    </button>
                    {b.viewer_url && (
                      <a
                        href={b.viewer_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-xs font-medium text-[#2E7D5B] hover:underline"
                      >
                        Öffnen
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Provider Status Diagnostics */}
          {data.providers.length > 0 && (
            <div className="bg-white border border-[#E5E4DF] rounded-2xl p-4 space-y-2">
              <div className="text-xs font-semibold text-[#18181B]">Quellen-Status</div>
              <div className="space-y-1.5">
                {data.providers.map((p) => (
                  <div
                    key={p.provider_name}
                    className="flex flex-wrap items-center justify-between gap-2 text-xs bg-[#FAF9F6] border border-[#ECEBE6] rounded-xl px-3 py-2"
                  >
                    <div className="flex items-center gap-2">
                      <span
                        className={`w-2 h-2 rounded-full ${
                          p.status === 'ok'
                            ? 'bg-[#2E7D5B]'
                            : p.status === 'blocked' || p.status === 'error'
                              ? 'bg-[#D97706]'
                              : 'bg-zinc-400'
                        }`}
                      />
                      <span className="font-medium capitalize text-[#18181B]">
                        {p.provider_name}
                      </span>
                      <span className="text-zinc-500">{p.message}</span>
                    </div>
                    <span className="text-[11px] text-zinc-400 tabular-nums">
                      {p.brochure_count} Prospekte · {p.offer_count} Angebote
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* SECTION 3: Searchable Offers Explorer */}
      {hasLocation && section === 'offers' && data && (
        <div className="space-y-3">
          <div className="bg-white border border-[#E5E4DF] rounded-2xl p-3.5 space-y-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative flex-1 min-w-[200px]">
                <Search className="w-3.5 h-3.5 text-zinc-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={offerQuery}
                  onChange={(e) => setOfferQuery(e.target.value)}
                  placeholder="Prospekt-Angebote durchsuchen (z. B. Milch, Käse, Kaffee, Skyr…)"
                  className="w-full pl-8 pr-3 py-2 rounded-xl border border-[#E5E4DF] bg-[#FAF9F6] text-xs focus:outline-none focus:border-[#2E7D5B]"
                />
              </div>

              <select
                value={offerChain}
                onChange={(e) => setOfferChain(e.target.value)}
                className="px-3 py-2 rounded-xl border border-[#E5E4DF] bg-[#FAF9F6] text-xs text-[#18181B]"
              >
                <option value="all">Alle Supermärkte</option>
                {Array.from(new Map(data.brochures.map((b) => [b.chain, b.chain_label])).entries()).map(
                  ([chain, label]) => (
                    <option key={chain} value={chain}>
                      {label}
                    </option>
                  ),
                )}
              </select>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                {(
                  [
                    { label: 'Nur passend zu mir', active: onlyMatched, toggle: () => setOnlyMatched((v) => !v) },
                    { label: 'Gesund & Proteinreich', active: onlyHealthy, toggle: () => setOnlyHealthy((v) => !v) },
                    { label: 'Ohne App-Zwang', active: hideAppOnly, toggle: () => setHideAppOnly((v) => !v) },
                  ] as const
                ).map((chip) => (
                  <button
                    key={chip.label}
                    type="button"
                    onClick={chip.toggle}
                    className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition cursor-pointer ${
                      chip.active
                        ? 'bg-[#2E7D5B] text-white border-[#2E7D5B]'
                        : 'bg-[#FAF9F6] text-zinc-600 border-[#E5E4DF] hover:bg-zinc-100'
                    }`}
                  >
                    {chip.label}
                  </button>
                ))}
              </div>
              {!offersLoading && (
                <span className="text-[11px] text-zinc-400 tabular-nums">
                  {offersList.length} Ergebnisse
                </span>
              )}
            </div>
          </div>

          {offersLoading ? (
            <div className="h-32 rounded-2xl bg-white border border-[#E5E4DF] animate-pulse" />
          ) : offersList.length === 0 ? (
            <div className="bg-white border border-[#E5E4DF] rounded-2xl p-6 text-center space-y-2">
              <p className="text-xs text-zinc-500">
                Keine Angebote für diese Filterkombination gefunden.
              </p>
              {data.total_offers > 0 && (onlyMatched || onlyHealthy || hideAppOnly || offerChain !== 'all') && (
                <button
                  type="button"
                  onClick={() => {
                    setOnlyMatched(false)
                    setOnlyHealthy(false)
                    setHideAppOnly(false)
                    setOfferChain('all')
                  }}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#FAF9F6] border border-[#E5E4DF] text-xs font-medium text-[#2E7D5B] hover:bg-zinc-100 cursor-pointer"
                >
                  Filter zurücksetzen (alle {data.total_offers} Angebote durchsuchen)
                </button>
              )}
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
              {offersList.map((o) => (
                <div
                  key={o.id}
                  className="bg-white border border-[#E5E4DF] rounded-2xl p-3.5 flex items-start justify-between gap-3"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-[#FAF9F6] border border-[#E5E4DF] text-zinc-700">
                        {o.chain_label}
                      </span>
                      {o.matched_picnic_bucket && <BucketBadge bucket={o.matched_picnic_bucket} />}
                      {o.in_live_cart && (
                        <span className="px-1.5 py-0.5 rounded-md text-[10px] font-semibold bg-[#2E7D5B]/10 text-[#2E7D5B]">
                          Im Warenkorb
                        </span>
                      )}
                      {o.requires_app && (
                        <span className="px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-[#D97706]/12 text-[#92400E]">
                          {o.app_condition || 'App'}
                        </span>
                      )}
                    </div>
                    <div className="text-xs font-semibold text-[#18181B]">{o.title}</div>
                    {o.matched_picnic_name && (
                      <div className="text-[11px] text-zinc-500">
                        ↔ Picnic: <span className="text-zinc-700">{o.matched_picnic_name}</span>
                      </div>
                    )}
                    {o.description && (
                      <div className="text-[11px] text-zinc-500 line-clamp-2">{o.description}</div>
                    )}
                    <div className="flex items-center gap-2 flex-wrap">
                      {o.unit_price_text && (
                        <span className="text-[10px] text-zinc-400">{o.unit_price_text}</span>
                      )}
                      {o.brochure_url && (
                        <a
                          href={o.brochure_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-0.5 text-[10px] font-medium text-[#2E7D5B] hover:underline"
                        >
                          Prospekt
                          <ExternalLink className="w-2.5 h-2.5" />
                        </a>
                      )}
                    </div>
                  </div>
                  <div className="text-right shrink-0">
                    <div className="text-sm font-bold text-[#18181B] tabular-nums">
                      {formatEuro(o.price_cents)}
                    </div>
                    {o.regular_price_cents && (
                      <div className="text-[10px] text-zinc-400 line-through tabular-nums">
                        {formatEuro(o.regular_price_cents)}
                      </div>
                    )}
                    {o.estimated_savings_cents != null && o.estimated_savings_cents > 0 && (
                      <div className="text-[11px] font-semibold text-[#2E7D5B] tabular-nums">
                        −{formatEuro(o.estimated_savings_cents)}
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
