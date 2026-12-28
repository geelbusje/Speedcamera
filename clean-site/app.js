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

async function showMeasurements() {
  const list = document.querySelector('#measurements');
  const message = document.querySelector('#measurements-status');
  try {
    const response = await fetch('/measurements', {cache: 'no-store'});
    const data = await response.json();
    if (!response.ok) throw new Error(data.message || 'Metingen niet bereikbaar');
    list.replaceChildren(...data.measurements.map(item => {
      const row = document.createElement('li');
      row.textContent = `${item.time} � ${item.speed} km/u � ${item.direction || 'richting onbekend'}`;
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

