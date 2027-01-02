// Store the preferred theme on this device only; no server or database writes.
const themeKey = 'speedcamera-theme';
const themeButtons = {light: document.querySelector('#theme-light'), dark: document.querySelector('#theme-dark')};
function setTheme(theme, remember = false) {
  const selected = theme === 'light' ? 'light' : 'dark';
  document.documentElement.dataset.theme = selected;
  for (const [name, button] of Object.entries(themeButtons)) {
    button.setAttribute('aria-pressed', String(name === selected));
  }
  if (remember) {
    try { localStorage.setItem(themeKey, selected); } catch { /* Theme still works without storage. */ }
  }
}
let savedTheme = null;
try { savedTheme = localStorage.getItem(themeKey); } catch { /* Keep dark as default. */ }
setTheme(savedTheme);
for (const [name, button] of Object.entries(themeButtons)) {
  button.addEventListener('click', () => setTheme(name, true));
}

let videoQueueBusy = false;
async function loadVideoQueue() {
  if (videoQueueBusy) return;
  videoQueueBusy = true;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  const count = document.getElementById('video-queue-count');
  const note = document.getElementById('video-queue-note');
  try {
    const response = await fetch('/video-queue', {cache:'no-store', signal:controller.signal});
    if (!response.ok) throw new Error('Teller niet bereikbaar');
    const data = await response.json();
    if (Number.isSafeInteger(data.pending) && data.pending >= 0) {
      count.textContent = data.pending.toLocaleString('nl-NL');
      note.textContent = data.pending === 0 ? 'Wachtrij leeg' : '';
    } else {
      count.textContent = '—';
      note.textContent = data.updated === null ? 'Teller laden…' : 'Tijdelijk niet beschikbaar';
    }
  } catch {
    count.textContent = '—';
    note.textContent = 'Tijdelijk niet beschikbaar';
  } finally {
    clearTimeout(timeout);
    videoQueueBusy = false;
  }
}
loadVideoQueue();
setInterval(() => { if (!document.hidden) loadVideoQueue(); }, 15000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) loadVideoQueue(); });

const adminMode = Boolean(document.getElementById('logout'));
const loginDialog = document.getElementById('login-dialog');
const loginForm = document.getElementById('login-form');
const loginMessage = document.getElementById('login-message');
const passwordField = document.getElementById('admin-password');

async function adminRequest(path, options = {}) {
  const response = await fetch('/admin/' + path, {cache:'no-store', ...options});
  if (response.status === 401) {
    window.location.replace('/#beheer');
    throw new Error('Je beheersessie is verlopen.');
  }
  return response;
}

if (!adminMode) {
  function checkLoginLink() {
    if (['#beheer', '#setup', '#system', '#youtube'].includes(window.location.hash)) {
      history.replaceState(null, '', '/');
      if (!loginDialog.open) loginDialog.showModal();
      passwordField.focus();
    }
  }
  window.addEventListener('hashchange', checkLoginLink);
  checkLoginLink();
  document.getElementById('login-cancel').onclick = () => loginDialog.close();
  loginDialog.addEventListener('close', () => {
    loginForm.reset();
    loginMessage.textContent = '';
  });
  document.getElementById('login-transport').hidden = location.protocol === 'https:';
  loginForm.addEventListener('submit', async event => {
    event.preventDefault();
    const submit = document.getElementById('login-submit');
    if (submit.disabled) return;
    submit.disabled = true;
    loginMessage.textContent = 'Bezig met inloggen…';
    try {
      const body = JSON.stringify({password: passwordField.value});
      passwordField.value = '';
      const response = await fetch('/admin/login', {
        method:'POST', headers:{'Content-Type':'application/json'}, cache:'no-store', body
      });
      const result = await response.json();
      if (!response.ok) {
        loginMessage.textContent = result.message || 'Inloggen mislukt.';
        passwordField.focus();
        return;
      }
      window.location.replace('/admin/');
    } catch {
      loginMessage.textContent = 'Inloggen mislukt. Controleer de verbinding.';
    } finally {
      submit.disabled = false;
    }
  });
} else {
  document.getElementById('admin-link').hidden = true;
  window.addEventListener('pageshow', event => { if (event.persisted) window.location.reload(); });
  document.getElementById('logout').onclick = async () => {
    try {
      const response = await adminRequest('logout', {method:'POST'});
      if (!response.ok) throw new Error();
      window.location.replace('/');
    } catch {
      document.getElementById('logout-message').textContent = 'Uitloggen mislukt. Probeer het opnieuw.';
    }
  };
}

