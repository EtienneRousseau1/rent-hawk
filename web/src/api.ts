import type { FeatureCollection, MultiPolygon, Point, Polygon } from 'geojson'

export interface ListingProps {
  id: number
  source: string
  url: string
  title: string | null
  price: number | null
  beds: number | null
  baths: number | null
  sqft: number | null
  price_per_sqft: number | null
  address: string | null
  neighborhood: string | null
  zip_code: string | null
  property_type: string | null
  lat: number
  lng: number
  posted_at: string | null
  last_seen_at: string
}

export interface NeighborhoodProps {
  name: string
  listing_count: number
  median_price: number | null
}

export interface Meta {
  total_active: number
  price_min: number | null
  price_max: number | null
  property_types: string[]
  sources: string[]
  outside_sf: number
}

export interface Filters {
  minPrice: string
  maxPrice: string
  minBeds: string // '' = any, '0' = studio only handled via maxBeds
  studioOnly: boolean
  minBaths: string
  propertyTypes: string[]
  neighborhoods: string[]
  postedWithinDays: string
  sort: 'price' | '-price' | 'price_per_sqft' | 'newest'
}

export const emptyFilters: Filters = {
  minPrice: '',
  maxPrice: '',
  minBeds: '',
  studioOnly: false,
  minBaths: '',
  propertyTypes: [],
  neighborhoods: [],
  postedWithinDays: '',
  sort: 'price',
}

export type Listings = FeatureCollection<Point, ListingProps>
export type Neighborhoods = FeatureCollection<Polygon | MultiPolygon, NeighborhoodProps>

async function get<T>(path: string): Promise<T> {
  const res = await fetch(path)
  if (!res.ok) throw new Error(`${path} → ${res.status}`)
  return res.json()
}

export function fetchListings(f: Filters, signal?: AbortSignal): Promise<Listings> {
  const q = new URLSearchParams({ sort: f.sort, limit: '2000' })
  if (f.minPrice) q.set('min_price', f.minPrice)
  if (f.maxPrice) q.set('max_price', f.maxPrice)
  if (f.studioOnly) q.set('max_beds', '0')
  else if (f.minBeds) q.set('min_beds', f.minBeds)
  if (f.minBaths) q.set('min_baths', f.minBaths)
  if (f.postedWithinDays) q.set('posted_within_days', f.postedWithinDays)
  f.propertyTypes.forEach((t) => q.append('property_type', t))
  f.neighborhoods.forEach((n) => q.append('neighborhood', n))
  return fetch(`/api/listings?${q}`, { signal }).then((r) => {
    if (!r.ok) throw new Error(`/api/listings → ${r.status}`)
    return r.json()
  })
}

export const fetchNeighborhoods = () => get<Neighborhoods>('/api/neighborhoods')
export const fetchMeta = () => get<Meta>('/api/meta')

export const money = (n: number | null | undefined) =>
  n == null ? '—' : n.toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 })

// Sources whose `url` is a real public page. RentCast is an API with no listing pages, and fake data links nowhere.
const LINKABLE_SOURCES = new Set(['appfolio'])

/** The original listing page and its site name, or null if there is no page to open. */
export function sourceLink(p: Pick<ListingProps, 'source' | 'url'>): { href: string; site: string } | null {
  if (!LINKABLE_SOURCES.has(p.source) || !URL.canParse(p.url)) return null
  const url = new URL(p.url)
  return url.protocol === 'https:' ? { href: url.href, site: url.hostname } : null
}

/**
 * Craigslist's SF apartment search with the current filters applied. This is only a link for the user to open:
 * Craigslist's terms ban collecting its content, so we never fetch it. Neighborhood, type and sort don't carry over.
 */
export function craigslistSearchUrl(f: Filters): string {
  const url = new URL('https://sfbay.craigslist.org/search/sfc/apa')
  const q = url.searchParams
  if (f.minPrice) q.set('min_price', f.minPrice)
  if (f.maxPrice) q.set('max_price', f.maxPrice)
  if (f.studioOnly) q.set('max_bedrooms', '0')
  else if (f.minBeds) q.set('min_bedrooms', f.minBeds)
  // Craigslist only takes whole bathrooms; round down so 1.5+ doesn't hide matches.
  if (f.minBaths) q.set('min_bathrooms', String(Math.floor(Number(f.minBaths))))
  return url.href
}

export const bedBath = (p: Pick<ListingProps, 'beds' | 'baths'>) =>
  `${p.beds === 0 ? 'Studio' : p.beds == null ? '?' : `${p.beds} bd`} · ${p.baths ?? '?'} ba`
