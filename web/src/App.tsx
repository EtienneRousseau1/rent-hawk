import { useEffect, useMemo, useState } from 'react'
import {
  bedBath,
  craigslistSearchUrl,
  emptyFilters,
  fetchListings,
  fetchMeta,
  fetchNeighborhoods,
  money,
  sourceLink,
  type Filters,
  type ListingProps,
  type Listings,
  type Meta,
  type Neighborhoods,
} from './api'
import { MapView } from './MapView'

const EMPTY: Listings = { type: 'FeatureCollection', features: [] }

function quantile(sorted: number[], q: number) {
  if (!sorted.length) return 0
  return sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))]
}

function SourceLink({ listing }: { listing: ListingProps }) {
  const link = sourceLink(listing)
  if (!link) return null
  return (
    // Don't also select the row (and move the map) when opening the listing.
    <a className="source-link" href={link.href} target="_blank" rel="noopener noreferrer"
      onClick={(e) => e.stopPropagation()}>
      View on {link.site} ↗
    </a>
  )
}

export default function App() {
  const [filters, setFilters] = useState<Filters>(emptyFilters)
  const [listings, setListings] = useState<Listings>(EMPTY)
  const [neighborhoods, setNeighborhoods] = useState<Neighborhoods | null>(null)
  const [meta, setMeta] = useState<Meta | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [hoveredId, setHoveredId] = useState<number | null>(null)

  useEffect(() => {
    Promise.all([fetchNeighborhoods(), fetchMeta()])
      .then(([n, m]) => {
        setNeighborhoods(n)
        setMeta(m)
      })
      .catch((e) => setError(String(e)))
  }, [])

  // Refetch listings when filters change (debounced so typing a price doesn't spam the API).
  useEffect(() => {
    const ctrl = new AbortController()
    const t = setTimeout(() => {
      setLoading(true)
      fetchListings(filters, ctrl.signal)
        .then((l) => {
          setListings(l)
          setError(null)
        })
        .catch((e) => e.name !== 'AbortError' && setError(String(e)))
        .finally(() => setLoading(false))
    }, 250)
    return () => {
      clearTimeout(t)
      ctrl.abort()
    }
  }, [filters])

  const set = <K extends keyof Filters>(key: K, value: Filters[K]) => setFilters((f) => ({ ...f, [key]: value }))
  const toggle = (key: 'propertyTypes' | 'neighborhoods', value: string) =>
    setFilters((f) => ({
      ...f,
      [key]: f[key].includes(value) ? f[key].filter((v) => v !== value) : [...f[key], value],
    }))

  // Color stops come from the current results, so green always means "cheap for what you're looking at".
  const ppsfStops = useMemo<[number, number, number]>(() => {
    const v = listings.features
      .map((f) => f.properties.price_per_sqft)
      .filter((x): x is number => x != null)
      .sort((a, b) => a - b)
    return [quantile(v, 0.1), quantile(v, 0.5), quantile(v, 0.9)]
  }, [listings])

  const prices = listings.features.map((f) => f.properties.price ?? 0).sort((a, b) => a - b)
  const median = prices.length ? quantile(prices, 0.5) : null
  const hoodNames = neighborhoods?.features.map((f) => f.properties.name).sort() ?? []

  return (
    <div className="app">
      <aside className="sidebar">
        <header>
          <h1>Rent Hawk</h1>
          <p className="muted">
            {meta ? `${meta.total_active} active listings in SF` : 'Loading…'}
            {meta?.outside_sf ? ` · ${meta.outside_sf} outside SF hidden` : ''}
          </p>
        </header>

        {error && (
          <div className="error">
            Can't reach the API. Is the backend running?
            <code>uv run uvicorn scraper.api:app --port 8000</code>
            <small>{error}</small>
          </div>
        )}

        <section className="filters">
          <label>Monthly rent</label>
          <div className="row">
            <input inputMode="numeric" placeholder="Min $" value={filters.minPrice}
              onChange={(e) => set('minPrice', e.target.value.replace(/\D/g, ''))} />
            <span className="muted">to</span>
            <input inputMode="numeric" placeholder="Max $" value={filters.maxPrice}
              onChange={(e) => set('maxPrice', e.target.value.replace(/\D/g, ''))} />
          </div>

          <label>Bedrooms</label>
          <div className="chips">
            {[['', 'Any'], ['studio', 'Studio'], ['1', '1+'], ['2', '2+'], ['3', '3+'], ['4', '4+']].map(([v, label]) => {
              const active = v === 'studio' ? filters.studioOnly : !filters.studioOnly && filters.minBeds === v
              return (
                <button key={label} className={active ? 'chip on' : 'chip'}
                  onClick={() => setFilters((f) => ({ ...f, studioOnly: v === 'studio', minBeds: v === 'studio' ? '' : v }))}>
                  {label}
                </button>
              )
            })}
          </div>

          <label>Bathrooms</label>
          <div className="chips">
            {[['', 'Any'], ['1', '1+'], ['1.5', '1.5+'], ['2', '2+']].map(([v, label]) => (
              <button key={label} className={filters.minBaths === v ? 'chip on' : 'chip'} onClick={() => set('minBaths', v)}>
                {label}
              </button>
            ))}
          </div>

          {meta && meta.property_types.length > 0 && (
            <>
              <label>Type</label>
              <div className="chips">
                {meta.property_types.map((t) => (
                  <button key={t} className={filters.propertyTypes.includes(t) ? 'chip on' : 'chip'}
                    onClick={() => toggle('propertyTypes', t)}>
                    {t}
                  </button>
                ))}
              </div>
            </>
          )}

          <label>Neighborhoods <span className="muted">(or click the map)</span></label>
          <select value="" onChange={(e) => e.target.value && toggle('neighborhoods', e.target.value)}>
            <option value="">Add a neighborhood…</option>
            {hoodNames.filter((n) => !filters.neighborhoods.includes(n)).map((n) => (
              <option key={n} value={n}>{n}</option>
            ))}
          </select>
          {filters.neighborhoods.length > 0 && (
            <div className="chips">
              {filters.neighborhoods.map((n) => (
                <button key={n} className="chip on" onClick={() => toggle('neighborhoods', n)}>
                  {n} ✕
                </button>
              ))}
            </div>
          )}

          <div className="row">
            <div className="grow">
              <label>Listed within</label>
              <select value={filters.postedWithinDays} onChange={(e) => set('postedWithinDays', e.target.value)}>
                <option value="">Any time</option>
                <option value="3">3 days</option>
                <option value="7">7 days</option>
                <option value="14">14 days</option>
                <option value="30">30 days</option>
              </select>
            </div>
            <div className="grow">
              <label>Sort</label>
              <select value={filters.sort} onChange={(e) => set('sort', e.target.value as Filters['sort'])}>
                <option value="price">Price: low → high</option>
                <option value="-price">Price: high → low</option>
                <option value="price_per_sqft">Best $/sqft</option>
                <option value="newest">Newest</option>
              </select>
            </div>
          </div>

          <button className="reset" onClick={() => setFilters(emptyFilters)}>Reset filters</button>
          <a className="external-search" href={craigslistSearchUrl(filters)} target="_blank" rel="noopener noreferrer"
            title="Opens Craigslist with your rent, bedroom and bathroom filters">
            Search Craigslist ↗
          </a>
        </section>

        <section className="summary">
          <strong>{listings.features.length}</strong> match{listings.features.length === 1 ? '' : 'es'}
          {median != null && <> · median {money(median)}</>}
          {loading && <span className="muted"> · updating…</span>}
        </section>

        <ul className="results">
          {listings.features.map(({ properties: p }) => (
            <li key={p.id} className={p.id === selectedId ? 'selected' : ''}
              onMouseEnter={() => setHoveredId(p.id)} onMouseLeave={() => setHoveredId(null)}
              onClick={() => setSelectedId(p.id)}>
              <div className="price">{money(p.price)}</div>
              <div className="meta">
                {bedBath(p)}
                {p.sqft ? ` · ${p.sqft.toLocaleString()} sqft` : ''}
                {p.price_per_sqft ? ` · $${p.price_per_sqft.toFixed(2)}/sqft` : ''}
              </div>
              <div className="addr">{p.address}</div>
              <div className="muted small">{[p.neighborhood, p.property_type].filter(Boolean).join(' · ')}</div>
              <SourceLink listing={p} />
            </li>
          ))}
        </ul>
      </aside>

      <main className="map-wrap">
        <MapView
          listings={listings}
          neighborhoods={neighborhoods}
          selectedNeighborhoods={filters.neighborhoods}
          onToggleNeighborhood={(n) => toggle('neighborhoods', n)}
          selectedId={selectedId}
          hoveredId={hoveredId}
          onSelectListing={setSelectedId}
          ppsfStops={ppsfStops}
        />
        <div className="legend">
          <div className="legend-title">Price per sqft</div>
          <div className="legend-bar" />
          <div className="legend-labels">
            <span>${ppsfStops[0].toFixed(2)}</span>
            <span>${ppsfStops[1].toFixed(2)}</span>
            <span>${ppsfStops[2].toFixed(2)}</span>
          </div>
        </div>
      </main>
    </div>
  )
}