if (adminMode) {
  const ytStatus = document.getElementById('youtube-status');
  const ytToggle = document.getElementById('youtube-toggle');
  const ytConnect = document.getElementById('youtube-connect');
  const ytFile = document.getElementById('youtube-token');
  let ytEnabled = false;
  function showYouTube(data) {
    ytEnabled = data.enabled;
    ytToggle.disabled = !data.linked;
    ytToggle.textContent = data.enabled ? 'Uploads pauzeren' : 'Uploads aanzetten';
    ytStatus.textContent = `${data.linked ? 'Koppelbestand opgeslagen.' : 'Google-koppeling nodig.'} ${data.message} ${data.done} gereed · ${data.pending} in de wachtrij.`;
    const list = document.getElementById('youtube-recent');
    list.replaceChildren();
    for (const row of data.recent) {
      const item = document.createElement('li');
      const link = document.createElement('a');
      link.href = 'https://www.youtube.com/watch?v=' + encodeURIComponent(row.video);
      link.target = '_blank'; link.rel = 'noopener';
      link.textContent = row.done ? 'Video in Koningstraat bekijken' : 'Video bekijken — preview of afspeellijst volgt';
      item.append(link);
      if (row.error) item.append(document.createTextNode(' · ' + row.error));
      list.append(item);
    }
  }
  async function youtubeRequest(path = 'youtube', value) {
    const options = value === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(value)};
    const response = await adminRequest(path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || 'YouTube niet beschikbaar.');
    showYouTube(data);
  }
  ytConnect.onclick = async () => {
    ytConnect.disabled = true;
    try {
      const file = ytFile.files[0];
      if (!file || file.size > 32768) throw new Error('Kies het koppelbestand youtube-token.json.');
      await youtubeRequest('youtube-token', JSON.parse(await file.text()));
      ytFile.value = '';
    } catch (error) { ytStatus.textContent = error.message; }
    finally { ytConnect.disabled = false; }
  };
  ytToggle.onclick = async () => {
    ytToggle.disabled = true;
    try { await youtubeRequest('youtube', {enabled:!ytEnabled}); }
    catch (error) { ytStatus.textContent = error.message; ytToggle.disabled = false; }
  };
  youtubeRequest().catch(error => { ytStatus.textContent = error.message; });
  setInterval(() => { if (!document.hidden) youtubeRequest().catch(() => {}); }, 30000);
}

if (adminMode) {
  const button = document.querySelector('#update');
  const status = document.querySelector('#status');
  const version = document.querySelector('#version');

  async function showVersion() {
    try {
      const response = await adminRequest('version');
      const data = await response.json();
      version.textContent = `GitHub-versie: ${data.commit}`;
    } catch {
      version.textContent = 'Versie niet beschikbaar';
    }
  }

  button.addEventListener('click', async () => {
    button.disabled = true;
    status.textContent = 'GitHub-update wordt opgehaald.';
    try {
      const response = await adminRequest('github-update', {method: 'POST'});
      const data = await response.json();
      status.textContent = data.message || (response.ok ? 'Bijgewerkt.' : 'Update mislukt.');
      if (response.ok) {
        status.textContent = 'Bijgewerkt. Log na het herstarten van de website opnieuw in.';
        setTimeout(() => window.location.replace('/'), 2000);
      }
    } catch (error) {
      status.textContent = `Update mislukt: ${error.message}`;
    } finally {
      button.disabled = false;
    }
  });

  showVersion();
}

const weekdayFormat = new Intl.DateTimeFormat('nl-NL', {weekday:'long', timeZone:'UTC'});
function formatMeasurementTime(value) {
  const text = String(value ?? '');
  const local = /^(\d{2})-(\d{2})-(\d{4}) (\d{2}:\d{2}:\d{2})$/.exec(text);
  const compact = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})$/.exec(text);
  if (!local && !compact) return value || 'Tijd onbekend';
  const [year, month, day, time] = local
    ? [local[3], local[2], local[1], local[4]]
    : [compact[1], compact[2], compact[3], compact.slice(4).join(':')];
  // The server already converted the filename to Dutch time. Interpret just
  // its calendar date here, independently of the visitor's device timezone.
  const date = new Date(Date.UTC(Number(year), Number(month)-1, Number(day)));
  if (date.getUTCDate() !== Number(day) || date.getUTCMonth() !== Number(month)-1) return text;
  return weekdayFormat.format(date) + ' ' + day + '-' + month + '-' + year + ' ' + time;
}

function directionName(item) {
  return item.directionLabel || ({'A-B':'Afferden uit','B-A':'Afferden in'}[item.direction] || 'Onbekend');
}

const measurementLabelObserver = new ResizeObserver(entries => {
  for (const {target: label} of entries) fitMeasurementLabel(label);
});
function fitMeasurementLabel(label) {
  label.style.fontSize = '1.1rem';
  const available = label.clientWidth - 16;
  if (available <= 0) return;
  const textWidth = label.firstElementChild.getBoundingClientRect().width;
  if (textWidth > available) {
    label.style.fontSize = (parseFloat(getComputedStyle(label).fontSize) * available / textWidth * 0.99) + 'px';
  }
}

