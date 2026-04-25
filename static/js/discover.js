/**
 * discover.js — AgriDirect Farm Discovery Map Engine
 * ====================================================
 * Responsibilities:
 *   • Mapbox GL JS map init + style toggle (streets ↔ satellite)
 *   • Geolocation consent flow with graceful degradation
 *   • ZIP / address fallback via /geo/geocode
 *   • Address autocomplete for the address input
 *   • /geo/nearby-farmers API call with all filter params
 *   • Custom farm markers with popups (loaded from /geo/farm/:id)
 *   • Pulsing user-location dot
 *   • Sidebar ↔ map two-way sync (click card → flyTo, click marker → highlight card)
 *   • Filter changes → debounced re-query
 *   • Sort tabs (distance / rating / products)
 *   • Bounding box fit after results load
 *   • "Get Directions" deep-link to Google Maps
 *   • Responsive layout handling
 *
 * Config injected from the Jinja template via window.AGRI_CONFIG:
 *   mapboxToken   : string
 *   apiBase       : '/geo'
 *   hasToken      : boolean
 */

'use strict';

(function () {
  /* ── Config ──────────────────────────────────────────────────── */
  const CFG = window.AGRI_CONFIG || {};
  const API  = CFG.apiBase || '/geo';
  const HAS_TOKEN = Boolean(CFG.mapboxToken);

  /* ── State ───────────────────────────────────────────────────── */
  let map         = null;
  let userMarker  = null;
  let farmMarkers = [];   // [{marker, profileId}]
  let userLat     = null;
  let userLng     = null;
  let activeCard  = null;   // currently highlighted profile_id
  let currentSort = 'distance';
  let loadTimer   = null;   // debounce handle
  let isSatellite = false;

  /* ── DOM refs ────────────────────────────────────────────────── */
  const mapEl      = document.getElementById('discover-map');
  const farmList   = document.getElementById('farmList');
  const statusDot  = document.getElementById('statusDot');
  const statusText = document.getElementById('statusText');
  const radiusSel  = document.getElementById('filterRadius');
  const catSel     = document.getElementById('filterCategory');
  const ratingSel  = document.getElementById('filterRating');
  const priceSel   = document.getElementById('filterPrice');
  const sortBtns   = document.querySelectorAll('.sort-tab');
  const zipInput   = document.getElementById('zipInput');
  const locateBtn  = document.getElementById('locateBtn');
  const geocodeBtn = document.getElementById('geocodeBtn');
  const styleBtn   = document.getElementById('styleToggleBtn');

  /* ── Map Init ────────────────────────────────────────────────── */
  function initMap() {
    if (!HAS_TOKEN) {
      mapEl.innerHTML = `
        <div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;gap:12px;color:var(--gray-500);padding:24px;text-align:center;">
          <i class="ph ph-map" style="font-size:52px;opacity:0.25;"></i>
          <p style="font-size:14px;"><strong>Mapbox not configured</strong></p>
          <p style="font-size:13px;">Add <code>MAPBOX_PUBLIC_TOKEN</code> to your <code>.env</code> file.<br/>
             Farm list and filters still work in the sidebar →</p>
          <a href="https://mapbox.com" target="_blank" class="btn btn-outline btn-sm" style="margin-top:8px;">
            Get a free token
          </a>
        </div>`;
      setStatus('no-token', 'Map unavailable — using sidebar');
      return;
    }

    mapboxgl.accessToken = CFG.mapboxToken;
    map = new mapboxgl.Map({
      container: 'discover-map',
      style:     'mapbox://styles/mapbox/light-v11',
      center:    [-97.13, 33.21],   // Denton TX default
      zoom:      9,
      attributionControl: false,
    });

    map.addControl(new mapboxgl.AttributionControl({ compact: true }), 'bottom-left');
    map.addControl(new mapboxgl.NavigationControl({ showCompass: true }), 'bottom-right');
    map.addControl(new mapboxgl.ScaleControl({ unit: 'imperial' }), 'bottom-left');
  }

  /* ── Status helpers ──────────────────────────────────────────── */
  function setStatus(state, text) {
    if (statusDot)  { statusDot.className = `map-status-dot ${state}`; }
    if (statusText) { statusText.textContent = text; }
  }

  /* ── Geolocation flow ────────────────────────────────────────── */
  function requestLocation() {
    setStatus('locating', 'Requesting your location…');
    locateBtn.disabled = true;
    locateBtn.innerHTML = '<i class="ph ph-spinner"></i>';

    if (!navigator.geolocation) {
      setStatus('error', 'Geolocation not supported by your browser.');
      locateBtn.disabled = false;
      locateBtn.innerHTML = '<i class="ph ph-map-pin"></i>';
      return;
    }

    navigator.geolocation.getCurrentPosition(
      (pos) => {
        userLat = pos.coords.latitude;
        userLng = pos.coords.longitude;
        locateBtn.disabled = false;
        locateBtn.innerHTML = '<i class="ph ph-arrows-clockwise"></i>';
        setStatus('found', 'Location found');
        placeUserMarker(userLat, userLng);
        if (map) map.flyTo({ center: [userLng, userLat], zoom: 11, duration: 1200 });
        loadFarmers();
      },
      (err) => {
        locateBtn.disabled = false;
        locateBtn.innerHTML = '<i class="ph ph-map-pin"></i>';
        const msg = err.code === 1
          ? 'Location access denied. Use ZIP code below.'
          : 'Could not detect your location. Use ZIP code below.';
        setStatus('error', msg);
      },
      { timeout: 10000, enableHighAccuracy: false }
    );
  }

  /* ── ZIP / address fallback ──────────────────────────────────── */
  async function geocodeZip() {
    const q = zipInput ? zipInput.value.trim() : '';
    if (!q) return;

    geocodeBtn.disabled = true;
    setStatus('locating', `Looking up "${q}"…`);

    // Demo zip codes that work offline
    const DEMO = {
      '76201': [33.2148, -97.1331],
      '76205': [33.1981, -97.0641],
      '75067': [33.0462, -97.0072],
      '75034': [33.1506, -96.8236],
    };

    if (DEMO[q]) {
      [userLat, userLng] = DEMO[q];
      setStatus('found', `Using demo coords for ${q}`);
      afterGeocode();
      return;
    }

    try {
      const res  = await fetch(`${API}/geocode?q=${encodeURIComponent(q)}`);
      const data = await res.json();
      if (data.result) {
        userLat = data.result.lat;
        userLng = data.result.lng;
        setStatus('found', data.result.place_name);
        afterGeocode();
      } else {
        setStatus('error', `"${q}" not found. Try a ZIP code.`);
      }
    } catch (e) {
      setStatus('error', 'Geocoding failed. Check your internet connection.');
    } finally {
      geocodeBtn.disabled = false;
    }
  }

  function afterGeocode() {
    placeUserMarker(userLat, userLng);
    if (map) map.flyTo({ center: [userLng, userLat], zoom: 11, duration: 1000 });
    loadFarmers();
  }

  /* ── User location marker ────────────────────────────────────── */
  function placeUserMarker(lat, lng) {
    if (!map) return;
    if (userMarker) userMarker.remove();
    const el = document.createElement('div');
    el.className = 'user-marker';
    userMarker = new mapboxgl.Marker(el)
      .setLngLat([lng, lat])
      .setPopup(new mapboxgl.Popup({ offset: 20 }).setHTML('<strong>📍 You are here</strong>'))
      .addTo(map);
  }

  /* ── Load farmers from API ───────────────────────────────────── */
  function loadFarmers() {
    if (!userLat || !userLng) return;
    clearTimeout(loadTimer);
    loadTimer = setTimeout(_doLoad, 120);   // 120ms debounce
  }

  async function _doLoad() {
    showSkeletons();

    const params = new URLSearchParams({
      lat:         userLat,
      lng:         userLng,
      radius_km:   radiusSel  ? radiusSel.value  : 50,
      category_id: catSel    ? catSel.value     : '',
      min_rating:  ratingSel ? ratingSel.value  : 0,
      max_price:   priceSel  ? priceSel.value   : '',
      sort_by:     currentSort,
    });

    // Remove empty params
    [...params.entries()].forEach(([k, v]) => { if (!v) params.delete(k); });

    try {
      const res  = await fetch(`${API}/nearby-farmers?${params}`, { credentials: 'include' });
      if (res.status === 401) { window.location.href = '/auth/login'; return; }
      const data = await res.json();
      renderFarmers(data.farmers || [], data.bounds);
    } catch (e) {
      farmList.innerHTML = `
        <div class="discover-empty">
          <div class="discover-empty-icon">⚠️</div>
          <div class="discover-empty-title">Network error</div>
          <div class="discover-empty-text">Could not load farm data. Check your connection.</div>
        </div>`;
    }
  }

  /* ── Render farm list + markers ──────────────────────────────── */
  function renderFarmers(farmers, bounds) {
    // Clear old markers
    farmMarkers.forEach(({ marker }) => marker.remove());
    farmMarkers = [];

    // Update results bar
    const bar = document.getElementById('resultsCount');
    if (bar) bar.textContent = `${farmers.length} farm${farmers.length !== 1 ? 's' : ''} found`;

    if (!farmers.length) {
      farmList.innerHTML = `
        <div class="discover-empty">
          <div class="discover-empty-icon">🔍</div>
          <div class="discover-empty-title">No farms found</div>
          <div class="discover-empty-text">
            Try increasing the radius, removing filters,<br/>or exploring a different area.
          </div>
        </div>`;
      return;
    }

    farmList.innerHTML = '';
    farmers.forEach((f, i) => {
      farmList.appendChild(buildFarmCard(f));
      if (map) buildMarker(f, i);
    });

    // Fit map to bounds
    if (map && bounds) {
      map.fitBounds([bounds.sw, bounds.ne], {
        padding: 60,
        maxZoom: 13,
        duration: 900,
      });
    }
  }

  /* ── Build sidebar card ──────────────────────────────────────── */
  function buildFarmCard(f) {
    const card = document.createElement('div');
    card.className = `farm-card${f.is_accepting_orders ? '' : ' paused'}`;
    card.dataset.profileId = f.profile_id;

    const imgSrc = f.image_url ||
      'https://images.unsplash.com/photo-1500937386664-56d1dfef3854?w=100&h=100&fit=crop&q=60';

    const stars = '⭐'.repeat(Math.round(f.rating_avg)).padEnd(5, '☆').slice(0, 5);

    const chipsHtml = f.top_products.map(p => `
      <div class="product-chip" title="${p.name} — $${p.price}/${p.unit}">
        <img src="${p.image_url || 'https://images.unsplash.com/photo-1542838132-92c53300491e?w=40&h=40&fit=crop'}"
             onerror="this.src='https://images.unsplash.com/photo-1542838132-92c53300491e?w=40&h=40&fit=crop'"
             alt="${p.name}" />
        ${p.name}
        <span class="product-chip-price">$${p.price.toFixed(2)}</span>
      </div>
    `).join('');

    card.innerHTML = `
      <div class="farm-card-header">
        <img class="farm-card-img"
             src="${imgSrc}"
             onerror="this.src='https://images.unsplash.com/photo-1500937386664-56d1dfef3854?w=100&h=100&fit=crop'"
             alt="${f.farm_name}" />
        <div class="farm-card-body">
          <div class="farm-card-name">${f.farm_name}</div>
          <div class="farm-card-addr">${f.address_text || ''}</div>
          <div class="farm-card-meta">
            <span class="farm-dist"><i class="ph ph-map-pin"></i> ${f.distance_km} km</span>
            <span class="farm-rating">${f.rating_avg.toFixed(1)} ⭐</span>
            <span class="farm-products-count">${f.product_count} products</span>
            <span class="farm-compass">${f.compass_dir}</span>
          </div>
        </div>
      </div>
      ${chipsHtml ? `<div class="farm-products-strip">${chipsHtml}</div>` : ''}
      <div class="farm-card-footer">
        <span class="farm-card-status ${f.is_accepting_orders ? 'open' : 'closed'}">
          ${f.is_accepting_orders ? '● Accepting orders' : '● Not accepting'}
        </span>
        <a href="/buyer/farm/${f.profile_id}" class="btn btn-primary btn-sm"
           onclick="event.stopPropagation();">
          View Farm →
        </a>
      </div>`;

    card.addEventListener('click', () => {
      activateFarm(f.profile_id, f.latitude, f.longitude);
    });

    return card;
  }

  /* ── Build Mapbox marker ─────────────────────────────────────── */
  function buildMarker(f, index) {
    const el = document.createElement('div');
    el.className = 'farm-marker';
    el.innerHTML = `<div class="farm-marker-inner${f.is_accepting_orders ? '' : ' paused'}"></div>`;
    el.dataset.profileId = f.profile_id;
    el.title = f.farm_name;

    const popup = new mapboxgl.Popup({
      offset: 30,
      closeButton: true,
      maxWidth: '300px',
    }).setHTML(buildPopupHTML(f));

    const marker = new mapboxgl.Marker(el)
      .setLngLat([f.longitude, f.latitude])
      .setPopup(popup)
      .addTo(map);

    // Marker click → sync sidebar + open popup
    el.addEventListener('click', () => {
      activateFarm(f.profile_id, f.latitude, f.longitude, false);
    });

    // Popup open → load full farm detail lazily
    marker.getPopup().on('open', () => {
      loadPopupDetail(f.profile_id);
    });

    farmMarkers.push({ marker, profileId: f.profile_id, el });
  }

  function buildPopupHTML(f) {
    const imgSrc = f.image_url ||
      'https://images.unsplash.com/photo-1500937386664-56d1dfef3854?w=300&h=110&fit=crop';
    const catTags = (f.categories || []).slice(0, 4).map(
      c => `<span class="popup-cat-tag">${c}</span>`
    ).join('');

    return `
      <img class="popup-farm-img"
           src="${imgSrc}"
           onerror="this.src='https://images.unsplash.com/photo-1500937386664-56d1dfef3854?w=300&h=110&fit=crop'"
           alt="${f.farm_name}" />
      <div class="popup-body">
        <div class="popup-name">${f.farm_name}</div>
        <div class="popup-meta">
          <span class="popup-dist"><i class="ph ph-map-pin"></i> ${f.distance_km} km</span>
          <span class="popup-rating">${f.rating_avg.toFixed(1)} ⭐</span>
          <span class="popup-products">${f.product_count} items</span>
        </div>
        ${catTags ? `<div class="popup-cats">${catTags}</div>` : ''}
        <div class="popup-actions">
          <a href="/buyer/farm/${f.profile_id}" class="popup-btn popup-btn-primary">
            Shop This Farm
          </a>
          <button class="popup-btn popup-btn-ghost"
                  onclick="window.open('https://www.google.com/maps/dir/?api=1&destination=${f.latitude},${f.longitude}', '_blank')">
            <i class="ph ph-navigation-arrow"></i> Directions
          </button>
        </div>
      </div>`;
  }

  async function loadPopupDetail(profileId) {
    // Optionally enrich popup with live DB data — useful for showing current stock
    try {
      const res  = await fetch(`${API}/farm/${profileId}`, { credentials: 'include' });
      if (!res.ok) return;
      // Detail loaded — could update popup content here if needed
    } catch {}
  }

  /* ── Activate farm (card + marker sync) ──────────────────────── */
  function activateFarm(profileId, lat, lng, flyToMarker = true) {
    // Deactivate previous
    if (activeCard) {
      const prev = farmList.querySelector(`[data-profile-id="${activeCard}"]`);
      if (prev) prev.classList.remove('active');
      const prevMarker = farmMarkers.find(m => m.profileId === activeCard);
      if (prevMarker) prevMarker.el.classList.remove('active');
    }

    activeCard = profileId;

    // Highlight card
    const card = farmList.querySelector(`[data-profile-id="${profileId}"]`);
    if (card) {
      card.classList.add('active');
      card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    // Highlight marker
    const mObj = farmMarkers.find(m => m.profileId === profileId);
    if (mObj) {
      mObj.el.classList.add('active');
      if (flyToMarker && map) {
        map.flyTo({ center: [lng, lat], zoom: Math.max(map.getZoom(), 13), duration: 700 });
        setTimeout(() => mObj.marker.togglePopup(), 750);
      }
    }
  }

  /* ── Sort tabs ───────────────────────────────────────────────── */
  function initSortTabs() {
    sortBtns.forEach(btn => {
      btn.addEventListener('click', () => {
        sortBtns.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        currentSort = btn.dataset.sort;
        loadFarmers();
      });
    });
  }

  /* ── Filter change listeners (debounced) ─────────────────────── */
  function initFilters() {
    [radiusSel, catSel, ratingSel, priceSel].forEach(el => {
      if (el) el.addEventListener('change', loadFarmers);
    });
  }

  /* ── Style toggle (streets ↔ satellite) ──────────────────────── */
  function toggleStyle() {
    if (!map) return;
    isSatellite = !isSatellite;
    map.setStyle(
      isSatellite
        ? 'mapbox://styles/mapbox/satellite-streets-v12'
        : 'mapbox://styles/mapbox/light-v11'
    );
    if (styleBtn) {
      styleBtn.classList.toggle('active', isSatellite);
      styleBtn.title = isSatellite ? 'Switch to street view' : 'Switch to satellite';
    }
    // Re-add markers after style load
    map.once('style.load', () => {
      farmMarkers.forEach(({ marker }) => marker.addTo(map));
      if (userMarker) userMarker.addTo(map);
    });
  }

  /* ── Skeleton loading state ──────────────────────────────────── */
  function showSkeletons() {
    farmList.innerHTML = [1,2,3].map(() => `
      <div class="skeleton-card">
        <div style="display:flex;gap:12px;margin-bottom:10px;">
          <div class="skeleton-line" style="width:54px;height:54px;border-radius:8px;flex-shrink:0;"></div>
          <div style="flex:1;">
            <div class="skeleton-line" style="width:70%;"></div>
            <div class="skeleton-line" style="width:50%;"></div>
            <div class="skeleton-line" style="width:80%;"></div>
          </div>
        </div>
        <div class="skeleton-line" style="width:100%;height:28px;border-radius:20px;"></div>
      </div>`).join('');
  }

  /* ── Address autocomplete (farm profile page) ─────────────────── */
  function initAddressAutocomplete(inputEl) {
    if (!inputEl || !HAS_TOKEN) return;
    let acTimer = null;
    const dropdown = document.createElement('div');
    dropdown.style.cssText = `
      position:absolute; top:100%; left:0; right:0; z-index:50;
      background:white; border:1.5px solid var(--blue-200);
      border-radius:10px; box-shadow:var(--shadow-md);
      margin-top:4px; overflow:hidden; display:none;`;
    inputEl.parentElement.style.position = 'relative';
    inputEl.parentElement.appendChild(dropdown);

    inputEl.addEventListener('input', () => {
      clearTimeout(acTimer);
      acTimer = setTimeout(async () => {
        const q = inputEl.value.trim();
        if (q.length < 2) { dropdown.style.display = 'none'; return; }
        const params = new URLSearchParams({ q });
        if (userLat) { params.append('lat', userLat); params.append('lng', userLng); }
        const res  = await fetch(`${API}/autocomplete?${params}`, { credentials: 'include' });
        const data = await res.json();
        const sugg = data.suggestions || [];
        if (!sugg.length) { dropdown.style.display = 'none'; return; }
        dropdown.innerHTML = sugg.map((s, i) => `
          <div data-idx="${i}" style="padding:10px 14px; cursor:pointer; font-size:13px;
               border-bottom:1px solid var(--gray-100); transition:background 0.1s;"
               onmouseenter="this.style.background='var(--blue-50)'"
               onmouseleave="this.style.background=''"
               onclick="window._acSelect(${s.lat}, ${s.lng}, '${s.place_name.replace(/'/g,"\\'")}')">
            <i class="ph ph-map-pin" style="color:var(--blue-500);margin-right:6px;"></i>
            ${s.place_name}
          </div>`).join('');
        dropdown.style.display = 'block';
        window._acSelect = (lat, lng, name) => {
          inputEl.value = name;
          dropdown.style.display = 'none';
          // Fill hidden lat/lng inputs if present
          const latInput = document.getElementById('lat_input');
          const lngInput = document.getElementById('lng_input');
          if (latInput) latInput.value = lat.toFixed(6);
          if (lngInput) lngInput.value = lng.toFixed(6);
        };
      }, 250);
    });
    document.addEventListener('click', e => {
      if (!dropdown.contains(e.target) && e.target !== inputEl) {
        dropdown.style.display = 'none';
      }
    });
  }

  /* ── Init ────────────────────────────────────────────────────── */
  function init() {
    initMap();
    initSortTabs();
    initFilters();

    if (locateBtn)  locateBtn.addEventListener('click', requestLocation);
    if (geocodeBtn) geocodeBtn.addEventListener('click', geocodeZip);
    if (zipInput)   zipInput.addEventListener('keydown', e => e.key === 'Enter' && geocodeZip());
    if (styleBtn)   styleBtn.addEventListener('click', toggleStyle);

    // Address autocomplete on the farmer profile page
    const addrInput = document.getElementById('addressAutocomplete');
    if (addrInput) initAddressAutocomplete(addrInput);

    setStatus('', 'Share your location to discover nearby farms');
  }

  /* ── Run ─────────────────────────────────────────────────────── */
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  // Expose for inline onclick in templates
  window.AgriDiscover = { requestLocation, geocodeZip, toggleStyle, activateFarm };

})();
