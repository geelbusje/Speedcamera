const button = document.querySelector('#update');
const status = document.querySelector('#status');
const version = document.querySelector('#version');

async function showVersion() {
  try {
    const response = await fetch('/version', {cache: 'no-store'});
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
    const response = await fetch('/github-update', {method: 'POST'});
    const data = await response.json();
    status.textContent = data.message || (response.ok ? 'Bijgewerkt.' : 'Update mislukt.');
    if (response.ok) {
      await showVersion();
      window.location.reload();
    }
  } catch (error) {
    status.textContent = `Update mislukt: ${error.message}`;
  } finally {
    button.disabled = false;
  }
});

showVersion();

function formatMeasurementTime(value) {
  const match = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})$/.exec(String(value ?? ''));
  if (!match) return value || 'Tijd onbekend';
  const [, year, month, day, hour, minute, second] = match;
  const months = ['januari', 'februari', 'maart', 'april', 'mei', 'juni', 'juli', 'augustus', 'september', 'oktober', 'november', 'december'];
  if (!months[Number(month) - 1]) return value;
  return `${Number(day)} ${months[Number(month) - 1]} ${year} – ${hour}:${minute}:${second}`;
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
    const response = await fetch('/measurements', {cache: 'no-store'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || 'Metingen niet bereikbaar');
    measurementLabelObserver.disconnect();
    list.replaceChildren(...data.measurements.map(item => {
      const row = document.createElement('li');
      row.style.cssText = 'list-style:none; margin:12px 0; overflow:hidden; border-radius:12px; background:rgba(128,128,128,.10)';
      const label = document.createElement('div');
      label.style.cssText = 'padding:10px 8px; font-size:1.1rem; font-weight:700; white-space:nowrap; box-sizing:border-box; overflow:hidden';
      if (Number(item.speed) > 35) label.style.color = '#ff456c';
      const labelText = document.createElement('span');
      labelText.style.display = 'inline-block';
      labelText.textContent = `${item.speed} km/u · ${formatMeasurementTime(item.time)} · ${item.direction || 'richting onbekend'}`;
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
    message.textContent = error.message;
  }
}
showMeasurements();
setInterval(showMeasurements, 30000);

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
  const response = await fetch('/calibration', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({points})});
  pointStatus.textContent = (await response.json()).message;
});
async function loadCalibration() {
  const data = await (await fetch('/calibration')).json();
  points = data.points || [];
  pointStatus.textContent = data.preview ? 'Controleer de posities van A en B op de rijbaan.' : 'Wacht op een voorbeeldbeeld uit de videomap.';
  if (data.preview) image.src = '/sample.jpg';
  drawPoints();
}
loadCalibration().catch(error => { pointStatus.textContent = error.message; });