async function showMeasurements() {
  const list = document.querySelector('#measurements');
  const message = document.querySelector('#measurements-status');
  try {
    const response = adminMode ? await adminRequest('measurements') : await fetch('/summary', {cache:'no-store'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || 'Metingen niet bereikbaar');
    const summary = data.summary;
    if (summary) {
      document.querySelector('#gallery-measurement-count').textContent = summary.count.toLocaleString('nl-NL');
      document.querySelector('#gallery-measurement-speed').textContent = summary.average == null ? '—' :
        summary.average.toLocaleString('nl-NL', {maximumFractionDigits: 1}) + ' km/u';
    }
    if (!adminMode) return;
    measurementLabelObserver.disconnect();
    list.replaceChildren(...data.measurements.map(item => {
      const row = document.createElement('li');
      row.style.cssText = 'list-style:none; margin:12px 0; overflow:hidden; border-radius:12px; background:rgba(128,128,128,.10)';
      const label = document.createElement('div');
      label.style.cssText = 'padding:10px 8px; font-size:1.1rem; font-weight:700; white-space:nowrap; box-sizing:border-box; overflow:hidden';
      if (Number(item.speed) > 35) label.classList.add('measurement-over-limit');
      const labelText = document.createElement('span');
      labelText.style.display = 'inline-block';
      labelText.textContent = `${item.speed} km/u · ${formatMeasurementTime(item.time)} · ${directionName(item)}`;
      label.append(labelText);
      if (item.photo) {
        const photo = document.createElement('img');
        photo.src = item.photo;
        photo.alt = `Voertuig bij meting van ${item.speed} km/u`;
        photo.loading = 'lazy';
        photo.style.cssText = 'display:block;width:100%;height:auto;max-height:420px;object-fit:contain';
        const link = document.createElement('a');
        link.href = photo.src;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.style.cssText = 'display:block;cursor:zoom-in';
        link.setAttribute('aria-label', 'Open voertuigfoto op volledig formaat');
        photo.onerror = () => { link.replaceWith(document.createTextNode('Foto niet beschikbaar')); };
        link.append(photo);
        row.append(link);
      } else {
        const note = document.createElement('small');
        note.textContent = 'Geen opgeslagen foto bij deze meting';
        row.append(note);
      }
      row.append(label);
      measurementLabelObserver.observe(label);
      return row;
    }));
    list.querySelectorAll('li > div').forEach(fitMeasurementLabel);
    message.textContent = data.measurements.length ? '' : (data.message || 'Nog geen metingen beschikbaar.');
  } catch (error) {
    if (message) message.textContent = error.message;
    else {
      document.getElementById('gallery-measurement-count').textContent = '—';
      document.getElementById('gallery-measurement-speed').textContent = '—';
    }
  }
}
showMeasurements();
setInterval(showMeasurements, 30000);

if (adminMode) {
  const canvas = document.querySelector('#preview');
  const context = canvas.getContext('2d');
  const pointStatus = document.querySelector('#calibration-status');
  const savePoints = document.querySelector('#save-points');
  let points = [];
  const image = new Image();
  function drawPoints() {
    context.clearRect(0, 0, 800, 600);
    if (image.complete && image.naturalWidth) context.drawImage(image, 0, 0, 800, 600);
    context.fillStyle = '#ff456c';
    context.font = 'bold 24px sans-serif';
    points.forEach(([x, y], i) => { context.beginPath(); context.arc(x, y, 9, 0, 2 * Math.PI); context.fill(); context.fillText(i ? 'B' : 'A', x + 12, y); });
    savePoints.disabled = points.length !== 2;
  }
  image.onload = drawPoints;
  canvas.addEventListener('click', event => {
    const box = canvas.getBoundingClientRect();
    const point = [Math.round((event.clientX - box.left) * 800 / box.width), Math.round((event.clientY - box.top) * 600 / box.height)];
    points = points.length === 2 ? [point] : [...points, point];
    pointStatus.textContent = points.length === 2 ? 'A en B gekozen; sla de meetpunten op.' : 'Kies punt B.';
    drawPoints();
  });
  savePoints.addEventListener('click', async () => {
    const response = await adminRequest('calibration', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({points})});
    pointStatus.textContent = (await response.json()).message;
  });
  async function loadCalibration() {
    const data = await (await adminRequest('calibration')).json();
    points = data.points || [];
    pointStatus.textContent = data.preview ? 'Controleer de posities van A en B op de rijbaan.' : 'Wacht op een voorbeeldbeeld uit de videomap.';
    if (data.preview) image.src = '/admin/sample.jpg';
    drawPoints();
  }
  loadCalibration().catch(error => { pointStatus.textContent = error.message; });
}

