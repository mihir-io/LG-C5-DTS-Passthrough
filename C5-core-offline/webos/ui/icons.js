'use strict';
// One 24-unit outline set, sized for a TV viewing distance.
const icons = {
  overview:'<rect x="3" y="3" width="7" height="7" rx="1.7"/><rect x="14" y="3" width="7" height="7" rx="1.7"/><rect x="3" y="14" width="7" height="7" rx="1.7"/><rect x="14" y="14" width="7" height="7" rx="1.7"/>',
  startup:'<path d="M12 2v9M6 5.5a9 9 0 1 0 12 0"/>',
  diagnostics:'<path d="M1.5 12h5l3.3-9 4.6 18 3.3-9h4.8"/>',
  manage:'<circle cx="8" cy="6" r="2.3"/><circle cx="16" cy="12" r="2.3"/><circle cx="8" cy="18" r="2.3"/><path d="M3 6h2.5m5 0H21M3 12h10.5m5 0H21M3 18h2.5m5 0H21"/>',
  about:'<circle cx="12" cy="12" r="9.2"/><path d="M12 11v5M12 7.8v.1"/>',
  tv:'<rect x="2" y="4" width="20" height="14" rx="2"/><path d="M8 21h8"/>',
  close:'<path d="M5 5l14 14M19 5L5 19"/>',
  right:'<path d="M9 5l7 7-7 7"/>',
  back:'<path d="M15 5l-7 7 7 7"/>',
  install:'<path d="M12 3v12m-5-5 5 5 5-5M3 15v3q0 3 3 3h12q3 0 3-3v-3"/>',
  ok:'<path d="M5 12l4.5 4.5L19 7"/>',
  check:'<circle cx="12" cy="12" r="9.3"/><path d="m8 12 3 3 5-6"/>',
  audio:'<path d="M3 10v4M7.5 6v12M12 2v20M16.5 7v10M21 10v4"/>',
  port:'<path d="M3.5 6h17Q22 6 22 7.5V13l-4 5H6l-4-5V7.5Q2 6 3.5 6ZM6 10h12M9 13h6"/>',
  standby:'<path d="M20 16.5A9 9 0 0 1 7.5 4 9.2 9.2 0 1 0 20 16.5Z"/>',
  alert:'<circle cx="12" cy="12" r="9.2"/><path d="M12 7v5.6M12 16v.2"/>',
  refresh:'<path d="M20 9A8.5 8.5 0 1 0 20 15M20 4v5h-5"/>',
  page:'<path d="M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h4"/>',
  restore:'<path d="M4 4v6h6M4 10a8.5 8.5 0 1 1 1 8M12 8v5l3 2"/>',
  bin:'<path d="M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/>',
  shield:'<path d="m12 2 8 3v6c0 5-3 9-8 11-5-2-8-6-8-11V5zM8 12l3 3 5-6"/>',
  qr:'<path d="M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h3v3h4v4M14 21v-1M21 14h.1"/>',
  play:'<path d="M6 4l14 8-14 8z"/>',
  box:'<path d="m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10M7.5 4.5l9 5"/>',
  server:'<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M7 6.5h1m-1 11h1m4-11h5m-5 11h5"/>',
  list:'<path d="M4 6h.1M4 12h.1M4 18h.1M9 6h11M9 12h11M9 18h11"/>'
};
function icon(name) {
  return '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+icons[name]+'</svg>';
}
