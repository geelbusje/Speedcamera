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

async function showMeasurements() {
  const list = document.querySelector('#measurements');
  const message = document.querySelector('#measurements-status');
  try {
    const response = await fetch('/measurements', {cache: 'no-store'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || 'Metingen niet bereikbaar');
    list.replaceChildren(...data.measurements.map(item => {
      const row = document.createElement('li');
      row.style.cssText = 'list-style:none; margin:12px 0; overflow:hidden; border-radius:12px; background:rgba(128,128,128,.10)';
      const label = document.createElement('div');
      label.style.cssText = 'padding:12px; font-size:1.1rem; font-weight:700';
      if (Number(item.speed) > 35) label.style.color = '#ff456c';
      label.textContent = `${item.speed} km/u · ${formatMeasurementTime(item.time)} · ${item.direction || 'richting onbekend'}`;
      if (item.photo) {
        const photo = document.createElement('img');
        photo.src = item.photo;
        photo.alt = `Voertuig bij meting van ${item.speed} km/u`;
        photo.loading = 'lazy';
        photo.style.cssText = 'display:block;width:100%;height:auto;max-height:420px;object-fit:contain';
        photo.onerror = () => { photo.replaceWith(document.createTextNode('Foto niet beschikbaar')); };
        row.append(photo);
      } else {
        const note = document.createElement('small');
        note.textContent = 'Geen opgeslagen foto bij deze meting';
        row.append(note);
      }
      row.append(label);
      return row;
    }));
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