const galleryPageSize = 20;
const galleryGrid = document.querySelector('#gallery-grid');
const viewer = document.querySelector('#photo-viewer');
let galleryPage = 0, galleryItems = [], galleryTotal = 0, photoIndex = 0, galleryRequest = 0;
let galleryFilters = new URLSearchParams(), galleryBusy = false, viewerMoving = false;
const byId = id => document.getElementById(id);
const filterForm = byId('gallery-filters');
function galleryNavigation() {
  byId('gallery-newer').disabled = galleryBusy || galleryPage === 0;
  byId('gallery-older').disabled = galleryBusy || (galleryPage + 1) * galleryPageSize >= galleryTotal;
}
async function loadGallery(page = galleryPage) {
  const request = ++galleryRequest;
  galleryBusy = true;
  galleryNavigation();
  const query = new URLSearchParams(galleryFilters);
  query.set('page', page);
  try {
    const response = await fetch('/gallery?' + query, {cache:'no-store'});
    const data = await response.json();
    if (request !== galleryRequest) return false;
    if (!response.ok) throw new Error(data.message || 'Galerij tijdelijk niet bereikbaar.');
    galleryPage = page;
    galleryItems = data.photos;
    galleryTotal = data.total;
    galleryGrid.replaceChildren(...galleryItems.map((item, index) => {
      const button = document.createElement('button');
      const img = document.createElement('img');
      img.src = item.photo; img.alt = 'Passagefoto'; img.loading = 'lazy';
      const time = document.createElement('span');
      time.textContent = formatMeasurementTime(item.time);
      time.title = time.textContent;
      const speed = document.createElement('strong');
      speed.textContent = item.speed == null ? 'Snelheid onbekend' : item.speed + ' km/u';
      const direction = document.createElement('span');
      direction.textContent = directionName(item);
      direction.className = 'photo-direction' + (item.direction === 'A-B' ? ' out-text' : item.direction === 'B-A' ? ' in-text' : '');
      button.title = directionName(item);
      button.append(img, time, speed, direction);
      button.onclick = () => { photoIndex = index; showPhoto(); if (!viewer.open) viewer.showModal(); };
      return button;
    }));
    const total = galleryTotal.toLocaleString('nl-NL');
    const pages = Math.max(1, Math.ceil(galleryTotal / galleryPageSize));
    byId('gallery-page').textContent = (galleryFilters.has('similar') ? 'Vergelijkbare auto’s · ' : '') + `Pagina ${galleryPage + 1} / ${pages} · ${total} ${galleryTotal === 1 ? 'foto' : 'foto’s'}`;
    if (!galleryItems.length) galleryGrid.textContent = galleryFilters.toString() ? 'Geen foto’s gevonden met deze filters.' : 'Nog geen opgeslagen passagefoto’s.';
    return true;
  } catch (error) {
    if (request === galleryRequest) {
      byId('gallery-page').textContent = error.message;
      if (!galleryItems.length) galleryGrid.textContent = 'Pas de filters aan of probeer het opnieuw.';
    }
    return false;
  } finally {
    if (request === galleryRequest) { galleryBusy = false; galleryNavigation(); }
  }
}
function applyGalleryFilters(query) {
  galleryFilters = query;
  galleryPage = 0;
  galleryItems = [];
  galleryTotal = 0;
  galleryGrid.textContent = 'Foto’s zoeken…';
  byId('gallery-page').textContent = 'Bezig met laden…';
  loadGallery(0);
}
filterForm.addEventListener('submit', event => {
  event.preventDefault();
  const query = new URLSearchParams();
  for (const [key, value] of new FormData(filterForm)) {
    if (value.trim()) query.set(key, value.trim());
  }
  applyGalleryFilters(query);
});
filterForm.elements.sort.addEventListener('change', () => filterForm.requestSubmit());
filterForm.addEventListener('reset', () => applyGalleryFilters(new URLSearchParams()));
byId('photo-similar').onclick = () => {
  const item = galleryItems[photoIndex];
  if (!item) return;
  const query = new URLSearchParams(galleryFilters);
  query.set('similar', item.name);
  viewer.close();
  applyGalleryFilters(query);
};
function showPhoto() {
  const item = galleryItems[photoIndex];
  if (!item) return;
  byId('photo-large').src = item.photo;
  const link = byId('photo-youtube');
  link.hidden = !item.youtube;
  if (item.youtube) link.href = item.youtube;
  else link.removeAttribute('href');
  const upload = byId('photo-upload'), status = byId('photo-upload-status');
  if (upload) {
    upload.disabled = Boolean(item.youtube);
    status.textContent = item.youtube ? 'Al beschikbaar op YouTube.' : '';
  }
  byId('photo-caption').textContent = (photoIndex + 1) + ' / ' + galleryItems.length + ' · ' + formatMeasurementTime(item.time) +
    (item.speed == null ? '' : ' · ' + item.speed + ' km/u') + ' · ' + directionName(item);
  byId('photo-prev').disabled = photoIndex === 0 && galleryPage === 0;
  byId('photo-next').disabled = photoIndex === galleryItems.length - 1 && (galleryPage + 1) * galleryPageSize >= galleryTotal;
}
if (adminMode) {
  byId('photo-upload').onclick = async () => {
    const item = galleryItems[photoIndex];
    if (!item || !confirm('Deze passage als verborgen video naar YouTube uploaden? Iedereen met de link kan kijken.')) return;
    const button = byId('photo-upload'), status = byId('photo-upload-status');
    button.disabled = true;
    try {
      const response = await adminRequest('youtube-passage', {method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify({name:item.name})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.message || 'Upload aanvragen mislukt.');
      status.textContent = data.message;
    } catch (error) {
      status.textContent = error.message;
      button.disabled = false;
    }
  };
}
async function adjacent(step) {
  if (viewerMoving || galleryBusy) return;
  const next = photoIndex + step;
  viewerMoving = true;
  try {
    if (next >= 0 && next < galleryItems.length) photoIndex = next;
    else if (next < 0 && galleryPage > 0) {
      if (!await loadGallery(galleryPage - 1)) return;
      photoIndex = galleryItems.length - 1;
    } else if (next >= galleryItems.length && (galleryPage + 1) * galleryPageSize < galleryTotal) {
      if (!await loadGallery(galleryPage + 1)) return;
      photoIndex = 0;
    }
    showPhoto();
  } finally { viewerMoving = false; }
}
byId('gallery-newer').onclick = () => { if (!galleryBusy && galleryPage > 0) loadGallery(galleryPage - 1); };
byId('gallery-older').onclick = () => { if (!galleryBusy && (galleryPage + 1) * galleryPageSize < galleryTotal) loadGallery(galleryPage + 1); };
byId('photo-prev').onclick = () => adjacent(-1);
byId('photo-next').onclick = () => adjacent(1);
byId('photo-close').onclick = () => viewer.close();
document.addEventListener('keydown', event => {
  if (viewer.open && ['ArrowLeft','ArrowRight'].includes(event.key)) {
    event.preventDefault(); adjacent(event.key === 'ArrowLeft' ? -1 : 1);
  }
});
const chartDirections = ['Afferden uit', 'Afferden in', 'Onbekend'];
const chartColors = ['out', 'in', 'unknown'];
const numberFormat = new Intl.NumberFormat('nl-NL', {maximumFractionDigits: 1});
// One shared tooltip: no extra network requests and no changes to measurement data.
const chartTooltip = document.createElement('div');
chartTooltip.className = 'chart-tooltip';
chartTooltip.id = 'chart-tooltip';
chartTooltip.setAttribute('role', 'tooltip');
chartTooltip.hidden = true;
document.body.append(chartTooltip);
let tooltipRow = null;
function hideChartTooltip() {
  chartTooltip.hidden = true;
  tooltipRow = null;
}
function showChartTooltip(row, lines) {
  tooltipRow = row;
  chartTooltip.textContent = lines.join('\n');
  chartTooltip.hidden = false;
  const anchor = (row.querySelector('.bar-track, .speed-profile-dot') || row).getBoundingClientRect();
  const gap = 8;
  const width = chartTooltip.offsetWidth, height = chartTooltip.offsetHeight;
  const left = Math.max(gap, Math.min(anchor.left + anchor.width / 2 - width / 2,
    document.documentElement.clientWidth - width - gap));
  const above = anchor.top - height - gap;
  const top = above >= gap ? above : Math.min(anchor.bottom + gap,
    Math.max(gap, window.innerHeight - height - gap));
  chartTooltip.style.left = left + 'px';
  chartTooltip.style.top = top + 'px';
}
function bindChartTooltip(row, lines) {
  row.tabIndex = 0;
  row.setAttribute('role', 'img');
  row.setAttribute('aria-label', lines.join(' · '));
  const show = () => showChartTooltip(row, lines);
  const hide = () => { if (tooltipRow === row) hideChartTooltip(); };
  row.addEventListener('pointerenter', event => { if (event.pointerType !== 'touch') show(); });
  row.addEventListener('pointerleave', event => { if (event.pointerType !== 'touch') hide(); });
  row.addEventListener('focus', show);
  row.addEventListener('blur', hide);
  row.addEventListener('click', show);
}
document.addEventListener('pointerdown', event => {
  if (tooltipRow && !tooltipRow.contains(event.target)) hideChartTooltip();
});
document.addEventListener('keydown', event => { if (event.key === 'Escape') hideChartTooltip(); });
window.addEventListener('scroll', hideChartTooltip, {passive: true, capture: true});
window.addEventListener('resize', hideChartTooltip);

function barRow(label, values, max, unit = '', solidColor = null, measured = null) {
  const row = document.createElement('div'); row.className = 'bar-row';
  const name = document.createElement('span'); name.textContent = label;
  const track = document.createElement('div'); track.className = 'bar-track'; track.setAttribute('aria-hidden', 'true');
  const total = values.every(v => v == null) ? null : values.reduce((sum, value) => sum + (value || 0), 0);
  values.forEach((value, i) => {
    if (!value) return;
    const fill = document.createElement('div');
    fill.className = 'segment ' + (solidColor || chartColors[i]);
    fill.style.width = (value / max * 100) + '%';
    track.append(fill);
  });
  const number = document.createElement('span'); number.textContent = total == null ? '—' : numberFormat.format(total) + unit;
  const lines = solidColor
    ? [label, unit ? 'Gemiddelde snelheid: ' + (total == null ? 'Geen snelheidsmeting' : number.textContent)
      : 'Aantal voertuigen: ' + number.textContent]
    : [label, 'Totaal: ' + number.textContent + ' voertuigen',
      ...chartDirections.map((direction, i) => direction + ': ' + numberFormat.format(values[i] || 0))];
  if (measured != null) lines.push('Aantal snelheidsmetingen: ' + numberFormat.format(measured));
  row.append(name, track, number);
  bindChartTooltip(row, lines);
  return row;
}
function placeBarRows(id, rows, split = false) {
  const box = byId(id);
  if (split) {
    const middle = Math.ceil(rows.length / 2);
    const groups = [rows.slice(0,middle),rows.slice(middle)].map(items => {
      const group = document.createElement('div'); group.append(...items); return group;
    });
    box.replaceChildren(...groups);
  } else box.replaceChildren(...rows);
}
function stackedBars(id, entries, split = false) {
  const max = Math.max(1, ...entries.map(([, values]) => values.reduce((a,b) => a+b, 0)));
  placeBarRows(id, entries.map(([label, values]) => barRow(label, values, max)), split);
}
function averageBars(id, entries, max, split = false) {
  placeBarRows(id, entries.map(([label, stats]) =>
    barRow(label, [stats.average], max, ' km/u', 'all', stats.count)), split);
}
function directionBars(id, entries, unit = '') {
  const max = Math.max(1, ...entries.map(([, value]) => value || 0));
  byId(id).replaceChildren(...entries.map(([label,value]) =>
    barRow(label, [value], max, unit, chartColors[chartDirections.indexOf(label)] || 'unknown')));
}
const timelineUnits = ['hour','day','week','month','year'];
const timelineLabels = {hour:'uur',day:'dag',week:'week',month:'maand',year:'jaar'};
const hourDirection = byId('hour-speed-direction');
const timelineBox = byId('hour-speed-chart');
const timelineDates = byId('timeline-dates');
const timelineButtons = [...document.querySelectorAll('[data-unit]')];
let timelineUnit = 'hour', timelineWindow = {}, timelineData = null, timelineRequest = 0;
let timelineController = null, timelineBusy = false, timelineDirty = false;

function dateLabel(value) {
  return value.split('-').reverse().join('-');
}
function updateTimelineControls() {
  timelineButtons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.unit === timelineUnit)));
  const index = timelineUnits.indexOf(timelineUnit);
  byId('timeline-in').disabled = index === 0;
  byId('timeline-out').disabled = index === timelineUnits.length - 1;
  byId('timeline-prev').disabled = timelineBusy || !timelineData;
  byId('timeline-next').disabled = timelineBusy || !timelineData;
}
function renderTimeline(data) {
  hideChartTooltip();
  const entries = data.points;
  if (!entries.length) {
    timelineBox.textContent = 'Geen tijdlijngegevens beschikbaar.';
    return;
  }
  const maximum = Math.max(20, ...entries.map(row => row.average || 0));
  const step = Math.max(5, Math.ceil(maximum / 20) * 5);
  const ceiling = step * 4;
  const inner = document.createElement('div'); inner.className = 'speed-profile-inner';
  inner.style.minWidth = Math.max(300, 67 + entries.length * 22) + 'px';
  inner.style.setProperty('--point-count', entries.length);
  const yAxis = document.createElement('div'); yAxis.className = 'speed-profile-y';
  for (let i = 4; i >= 0; i--) {
    const label = document.createElement('span');
    label.textContent = numberFormat.format(step*i) + (i === 4 ? ' km/u' : '');
    yAxis.append(label);
  }
  const plot = document.createElement('div'); plot.className = 'speed-profile-plot';
  plot.dataset.direction = data.direction;
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox','0 0 ' + (entries.length * 10) + ' 100');
  svg.setAttribute('preserveAspectRatio','none');
  svg.setAttribute('aria-hidden','true');
  const path = document.createElementNS(ns, 'path');
  let line = '', connected = false;
  const labels = document.createElement('div'); labels.className = 'speed-profile-x';
  const stride = Math.max(1, Math.ceil(entries.length / 7));
  entries.forEach((row, i) => {
    const slot = document.createElement('div'); slot.className = 'speed-profile-point';
    slot.dataset.anchor = row.anchor;
    const label = document.createElement('span');
    const short = data.unit === 'day' ? row.label.slice(0,5) :
      data.unit === 'week' ? row.label.split(' · ')[0] : row.label;
    label.textContent = i % stride === 0 || (i === entries.length - 1 && i % stride >= Math.ceil(stride/2)) ? short : '';
    labels.append(label);
    if (row.average != null) {
      const y = 100 * (1 - row.average / ceiling);
      line += (connected ? ' L ' : ' M ') + (i * 10 + 5) + ' ' + y;
      connected = true;
      const dot = document.createElement('span'); dot.className = 'speed-profile-dot';
      dot.style.setProperty('--position', y + '%'); slot.append(dot);
    } else connected = false;
    bindChartTooltip(slot, [row.detail,
      row.average == null ? 'Geen snelheidsmeting' : 'Gemiddelde snelheid: ' + numberFormat.format(row.average) + ' km/u',
      'Aantal snelheidsmetingen: ' + numberFormat.format(row.count)]);
    plot.append(slot);
  });
  path.setAttribute('d',line); path.setAttribute('fill','none');
  path.setAttribute('stroke-width','2.5'); path.setAttribute('vector-effect','non-scaling-stroke');
  svg.append(path); plot.prepend(svg);
  inner.append(yAxis,plot,labels);
  const scroll = timelineBox.scrollLeft;
  timelineBox.replaceChildren(inner);
  timelineBox.scrollLeft = scroll;
  byId('hour-speed-note').textContent = entries.some(row => row.average != null)
    ? 'Wijs een meetpunt aan of tik erop. Ctrl + muiswiel of knijpen om te zoomen. Lege intervallen hebben geen metingen.'
    : 'Geen snelheidsmetingen voor deze richting en periode.';
}

