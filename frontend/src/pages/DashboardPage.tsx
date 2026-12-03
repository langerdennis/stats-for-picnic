import {
  ArrowRight,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  KeyRound,
  MapPin,
  PlayCircle,
  Plus,
  RefreshCw,
  ShoppingBag,
  Sparkles,
  Tag,
  Truck,
  Utensils,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import {
  api,
  formatEuro,
  formatSlotChip,
  formatSlotCutoff,
  formatSlotWindow,
  type DashboardResponse,
  type DealsOverviewResponse,
} from '../api/client'
import { DriversCard } from '../components/DriversCard'
import { MealieRecipeCard } from '../components/MealieRecipeCard'
import { GoalChecklist, StreakAndBestBadges, TierPill } from '../components/QualityBadges'
import { RatioBars } from '../components/RatioBars'
import { TrendChart } from '../components/TrendChart'

interface Props {
  onNavigate: (tab: 'dashboard' | 'cart' | 'history' | 'products' | 'settings') => void
  onOpenStats?: () => void
  onOpenDeals?: () => void
  onCartCountChange?: (count: number) => void
  onDemoModeChange?: (demo: boolean) => void
}

export function DashboardPage({
  onNavigate,
  onOpenStats,
  onOpenDeals,
  onCartCountChange,
  onDemoModeChange,
}: Props) {
  const [data, setData] = useState<DashboardResponse | null>(null)
  const [deals, setDeals] = useState<DealsOverviewResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [syncing, setSyncing] = useState(false)
  const [startingDemo, setStartingDemo] = useState(false)
  const [boosting, setBoosting] = useState(false)
  const [mobileRatiosOpen, setMobileRatiosOpen] = useState(false)
  const [boostToast, setBoostToast] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = async () => {
    try {
      setError(null)
      const [res, dealsRes] = await Promise.all([
        api.getDashboard(),
        api.getDealsOverview().catch(() => null),
      ])
      setData(res)
      setDeals(dealsRes)
      onCartCountChange?.(res.live_cart_item_count)
      onDemoModeChange?.(res.demo_mode)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Laden fehlgeschlagen')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const handleSync = async () => {
    setSyncing(true)
    try {
      await api.triggerSync()
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sync fehlgeschlagen')
    } finally {
      setSyncing(false)
    }
  }

  const handleQuickBoost = async (picnicId: string, name: string) => {
    setBoosting(true)
    try {
      const prev = data?.live_cart_score
      const updated = await api.addToCart(picnicId, 1)
      await load()
      const msg =
        prev != null && prev !== updated.metrics.score
          ? `${name} (+1) · Warenkorb ${prev} → ${updated.metrics.score}`
          : `${name} (+1) in den Warenkorb gelegt`
      setBoostToast(msg)
      setTimeout(() => setBoostToast(null), 2800)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Hinzufügen fehlgeschlagen')
    } finally {
      setBoosting(false)
    }
  }

  const handleEnableDemo = async () => {
    setStartingDemo(true)
    try {
      await api.saveAppSettings({ demo_mode: true })
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Demo-Modus konnte nicht aktiviert werden')
    } finally {
      setStartingDemo(false)
    }
  }

  if (loading) {
    return (
      <div className="space-y-4 animate-pulse">
        <div className="h-44 rounded-2xl bg-white border border-[#E5E4DF]" />
        <div className="h-56 rounded-2xl bg-white border border-[#E5E4DF]" />
      </div>
    )
  }

  if (error || !data) {
    return (
      <div className="bg-white border border-[#E5E4DF] rounded-2xl p-6 text-center">
        <p className="text-sm text-zinc-600">{error ?? 'Keine Daten verfügbar.'}</p>
        <button
          type="button"
          onClick={load}
          className="mt-3 px-4 py-2 text-sm font-medium rounded-xl bg-[#18181B] text-white cursor-pointer"
        >
          Erneut versuchen
        </button>
      </div>
    )
  }

  const metrics = data.current_week_metrics
  const delta = data.delta_vs_avg

  // Clean Cold-Start Onboarding when neither deliveries nor live cart exist yet
  if (!metrics && data.live_cart_item_count === 0) {
    return (
      <section className="bg-white border border-[#E5E4DF] rounded-3xl p-6 sm:p-10 max-w-2xl mx-auto text-center space-y-5">
        <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-[#2E7D5B]/10 text-[#2E7D5B] text-xs font-semibold">
          Willkommen bei Stats for Picnic
        </div>
        <div className="space-y-2">
          <h1 className="text-2xl font-semibold tracking-tight text-[#18181B]">
            Ruhige Einkaufsanalyse ohne Kalorienzählen
          </h1>
          <p className="text-sm text-zinc-500 max-w-lg mx-auto leading-relaxed">
            Verbinde einmalig dein Picnic-Konto (per 2FA) oder schau dir zuerst alles unverbindlich
            mit realistischen deutschen Beispieldaten im Demo-Modus an.
          </p>
        </div>

        <div className="flex flex-col sm:flex-row items-center justify-center gap-3 pt-2">
          <button
            type="button"
            onClick={() => onNavigate('settings')}
            className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-[#18181B] hover:bg-zinc-800 text-white text-sm font-medium transition cursor-pointer"
          >
            <KeyRound className="w-4 h-4" />
            Picnic jetzt verbinden
          </button>
          <button
            type="button"
            disabled={startingDemo}
            onClick={handleEnableDemo}
            className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl border border-[#2E7D5B]/30 bg-[#2E7D5B]/8 hover:bg-[#2E7D5B]/15 text-[#2E7D5B] text-sm font-medium transition cursor-pointer disabled:opacity-50"
          >
            <PlayCircle className="w-4 h-4" />
            {startingDemo ? 'Lädt Demo…' : 'Im Demo-Modus testen'}
          </button>
        </div>
      </section>
    )
  }

  return (
    <div className="space-y-5">
      {boostToast && (
        <div className="fixed bottom-20 md:bottom-6 right-4 z-50 bg-[#18181B] text-white text-xs font-medium px-4 py-2.5 rounded-xl shadow-lg tabular-nums">
          {boostToast}
        </div>
      )}

      {/* Subtle Re-Auth Banner when Picnic session expired */}
      {data.picnic_status === 'reauth_required' && (
        <div className="bg-[#D97706]/10 border border-[#D97706]/30 rounded-2xl p-4 flex items-center justify-between gap-3">
          <div className="text-sm text-[#92400E]">
            <strong>Picnic-Sitzung abgelaufen:</strong> Bitte 2FA in den Einstellungen kurz erneuern.
          </div>
          <button
            type="button"
            onClick={() => onNavigate('settings')}
            className="shrink-0 px-3 py-1.5 rounded-xl bg-[#18181B] text-white text-xs font-medium cursor-pointer"
          >
            Zu Einstellungen
          </button>
        </div>
      )}

      {/* Subtle Pending Enrichment Banner */}
      {data.pending_enrichment_count > 0 && (
        <div className="bg-white border border-[#E5E4DF] rounded-2xl px-4 py-3 flex items-center justify-between gap-3">
          <span className="text-xs text-zinc-600">
            <strong>{data.pending_enrichment_count}</strong> neue Produkte warten noch auf
            Nährwert-Anreicherung.
          </span>
          <button
            type="button"
            onClick={() => onNavigate('products')}
            className="shrink-0 text-xs font-medium text-[#2E7D5B] hover:underline cursor-pointer"
          >
            In Produkte ansehen →
          </button>
        </div>
      )}

      {/* Hero Row: Weekly Score + Live Cart Pre-Checkout shortcut (md+ for Foldables & Desktop) */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3.5 sm:gap-4">
        <section className="md:col-span-2 bg-white border border-[#E5E4DF] rounded-2xl p-4 sm:p-6">
          <div className="flex items-start justify-between gap-2.5">
            <div>
              <div className="flex items-center flex-wrap gap-2">
                <span className="text-[11px] sm:text-xs font-medium uppercase tracking-wider text-zinc-400">
                  Wochenqualität · {data.current_week_iso}
                </span>
                {metrics && <TierPill tier={metrics.tier} />}
              </div>

              <div className="mt-1.5 sm:mt-2 flex items-baseline flex-wrap gap-2 sm:gap-3">
                <span className="text-4xl sm:text-5xl font-semibold tracking-tight text-[#18181B] tabular-nums">
                  {metrics ? metrics.score : '—'}
                </span>
                <span className="text-sm sm:text-base text-zinc-400 font-medium">/100</span>
                {delta != null && (
                  <span
                    className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold tabular-nums ${
                      delta >= 0
                        ? 'bg-[#2E7D5B]/10 text-[#2E7D5B]'
                        : 'bg-[#D97706]/12 text-[#B45309]'
                    }`}
                  >
                    {delta >= 0 ? `+${delta}` : delta} vs. Schnitt
                  </span>
                )}
              </div>
            </div>

            <button
              type="button"
              onClick={handleSync}
              disabled={syncing}
              className="inline-flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-xl border border-[#E5E4DF] bg-[#FAF9F6] hover:bg-zinc-100 text-xs font-medium text-zinc-700 transition cursor-pointer disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
              {syncing ? 'Lädt…' : 'Sync'}
            </button>
          </div>

          {metrics && (
            <div className="mt-2.5 sm:mt-3 space-y-2.5 sm:space-y-3">
              <StreakAndBestBadges
                streakWeeks={data.healthy_streak_weeks}
                isPersonalBest={data.is_personal_best}
              />
              <GoalChecklist tier={metrics.tier} />

              {/* Mobile: compact 1-line toggle so Live Cart & Delivery Times fit in first viewport */}
              <button
                type="button"
                onClick={() => setMobileRatiosOpen((v) => !v)}
                className="md:hidden w-full py-1.5 px-2.5 rounded-xl bg-[#FAF9F6] border border-[#E5E4DF] flex items-center justify-between gap-2 text-[11px] font-medium text-zinc-600 cursor-pointer"
              >
                <span className="truncate tabular-nums">
                  {mobileRatiosOpen
                    ? 'Quoten-Balken ausblenden'
                    : `${metrics.protein_per_1000_kcal.toFixed(0)} g Prot · ${metrics.fresh_share_pct.toFixed(0)} % Frisch · ${metrics.nova_1_2_share_pct.toFixed(0)} % NOVA`}
                </span>
                {mobileRatiosOpen ? (
                  <ChevronUp className="w-3.5 h-3.5 shrink-0 text-zinc-400" />
                ) : (
                  <ChevronDown className="w-3.5 h-3.5 shrink-0 text-zinc-400" />
                )}
              </button>

              <div className={`${mobileRatiosOpen ? 'block' : 'hidden'} md:block space-y-3`}>
                <p className="text-xs sm:text-sm text-zinc-600 leading-relaxed">
                  {metrics.insight_text}
                </p>
                <RatioBars metrics={metrics} />
                {metrics.ignored_item_count > 0 && (
                  <p className="text-[11px] sm:text-xs text-zinc-400">
                    {metrics.included_item_count} Lebensmittel ausgewertet ·{' '}
                    {metrics.ignored_item_count} Haushalts-/Familienartikel ignoriert.
                  </p>
                )}
              </div>
            </div>
          )}
        </section>

        {/* Live Pre-Checkout Cart Quick Card */}
        <section className="bg-white border border-[#E5E4DF] rounded-2xl p-4 sm:p-6 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between">
              <span className="text-[11px] sm:text-xs font-medium uppercase tracking-wider text-zinc-400">
                Live Warenkorb
              </span>
              <ShoppingBag className="w-4 h-4 text-[#2E7D5B]" />
            </div>

            {data.live_cart_item_count > 0 ? (
              <>
                <div className="mt-2 sm:mt-3 flex items-baseline justify-between gap-2 flex-wrap">
                  <div className="flex items-baseline gap-1.5">
                    <span className="text-3xl sm:text-4xl font-semibold tabular-nums text-[#18181B]">
                      {data.live_cart_score ?? '—'}
                    </span>
                    <span className="text-xs sm:text-sm text-zinc-400">/100</span>
                  </div>
                  <div className="text-xs sm:text-sm text-zinc-600 tabular-nums font-medium">
                    {data.live_cart_item_count} Art. · {formatEuro(data.live_cart_total_cents)}
                  </div>
                </div>

                {/* Next / Selected Delivery Slot */}
                {data.next_slot_start && (
                  <div className="mt-2.5 px-2.5 py-2 rounded-xl bg-[#FAF9F6] border border-[#E5E4DF] space-y-0.5 text-xs">
                    <div className="flex items-center gap-1.5 font-medium text-[#18181B] tabular-nums">
                      <Truck className="w-3.5 h-3.5 text-[#2E7D5B] shrink-0" />
                      <span className="truncate">
                        {formatSlotWindow(data.next_slot_start, data.next_slot_end)}
                      </span>
                    </div>
                    {formatSlotCutoff(data.next_slot_cutoff) && (
                      <div className="flex items-center gap-1.5 text-[11px] text-zinc-500 pl-5 tabular-nums">
                        <Clock className="w-3 h-3 text-zinc-400 shrink-0" />
                        <span>{formatSlotCutoff(data.next_slot_cutoff)}</span>
                      </div>
                    )}
                  </div>
                )}

                {data.top_cart_quick_win ? (
                  <div className="mt-2.5 sm:mt-3 p-2.5 sm:p-3 rounded-xl bg-[#2E7D5B]/[0.06] border border-[#2E7D5B]/20 flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-[11px] font-semibold text-[#2E7D5B]">
                        1-Tap Boost (+{data.top_cart_quick_win.score_delta} Pkt.)
                      </div>
                      <div className="text-xs font-medium text-[#18181B] truncate">
                        {data.top_cart_quick_win.name}
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={boosting}
                      onClick={() =>
                        handleQuickBoost(
                          data.top_cart_quick_win!.picnic_id,
                          data.top_cart_quick_win!.name,
                        )
                      }
                      className="shrink-0 inline-flex items-center gap-0.5 px-2.5 py-1.5 rounded-lg bg-[#2E7D5B] hover:bg-[#25664a] text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
                    >
                      <Plus className="w-3.5 h-3.5" />1
                    </button>
                  </div>
                ) : (
                  <p className="mt-2.5 text-xs text-zinc-500 leading-relaxed">
                    Prüfe deinen offenen Picnic-Warenkorb vor dem Bestellen und ergänze gesunde
                    Favoriten mit einem Klick.
                  </p>
                )}
              </>
            ) : (
              <p className="mt-3 text-sm text-zinc-500">Aktuell kein offener Picnic-Warenkorb.</p>
            )}
          </div>

          <button
            type="button"
            onClick={() => onNavigate('cart')}
            className="mt-4 w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-[#18181B] hover:bg-zinc-800 text-white text-sm font-medium transition cursor-pointer"
          >
            Pre-Checkout öffnen
            <ArrowRight className="w-4 h-4" />
          </button>
        </section>
      </div>

      {/* Compact Upcoming Picnic Delivery Slots Strip */}
      {data.delivery_slots.length > 0 && (
        <section className="bg-white border border-[#E5E4DF] rounded-2xl px-4 py-3 flex flex-col sm:flex-row sm:items-center gap-2.5">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-zinc-400 shrink-0">
            <Truck className="w-3.5 h-3.5 text-[#2E7D5B]" />
            <span>Lieferzeiten</span>
          </div>
          <div className="flex items-center gap-2 overflow-x-auto pb-0.5 -mx-1 px-1">
            {data.delivery_slots.slice(0, 5).map((slot) => {
              const { day, time } = formatSlotChip(slot.window_start, slot.window_end)
              return (
                <div
                  key={slot.slot_id || slot.window_start}
                  className={`shrink-0 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl border text-xs tabular-nums ${
                    slot.selected
                      ? 'bg-[#2E7D5B]/10 border-[#2E7D5B]/30 text-[#1F5A41] font-semibold'
                      : 'bg-[#FAF9F6] border-[#E5E4DF] text-zinc-700'
                  }`}
                >
                  {slot.selected && <Check className="w-3 h-3 text-[#2E7D5B] shrink-0" />}
                  <span>{day}</span>
                  <span className={slot.selected ? 'text-[#2E7D5B]' : 'text-zinc-500'}>{time}</span>
                </div>
              )
            })}
          </div>
        </section>
      )}

      {/* Positive & Negative Drivers */}
      {metrics && (
        <DriversCard
          positive={metrics.positive_drivers}
          negative={metrics.negative_drivers}
        />
      )}

      {/* Local Supermarket Deals Teaser */}
      {deals && onOpenDeals && (
        <section className="bg-white border border-[#E5E4DF] rounded-2xl p-4 sm:p-5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-3 min-w-0 flex-1">
            <div className="w-9 h-9 rounded-xl bg-[#2E7D5B]/10 text-[#2E7D5B] flex items-center justify-center shrink-0 mt-0.5">
              <Tag className="w-4 h-4" />
            </div>
            <div className="min-w-0 space-y-0.5">
              <div className="text-[11px] font-medium text-zinc-500 flex items-center gap-1.5 flex-wrap">
                <span>Supermarkt-Prospekte in deiner Nähe</span>
                {deals.config.configured && (
                  <span className="inline-flex items-center gap-0.5 text-zinc-400">
                    · <MapPin className="w-3 h-3" /> {deals.config.postal_code}
                  </span>
                )}
              </div>
              <div className="text-sm font-semibold text-[#18181B]">
                {deals.recommendation_headline}
              </div>
              {deals.recommended_supermarket ? (
                <p className="text-xs text-zinc-500 tabular-nums">
                  {deals.recommended_supermarket.matched_product_count} Treffer aus deinem
                  Kaufverhalten · {deals.recommended_supermarket.distance_km.toFixed(1)} km ·{' '}
                  {formatEuro(deals.recommended_supermarket.fuel_cost_cents)} Sprit ·{' '}
                  {Math.round(deals.recommended_supermarket.total_duration_minutes)} Min. gesamt
                </p>
              ) : (
                <p className="text-xs text-zinc-500">
                  PLZ eingeben und aktuelle Prospekte gegen deine Picnic-Preise abgleichen.
                </p>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={onOpenDeals}
            className="shrink-0 inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#18181B] hover:bg-zinc-800 text-white text-xs font-medium transition cursor-pointer"
          >
            {deals.config.configured ? 'Angebote & Prospekte' : 'Standort einrichten'}
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </section>
      )}

      {/* 8-Week Trend */}
      <section className="bg-white border border-[#E5E4DF] rounded-2xl p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <div>
            <h2 className="text-sm font-semibold text-[#18181B]">8-Wochen-Verlauf</h2>
            <p className="text-xs text-zinc-500">
              Haushaltsunabhängiger Qualitäts-Trend statt täglichem Kalorienzählen
            </p>
          </div>
          <div className="flex items-center flex-wrap gap-3">
            {data.avg_8_weeks != null && (
              <span className="text-xs text-zinc-500 tabular-nums">
                Schnitt: <strong className="text-[#18181B]">{data.avg_8_weeks}</strong>
                {data.best_8_week_score != null && (
                  <span className="ml-2 text-zinc-400">· Bestwert: {data.best_8_week_score}</span>
                )}
              </span>
            )}
            {onOpenStats && (
              <button
                type="button"
                onClick={onOpenStats}
                className="text-xs font-medium text-[#2E7D5B] hover:underline cursor-pointer"
              >
                Alle Statistiken →
              </button>
            )}
          </div>
        </div>
        <TrendChart points={data.trend_8_weeks} />
      </section>

      {/* Optional Mealie Weekly Recipes */}
      {data.mealie_configured && (
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Utensils className="w-4 h-4 text-[#2E7D5B]" />
              <h2 className="text-sm font-semibold text-[#18181B]">
                Geplante Rezepte diese Woche (Mealie)
              </h2>
            </div>
            <span className="text-xs text-zinc-400">{data.current_week_iso}</span>
          </div>

          {data.weekly_mealie_entries.length === 0 ? (
            <div className="bg-white border border-[#E5E4DF] rounded-2xl p-5 text-sm text-zinc-500 flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-zinc-400" />
              Für {data.current_week_iso} sind aktuell keine Mealie-Rezepte geplant.
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
              {data.weekly_mealie_entries.map((entry) => (
                <MealieRecipeCard key={entry.id} entry={entry} />
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  )
}