const galleryGrid = document.querySelector('#gallery-grid');
const viewer = document.querySelector('#photo-viewer');
let galleryPage = 0, galleryItems = [], galleryTotal = 0, photoIndex = 0, galleryRequest = 0;
const byId = id => document.getElementById(id);
async function loadGallery() {
  const request = ++galleryRequest;
  try {
    const response = await fetch('/gallery?page=' + galleryPage, {cache:'no-store'});
    if (!response.ok) throw new Error('Galerij tijdelijk niet bereikbaar.');
    const data = await response.json();
    if (request !== galleryRequest) return;
    galleryItems = data.photos;
    galleryTotal = data.total;
    galleryGrid.replaceChildren(...galleryItems.map((item, index) => {
      const button = document.createElement('button');
      const img = document.createElement('img');
      img.src = item.photo; img.alt = 'Passagefoto'; img.loading = 'lazy';
      const time = document.createElement('span');
      time.textContent = formatMeasurementTime(item.time);
      const speed = document.createElement('strong');
      speed.textContent = item.speed == null ? 'Snelheid onbekend' : item.speed + ' km/u';
      button.append(img, time, speed);
      button.onclick = () => { photoIndex = index; showPhoto(); if (!viewer.open) viewer.showModal(); };
      return button;
    }));
    byId('gallery-page').textContent = 'Pagina ' + (galleryPage + 1) + ' · ' + galleryTotal + ' foto’s';
    byId('gallery-newer').disabled = galleryPage === 0;
    byId('gallery-older').disabled = (galleryPage + 1) * 40 >= galleryTotal;
    if (!galleryItems.length) galleryGrid.textContent = 'Nog geen opgeslagen passagefoto’s.';
  } catch (error) { byId('gallery-page').textContent = error.message; }
}
function showPhoto() {
  const item = galleryItems[photoIndex];
  if (!item) return;
  byId('photo-large').src = item.photo;
  byId('photo-caption').textContent = (photoIndex + 1) + ' / ' + galleryItems.length + ' · ' + formatMeasurementTime(item.time);
  byId('photo-prev').disabled = photoIndex === 0 && galleryPage === 0;
  byId('photo-next').disabled = photoIndex === galleryItems.length - 1 && (galleryPage + 1) * 40 >= galleryTotal;
}
async function adjacent(step) {
  const next = photoIndex + step;
  if (next >= 0 && next < galleryItems.length) photoIndex = next;
  else if (next < 0 && galleryPage > 0) {
    galleryPage--; await loadGallery(); photoIndex = galleryItems.length - 1;
  } else if (next >= galleryItems.length && (galleryPage + 1) * 40 < galleryTotal) {
    galleryPage++; await loadGallery(); photoIndex = 0;
  }
  showPhoto();
}
byId('gallery-newer').onclick = () => { if (galleryPage > 0) { galleryPage--; loadGallery(); } };
byId('gallery-older').onclick = () => { if ((galleryPage + 1) * 40 < galleryTotal) { galleryPage++; loadGallery(); } };
byId('photo-prev').onclick = () => adjacent(-1);
byId('photo-next').onclick = () => adjacent(1);
byId('photo-close').onclick = () => viewer.close();
document.addEventListener('keydown', event => {
  if (viewer.open && ['ArrowLeft','ArrowRight'].includes(event.key)) {
    event.preventDefault(); adjacent(event.key === 'ArrowLeft' ? -1 : 1);
  }
});
function bars(id, values) {
  const box = byId(id), max = Math.max(1, ...values.map(v => v[1]));
  box.replaceChildren(...values.map(([label, count]) => {
    const row = document.createElement('div'); row.className = 'bar-row';
    const name = document.createElement('span'); name.textContent = label;
    const track = document.createElement('div'); track.className = 'bar-track';
    const fill = document.createElement('div'); fill.className = 'bar-fill';
    fill.style.width = count / max * 100 + '%'; track.append(fill);
    const number = document.createElement('span'); number.textContent = count.toLocaleString('nl-NL');
    row.append(name, track, number); return row;
  }));
}
async function loadStatistics() {
  try {
    const response = await fetch('/statistics', {cache:'no-store'});
    if (!response.ok) throw new Error('Statistieken tijdelijk niet beschikbaar.');
    const stats = await response.json();
    const speed = value => value == null ? '—' : Number(value).toLocaleString('nl-NL', {maximumFractionDigits:1}) + ' km/u';
    const over = stats.bands?.[2] || 0;
    const metrics = [['Metingen', stats.total], ['Gemiddeld', speed(stats.average)],
      ['Minimum', speed(stats.minimum)], ['Maximum', speed(stats.maximum)],
      ['Boven 35 km/u', stats.measured ? (100 * over / stats.measured).toLocaleString('nl-NL', {maximumFractionDigits:1}) + '%' : '—']];
    byId('metrics').replaceChildren(...metrics.map(([label, value]) => {
      const card = document.createElement('div'), title = document.createElement('span'), number = document.createElement('strong');
      title.textContent = label; number.textContent = value; card.append(title, number); return card;
    }));
    bars('band-chart', ['Onder 25','25–35','Boven 35'].map((label, i) => [label, stats.bands?.[i] || 0]));
    bars('direction-chart', stats.directions || []);
    const hours = stats.hours || [], max = Math.max(1, ...hours.map(h => h[1]));
    const plot = document.createElement('div'); plot.className = 'hour-bars';
    for (const [hour, count] of hours) {
      const col = document.createElement('div');
      col.style.height = (100 * count / max) + '%'; col.title = hour + ': ' + count;
      plot.append(col);
    }
    byId('hour-chart').replaceChildren(plot);
    byId('analysis-status').textContent = 'Uurgrafiek toont de laatste 48 actieve uren.';
  } catch (error) { byId('analysis-status').textContent = error.message; }
}
loadGallery(); loadStatistics();
setInterval(() => { if (!viewer.open && galleryPage === 0) loadGallery(); loadStatistics(); }, 30000);