async function loadTimeline(refresh = false) {
  if (refresh && timelineBusy) return;
  const request = ++timelineRequest;
  if (timelineController) timelineController.abort();
  timelineController = new AbortController();
  timelineBusy = true;
  updateTimelineControls();
  const query = new URLSearchParams({unit:timelineUnit, direction:hourDirection.value, ...timelineWindow});
  if (!refresh) {
    hideChartTooltip();
    byId('timeline-range').textContent = 'Periode laden…';
    timelineBox.textContent = 'Tijdlijn laden…';
  }
  try {
    const response = await fetch('/speed-timeline?' + query, {cache:'no-store',signal:timelineController.signal});
    const data = await response.json();
    if (request !== timelineRequest) return;
    if (!response.ok) throw new Error(data.message || 'Tijdlijn tijdelijk niet beschikbaar.');
    timelineData = data;
    timelineUnit = data.unit;
    if (timelineWindow.anchor) {
      timelineWindow = {from:data.from, to:data.to};
      applyStatisticsPeriod(timelineWindow);
    }
    byId('timeline-range').textContent = dateLabel(data.from) + ' t/m ' + dateLabel(data.to) +
      ' · gemiddelde per ' + timelineLabels[data.unit] + ' · Nederlandse tijd';
    if (!timelineDirty) {
      timelineDates.elements.from.value = data.from;
      timelineDates.elements.to.value = data.to;
    }
    renderTimeline(data);
  } catch (error) {
    if (request !== timelineRequest || error.name === 'AbortError') return;
    if (!refresh) {
      timelineData = null;
      timelineBox.textContent = error.message;
      byId('timeline-range').textContent = 'Kies een andere periode of tijdschaal.';
    }
    byId('hour-speed-note').textContent = error.message;
  } finally {
    if (request === timelineRequest) { timelineBusy = false; updateTimelineControls(); }
  }
}

