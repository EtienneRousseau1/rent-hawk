import * as maplibregl from 'maplibre-gl'
import type { GeoJSONSource, MapLayerMouseEvent, MapMouseEvent } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { useEffect, useRef } from 'react'
import { bedBath, money, sourceLink, type ListingProps, type Listings, type Neighborhoods } from './api'

// Free CARTO basemap, no API key needed. Fine for personal use.
const BASEMAP = 'https://basemaps.cartocdn.com/gl/positron-gl-style/style.json'
const SF_CENTER: [number, number] = [-122.4405, 37.7599]
// Keep the camera on San Francisco.
const SF_BOUNDS: [[number, number], [number, number]] = [
  [-122.62, 37.68],
  [-122.3, 37.84],
]

interface Props {
  listings: Listings
  neighborhoods: Neighborhoods | null
  selectedNeighborhoods: string[]
  onToggleNeighborhood: (name: string) => void
  selectedId: number | null
  hoveredId: number | null
  onSelectListing: (id: number | null) => void
  /** [cheap, typical, pricey] $/sqft stops for the color ramp */
  ppsfStops: [number, number, number]
}

export function MapView(props: Props) {
  const container = useRef<HTMLDivElement>(null)
  const map = useRef<maplibregl.Map | null>(null)
  const popup = useRef<maplibregl.Popup | null>(null)
  const loaded = useRef(false)
  // Event handlers registered once at load read the latest props through this ref.
  const latest = useRef(props)
  latest.current = props

  useEffect(() => {
    const m = new maplibregl.Map({
      container: container.current!,
      style: BASEMAP,
      center: SF_CENTER,
      zoom: 12,
      minZoom: 11,
      maxBounds: SF_BOUNDS,
      attributionControl: { compact: true },
    })
    map.current = m
    popup.current = new maplibregl.Popup({ closeButton: true, maxWidth: '280px', offset: 10 })
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right')

    m.on('load', () => {
      m.addSource('neighborhoods', {
        type: 'geojson',
        data: { type: 'FeatureCollection', features: [] },
        promoteId: 'name',
      })
      m.addLayer({
        id: 'hood-fill',
        type: 'fill',
        source: 'neighborhoods',
        paint: {
          'fill-color': [
            'case',
            ['boolean', ['feature-state', 'selected'], false], '#1f6feb',
            ['>', ['get', 'listing_count'], 0], '#8b949e',
            '#c9d1d9',
          ],
          'fill-opacity': [
            'case',
            ['boolean', ['feature-state', 'selected'], false], 0.22,
            ['boolean', ['feature-state', 'hover'], false], 0.18,
            0.06,
          ],
        },
      })
      m.addLayer({
        id: 'hood-line',
        type: 'line',
        source: 'neighborhoods',
        paint: {
          'line-color': ['case', ['boolean', ['feature-state', 'selected'], false], '#1f6feb', '#57606a'],
          'line-width': ['case', ['boolean', ['feature-state', 'selected'], false], 2, 0.8],
          'line-opacity': 0.7,
        },
      })
      m.addLayer({
        id: 'hood-label',
        type: 'symbol',
        source: 'neighborhoods',
        layout: {
          'text-field': ['get', 'name'],
          'text-size': 11,
          'text-font': ['Montserrat Medium', 'Open Sans Bold', 'Noto Sans Regular'],
          'text-max-width': 8,
        },
        paint: { 'text-color': '#57606a', 'text-halo-color': '#fff', 'text-halo-width': 1.2 },
      })

      m.addSource('listings', {
        type: 'geojson',
        data: { type: 'FeatureCollection', features: [] },
        promoteId: 'id',
      })
      m.addLayer({
        id: 'listing-dots',
        type: 'circle',
        source: 'listings',
        paint: {
          // Zoom must be the outermost expression; highlighted dots are drawn larger at every zoom.
          'circle-radius': [
            'interpolate', ['linear'], ['zoom'],
            11, ['case', ['any', ['boolean', ['feature-state', 'selected'], false], ['boolean', ['feature-state', 'hover'], false]], 8, 4],
            15, ['case', ['any', ['boolean', ['feature-state', 'selected'], false], ['boolean', ['feature-state', 'hover'], false]], 12, 8],
          ],
          'circle-color': '#888',
          'circle-stroke-color': [
            'case', ['boolean', ['feature-state', 'selected'], false], '#1f2328', '#fff',
          ],
          'circle-stroke-width': ['case', ['boolean', ['feature-state', 'selected'], false], 3, 1.5],
        },
      })

      // Neighborhood hover + click-to-filter
      let hoveredHood: string | null = null
      m.on('mousemove', 'hood-fill', (e: MapLayerMouseEvent) => {
        const name = e.features?.[0]?.properties?.name as string | undefined
        if (name === hoveredHood) return
        if (hoveredHood) m.setFeatureState({ source: 'neighborhoods', id: hoveredHood }, { hover: false })
        hoveredHood = name ?? null
        if (hoveredHood) m.setFeatureState({ source: 'neighborhoods', id: hoveredHood }, { hover: true })
      })
      m.on('mouseleave', 'hood-fill', () => {
        if (hoveredHood) m.setFeatureState({ source: 'neighborhoods', id: hoveredHood }, { hover: false })
        hoveredHood = null
      })
      m.on('click', (e: MapMouseEvent) => {
        // Listing dots take priority over the neighborhood underneath them.
        const dot = m.queryRenderedFeatures(e.point, { layers: ['listing-dots'] })[0]
        if (dot) {
          latest.current.onSelectListing(Number(dot.id))
          return
        }
        const hood = m.queryRenderedFeatures(e.point, { layers: ['hood-fill'] })[0]
        if (hood) latest.current.onToggleNeighborhood(hood.properties.name as string)
      })
      m.on('mouseenter', 'listing-dots', () => (m.getCanvas().style.cursor = 'pointer'))
      m.on('mouseleave', 'listing-dots', () => (m.getCanvas().style.cursor = ''))

      loaded.current = true
      syncData()
    })

    return () => {
      loaded.current = false
      m.remove()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function syncData() {
    const m = map.current
    if (!m || !loaded.current) return
    const { listings, neighborhoods, ppsfStops } = latest.current
    if (neighborhoods) (m.getSource('neighborhoods') as GeoJSONSource).setData(neighborhoods)
    ;(m.getSource('listings') as GeoJSONSource).setData(listings)
    // Interpolate stops must be strictly ascending, even when results are empty or all the same.
    const lo = ppsfStops[0]
    const mid = Math.max(ppsfStops[1], lo + 0.01)
    const hi = Math.max(ppsfStops[2], mid + 0.01)
    m.setPaintProperty('listing-dots', 'circle-color', [
      'case',
      ['==', ['get', 'price_per_sqft'], null], '#8b949e',
      ['interpolate', ['linear'], ['get', 'price_per_sqft'], lo, '#1a7f37', mid, '#d4a72c', hi, '#cf222e'],
    ])
  }

  // Push data changes to the map.
  useEffect(syncData, [props.listings, props.neighborhoods, props.ppsfStops])

  // Selected neighborhoods → feature state.
  useEffect(() => {
    const m = map.current
    if (!m || !loaded.current || !props.neighborhoods) return
    for (const f of props.neighborhoods.features) {
      const name = f.properties.name
      m.setFeatureState(
        { source: 'neighborhoods', id: name },
        { selected: props.selectedNeighborhoods.includes(name) },
      )
    }
  }, [props.selectedNeighborhoods, props.neighborhoods])

  // Hover/selection highlight on listing dots.
  useStateFlag(map, loaded, 'hover', props.hoveredId)
  useStateFlag(map, loaded, 'selected', props.selectedId)

  // Popup + fly to the selected listing.
  useEffect(() => {
    const m = map.current
    if (!m || !loaded.current) return
    const f = props.listings.features.find((x) => x.properties.id === props.selectedId)
    if (!f) {
      popup.current?.remove()
      return
    }
    const p = f.properties
    popup.current!.setLngLat([p.lng, p.lat]).setDOMContent(popupContent(p)).addTo(m)
    m.easeTo({ center: [p.lng, p.lat], zoom: Math.max(m.getZoom(), 14), duration: 500 })
  }, [props.selectedId, props.listings])

  return <div ref={container} className="map" />
}

function useStateFlag(
  map: React.RefObject<maplibregl.Map | null>,
  loaded: React.RefObject<boolean>,
  key: string,
  id: number | null,
) {
  useEffect(() => {
    const m = map.current
    if (!m || !loaded.current || id == null) return
    m.setFeatureState({ source: 'listings', id }, { [key]: true })
    return () => {
      if (loaded.current && m.getSource('listings')) m.setFeatureState({ source: 'listings', id }, { [key]: false })
    }
  }, [map, loaded, key, id])
}

function popupContent(p: ListingProps): HTMLElement {
  const el = document.createElement('div')
  el.className = 'popup'
  const line = (cls: string, text: string) => {
    const d = document.createElement('div')
    d.className = cls
    d.textContent = text
    el.appendChild(d)
  }
  line('popup-price', `${money(p.price)}/mo`)
  line('popup-meta', `${bedBath(p)}${p.sqft ? ` · ${p.sqft.toLocaleString()} sqft` : ''}`)
  if (p.price_per_sqft) line('popup-meta', `$${p.price_per_sqft.toFixed(2)}/sqft`)
  line('popup-addr', p.address ?? '')
  line('popup-meta', [p.neighborhood, p.property_type, p.source].filter(Boolean).join(' · '))
  if (p.posted_at) line('popup-meta', `Listed ${new Date(p.posted_at).toLocaleDateString()}`)
  const link = sourceLink(p)
  if (link) {
    const a = document.createElement('a')
    a.className = 'source-link'
    a.href = link.href
    a.target = '_blank'
    a.rel = 'noopener noreferrer'
    a.textContent = `View on ${link.site} ↗`
    el.appendChild(a)
  }
  return el
}