function timelineFocus() {
  if (!timelineData) return timelineWindow.anchor || timelineWindow.to;
  const populated = timelineData.points.filter(row => row.count > 0);
  return populated.length ? populated[populated.length-1].anchor : timelineData.to;
}
function selectTimelineUnit(unit, anchor) {
  if (unit === timelineUnit || !timelineUnits.includes(unit)) return;
  // Keep the selected period when changing the aggregation scale.
  if (anchor) timelineWindow = {anchor};
  timelineUnit = unit;
  timelineDirty = false;
  timelineBox.scrollLeft = 0;
  loadTimeline();
}
function zoomTimeline(delta, anchor) {
  const index = Math.max(0,Math.min(timelineUnits.length-1,timelineUnits.indexOf(timelineUnit)+delta));
  selectTimelineUnit(timelineUnits[index],anchor);
}
timelineButtons.forEach(button => button.addEventListener('click', () => selectTimelineUnit(button.dataset.unit)));
byId('timeline-in').onclick = () => zoomTimeline(-1);
byId('timeline-out').onclick = () => zoomTimeline(1);
function moveTimeline(key) {
  if (!timelineData || timelineBusy) return;
  timelineWindow = {...timelineData[key]};
  if (!timelineWindow.anchor) applyStatisticsPeriod(timelineWindow);
  timelineDirty = false;
  timelineBox.scrollLeft = 0;
  loadTimeline();
}
byId('timeline-prev').onclick = () => moveTimeline('previous');
byId('timeline-next').onclick = () => moveTimeline('next');
byId('timeline-latest').onclick = () => {
  statisticsForm.reset();
};
hourDirection.addEventListener('change', () => loadTimeline());
timelineDates.addEventListener('input', () => {timelineDirty = true});
timelineDates.addEventListener('submit', event => {
  event.preventDefault();
  timelineWindow = {from:timelineDates.elements.from.value,to:timelineDates.elements.to.value};
  if (!timelineWindow.anchor) applyStatisticsPeriod(timelineWindow);
  timelineDirty = false;
  timelineBox.scrollLeft = 0;
  loadTimeline();
});
let lastWheelZoom = 0;
timelineBox.addEventListener('wheel', event => {
  if (!event.ctrlKey && !event.metaKey) return;
  event.preventDefault();
  const now = performance.now();
  if (now - lastWheelZoom < 400 || !event.deltaY) return;
  lastWheelZoom = now;
  const anchor = event.target.closest('.speed-profile-point')?.dataset.anchor;
  zoomTimeline(event.deltaY > 0 ? 1 : -1, anchor);
}, {passive:false});
let pinch = null;
const touchDistance = touches => Math.hypot(touches[0].clientX-touches[1].clientX, touches[0].clientY-touches[1].clientY);
timelineBox.addEventListener('touchstart', event => {
  if (event.touches.length === 2) {
    pinch = {start: touchDistance(event.touches), ratio: 1,
      anchor: event.target.closest('.speed-profile-point')?.dataset.anchor};
  }
}, {passive:true});
timelineBox.addEventListener('touchmove', event => {
  if (!pinch || event.touches.length !== 2) return;
  event.preventDefault();
  if (pinch.start > 0) pinch.ratio = touchDistance(event.touches) / pinch.start;
}, {passive:false});
timelineBox.addEventListener('touchend', event => {
  if (!pinch || event.touches.length >= 2) return;
  const gesture = pinch; pinch = null;
  if (gesture.ratio > 1.22) zoomTimeline(-1, gesture.anchor);
  else if (gesture.ratio < 0.82) zoomTimeline(1, gesture.anchor);
});
timelineBox.addEventListener('touchcancel', () => {pinch = null;});
let dailyReports = [];
function renderDailyReport() {
  const target = byId('daily-report');
  target.replaceChildren();
  const report = dailyReports.find(report => report.date === byId('daily-report-date').value);
  if (!report) return;
  for (const text of [...report.paragraphs, report.note]) {
    const paragraph = document.createElement('p');
    paragraph.textContent = text;
    target.append(paragraph);
  }
}
byId('daily-report-date').addEventListener('change', renderDailyReport);
function updateDailyReports(result) {
  const select = byId('daily-report-date'), previous = select.value;
  dailyReports = result.reports;
  select.replaceChildren(...dailyReports.map(report => {
    const option = document.createElement('option');
    option.value = report.date; option.textContent = report.title;
    return option;
  }));
  if (dailyReports.some(report => report.date === previous)) select.value = previous;
  select.disabled = !dailyReports.length;
  byId('daily-report-status').textContent = result.status;
  renderDailyReport();
}
const statisticsForm = byId('statistics-filters');
let statisticsQuery = new URLSearchParams(), statisticsRequest = 0;
const passageHour = byId('passage-hour'), passageStatus = byId('passage-status');
let passageHours = [], passageRequest = 0, passageRenderedKey = '';
for (let hour = 0; hour < 24; hour++) {
  const option = document.createElement('option');
  const label = String(hour).padStart(2, '0');
  option.value = String(hour);
  option.textContent = label + ':00–' + label + ':59';
  passageHour.append(option);
}
async function renderPassageChart() {
  const request = ++passageRequest;
  const hour = passageHour.value;
  hideChartTooltip();
  if (hour === '') {
    passageRenderedKey = '';
    passageStatus.textContent = '';
    const max = Math.max(1, ...passageHours.map(([, values]) => values.reduce((a,b) => a+b, 0)));
    const rows = passageHours.map(([label, values], i) => {
      const row = barRow(label, values, max);
      row.setAttribute('role', 'button');
      row.setAttribute('aria-label', row.getAttribute('aria-label') + ' · Toon per minuut');
      const open = () => {
        passageHour.value = String(i);
        passageHour.focus();
        renderPassageChart();
      };
      row.addEventListener('click', open);
      row.addEventListener('keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          open();
        }
      });
      return row;
    });
    placeBarRows('hour-chart', rows, true);
    return;
  }
  const query = new URLSearchParams(statisticsQuery);
  query.set('hour', hour);
  const key = query.toString();
  if (key !== passageRenderedKey) {
    passageRenderedKey = '';
    passageStatus.textContent = 'Minuutgegevens laden…';
    byId('hour-chart').replaceChildren();
  }
  try {
    const response = await fetch('/minute-passages?' + query, {cache:'no-store'});
    const data = await response.json();
    if (request !== passageRequest) return;
    if (!response.ok) throw new Error(data.message || 'Minuutgegevens tijdelijk niet beschikbaar.');
    stackedBars('hour-chart', data.minutes, true);
    passageRenderedKey = key;
    const total = data.minutes.reduce((sum, [, values]) => sum + values.reduce((a,b) => a+b, 0), 0);
    passageStatus.textContent = numberFormat.format(total) + ' passages in dit uur, opgeteld over de gekozen periode.';
  } catch (error) {
    if (request === passageRequest) passageStatus.textContent = error.message;
  }
}
passageHour.addEventListener('change', renderPassageChart);
function applyStatisticsPeriod(period) {
  statisticsQuery = new URLSearchParams(period);
  for (const key of ['from', 'to']) statisticsForm.elements[key].value = period[key] || '';
  loadStatistics();
}
function syncTimelinePeriod() {
  timelineWindow = Object.fromEntries(statisticsQuery);
  timelineDirty = false;
  timelineBox.scrollLeft = 0;
  loadTimeline();
}
async function loadStatistics() {
  const request = ++statisticsRequest;
  ++passageRequest;
  try {
    const response = await fetch('/statistics?' + statisticsQuery, {cache:'no-store'});
    const stats = await response.json();
    if (request !== statisticsRequest) return;
    if (!response.ok) throw new Error(stats.message || 'Statistieken tijdelijk niet beschikbaar.');
    updateDailyReports(stats.dailyReports);
    const speed = value => value == null ? '—' : numberFormat.format(value) + ' km/u';
    const over = stats.bands?.[2] || 0;
    const metrics = [['Voertuigen', numberFormat.format(stats.total)], ['Gemiddeld', speed(stats.average)],
      ['Minimum', speed(stats.minimum)], ['Maximum', speed(stats.maximum)],
      ['Boven 35 km/u', stats.measured ? numberFormat.format(100 * over / stats.measured) + '%' : '—']];
    byId('metrics').replaceChildren(...metrics.map(([label, value]) => {
      const card = document.createElement('div'), title = document.createElement('span'), number = document.createElement('strong');
      title.textContent = label; number.textContent = value; card.append(title, number); return card;
    }));
    hideChartTooltip();
    passageHours = stats.hourBlocks || [];
    renderPassageChart();
    stackedBars('weekday-chart', stats.weekdays || []);
    const hourAverages = (stats.hourSpeeds || []).map(row => {
      const hour = String(row.hour).padStart(2, '0');
      return [hour + ':00–' + hour + ':59', row.all];
    });
    const weekdayAverages = (stats.weekdaySpeeds || []).map(row => [row.day, row.all]);
    const averageMax = Math.max(1, ...[...hourAverages, ...weekdayAverages].map(([, row]) => row.average || 0));
    averageBars('hour-average-chart', hourAverages, averageMax, true);
    averageBars('weekday-average-chart', weekdayAverages, averageMax);
    stackedBars('band-chart', stats.speedBands || [], true);
    directionBars('direction-chart', stats.directions || []);
    directionBars('direction-speed-chart', stats.directionSpeeds || [], ' km/u');
    byId('analysis-status').textContent = stats.total
      ? numberFormat.format(stats.total) + ' passages in de gekozen periode.' +
        (stats.untimed ? ' ' + numberFormat.format(stats.untimed) + ' zonder geldige tijd ontbreken in de uur- en weekdaggrafiek.' : '')
      : 'Geen metingen in de gekozen periode.';
  } catch (error) {
    if (request === statisticsRequest) byId('analysis-status').textContent = error.message;
  }
}
statisticsForm.addEventListener('submit', event => {
  event.preventDefault();
  statisticsQuery = new URLSearchParams();
  for (const [key, value] of new FormData(statisticsForm)) if (value) statisticsQuery.set(key, value);
  loadStatistics();
  syncTimelinePeriod();
});
statisticsForm.addEventListener('reset', () => {
  statisticsQuery = new URLSearchParams();
  loadStatistics();
  syncTimelinePeriod();
});
loadGallery(); loadStatistics(); loadTimeline();
setInterval(() => { if (!viewer.open && !galleryBusy && galleryPage === 0) loadGallery(); loadStatistics(); loadTimeline(true); }, 30000);



