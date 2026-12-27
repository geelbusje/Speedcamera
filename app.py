import hashlib
import io
import json
import math
import os
import queue
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from ipaddress import ip_address, ip_network
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import urlopen

PAGE = b'<!doctype html><html lang="nl"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">\r\n<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; connect-src \'self\'; img-src blob:">\r\n<title>Straatmeter \xc2\xb7 Home Hub</title>\r\n<style>\r\nbody.gallery-only #link,body.gallery-only #channel-controls,body.gallery-only #login,\r\nbody.gallery-only main,body.gallery-only details,body:not(.gallery-only) #open-settings{display:none}\r\nbody.gallery-only header{margin-bottom:10px}\r\n\r\n*{box-sizing:border-box}body{margin:auto;max-width:1280px;padding:3vw;background:#0b141a;color:#ecf4f6;font:16px/1.5 system-ui}header,section,footer{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap}header{margin-bottom:26px}small,b{font: bold 12px monospace;letter-spacing:1.6px;color:#67ebca}h1,h2,p{margin:6px 0 15px}h1{font-size:30px;letter-spacing:-1px}h2{font-size:19px}main{display:grid;grid-template-columns:2.2fr 1fr;gap:20px}article,aside,details{background:#12212b;border:1px solid #293e49;border-radius:18px;padding:22px}canvas{width:100%;display:block;border-radius:10px;touch-action:none;cursor:crosshair;margin-bottom:16px}button,input{font:inherit;border:0;border-radius:9px;padding:12px;background:#253c4a;color:white}button,summary{cursor:pointer}button:hover{filter:brightness(1.2)}#link{background:#67ebca;color:#002820;font-weight:bold}input{width:110px}strong{font-size:clamp(48px,6vw,82px);letter-spacing:-4px}p,footer,span{color:#abc0cb;font-size:14px}li{padding:10px 0;border-top:1px solid #304451;list-style:none;font:15px monospace;white-space:pre}ul{padding:0}details,footer{margin-top:20px}summary{font-weight:bold}label{display:block;margin:12px 0}#status{color:#ffcb86} @media(max-width:850px){main{grid-template-columns:1fr}article,aside{padding:14px}}\r\n\r\n.gallery{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,205px),1fr));gap:14px;padding:0}\r\n.gallery li{padding:0;border:1px solid #293e49;border-radius:12px;overflow:hidden;white-space:normal}\r\n.gallery button{padding:0;width:100%;text-align:left;border-radius:0;background:#12212b}\r\n.gallery button img{width:100%;aspect-ratio:4/3;object-fit:contain;display:block;background:#09141c}\r\n.gallery time{display:block;padding:10px;color:#ecf4f6}\r\n#gallery-controls,#gallery-pages{justify-content:flex-start}\r\n#gallery-controls [aria-pressed=true]{background:#67ebca;color:#002820;font-weight:bold}\r\n#photo-editor select{font:inherit;padding:8px;border-radius:8px}\r\n#photo-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,190px),1fr));gap:16px}\r\n#photo-stats table{width:100%;border-collapse:collapse}\r\n#photo-stats th,#photo-stats td{padding:4px;text-align:left;border-bottom:1px solid #293e49}\r\n#speed-stats{overflow-x:auto;margin-top:12px}\r\n#speed-stats table{width:100%;border-collapse:collapse;white-space:nowrap}\r\n#speed-stats th,#speed-stats td{padding:6px 10px;text-align:right;border-bottom:1px solid #293e49}\r\n#speed-stats th:first-child{text-align:left}\r\n#measurements-dialog{width:min(960px,calc(100% - 24px))}\r\n#measurements-scroll{overflow:auto;max-height:58vh;margin:12px 0}\r\n#measurements-table{border-collapse:collapse;width:100%;white-space:nowrap}\r\n#measurements-table th,#measurements-table td{text-align:left;padding:8px;border-bottom:1px solid #293e49}\r\n#speed-summary{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap;margin-top:18px}\r\n#speed-summary strong{font-size:clamp(30px,5vw,52px);line-height:1;color:#67ebca}\r\n#speed-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));gap:16px;margin-top:18px}\r\n#speed-charts section{display:block;background:#0e1b24;border:1px solid #293e49;border-radius:12px;padding:16px}\r\n#speed-charts h4{margin:0 0 12px}\r\n.speed-bar-row{display:grid;grid-template-columns:100px minmax(0,1fr) max-content;gap:8px;align-items:center;margin-top:8px;font-variant-numeric:tabular-nums}\r\n.speed-bar-track{height:10px;background:#253c4a;border-radius:6px;overflow:hidden}\r\n.speed-bar-fill{display:block;height:100%;border-radius:6px;background:#67ebca}\r\n.speed-bar-row:nth-child(2) .speed-bar-fill{background:#80bfff}\r\n.speed-bar-row:nth-child(3) .speed-bar-fill{background:#ffcb86}\r\ndialog{background:#12212b;color:#ecf4f6;border:1px solid #293e49;border-radius:12px;max-width:min(90vw,850px);padding:16px}\r\ndialog::backdrop{background:#000b}\r\ndialog img{width:100%;object-fit:contain;max-height:70vh;display:block;margin:10px 0}\r\n#filters{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,165px),1fr));gap:12px;padding:16px;background:#12212b;border:1px solid #293e49;border-radius:12px}\r\n#filters label{margin:0;color:#abc0cb;font-size:14px}\r\n#filters input,#filters select{display:block;width:100%;min-width:0;box-sizing:border-box;margin-top:6px;border:1px solid #385464;background:#192f3c;color:white;border-radius:8px;font:inherit;padding:9px;height:42px;color-scheme:dark}\r\n#filters :focus{outline:2px solid #67ebca}\r\n#gallery-controls{margin-top:12px}\r\n#filter-count{margin-left:auto;color:#67ebca}\r\nbody.locked > :not(#settings-login),#close-settings,#open-settings{display:none!important}\r\n</style>\r\n<body class="locked">\r\n<header><div><small>\xe2\x96\xb0 \xe2\x96\xb0 \xe2\x96\xb0\xe3\x80\x80STRAATMETER</small><h1 id="camera">Home Hub</h1></div><button id="link">Livebeeld starten</button><button id="open-settings">Instellingen</button><button id="logout">Uitloggen</button></header>\r\n<section id="channel-controls" style="margin-bottom:20px"><label>Kanaal <select id="ch" style="padding:10px;font:inherit;border-radius:8px"></select></label><button id="save" disabled>Bewaar als Winkeldeurbel</button><span id="hint">Kies het kanaal met de straat.</span></section>\r\n<form id="login" style="margin-bottom:20px">\r\n<label>Home Hub \xc2\xb7 alleen gebruiken op je vertrouwde thuisnetwerk (HTTP)</label>\r\n<input id="user" autocomplete="username" required placeholder="Gebruiker" style="width:160px">\r\n<input id="pass" autocomplete="current-password" required type="password" placeholder="Hub-wachtwoord" style="width:190px">\r\n<label><input id="remember" type="checkbox" style="width:auto"> Hub-login op de QNAP bewaren om na een herstart automatisch te verbinden</label><button>Hub verbinden</button><span id="feedback"></span></form><main><article><canvas id="screen" width="800" height="600"></canvas>\r\n<section><span id="status">Start Straatmeter via de NAS-koppeling</span><button id="stop">Livebeeld verbergen</button></section>\r\n</article><aside>\r\n<h2>Laatste passage</h2>\r\n<p id="empty">Nog geen opgeslagen passages.</p>\r\n<img id="photo" hidden alt="Camerabeeld met gemeten snelheid" style="width:100%;border-radius:10px">\r\n</aside></main>\r\n<section style="margin-top:24px"><h2>Fotogalerij</h2><p id="archive-status" role="status"></p></section>\r\n<h3>Filters voor foto\xe2\x80\x99s en grafieken</h3>\r\n<section id="filters" aria-label="Filters voor foto\xe2\x80\x99s en grafieken">\r\n<label>Dag (Nederlandse tijd)<input type="date" id="day-filter"></label>\r\n<label>Uur<select id="hour-filter"><option value="">Alle uren</option></select></label>\r\n<label>Vanaf (km/h)<input type="number" min="0" max="99999" placeholder="Geen minimum" id="min-filter"></label>\r\n<label>Tot en met (km/h)<input type="number" min="0" max="99999" placeholder="Geen maximum" id="max-filter"></label>\r\n<label>Kleur<select id="color-filter"><option value="">Alle kleuren</option></select></label>\r\n<label>Voertuigtype<select id="vehicle-filter"><option value="">Alle typen</option></select></label>\r\n<label>Rijrichting<select id="direction-filter">\r\n<option value="">Alle richtingen</option>\r\n<option value="A-B">A \xe2\x86\x92 B (naar rechts)</option>\r\n<option value="B-A">B \xe2\x86\x92 A (naar links)</option>\r\n<option value="Onbekend">Onbekend</option></select></label>\r\n</section>\r\n<section id="gallery-controls" aria-label="Filteracties">\r\n<button id="fast-photos" aria-pressed="false">Boven 35 km/h</button>\r\n<button id="all-photos">Alle filters wissen</button>\r\n<button id="open-measurements">Metingenoverzicht</button>\r\n<span id="filter-count" role="status"></span>\r\n</section>\r\n<ul id="rows" class="gallery"></ul>\r\n<section id="gallery-pages" aria-label="Fotopagina\xe2\x80\x99s">\r\n<button id="newer-photos" disabled>Nieuwere foto\xe2\x80\x99s</button><button id="older-photos" disabled>Oudere foto\xe2\x80\x99s</button>\r\n</section>\r\n<aside style="margin-top:20px">\r\n<h2>Fotostatistieken</h2>\r\n<p id="photo-storage"></p>\r\n<p>De snelheidsgrafiek telt ook metingen zonder foto, tenzij je op kleur of type filtert. De pijlen volgen de meetlijnen op het camerabeeld. Ken een kleur en voertuigtype toe via de foto nadat je bent ingelogd.</p>\r\n<div id="photo-stats"></div>\r\n<div id="speed-summary">\r\n  <strong id="overall-speed">\xe2\x80\x94</strong>\r\n  <span id="overall-speed-label">Gemiddelde snelheid van de selectie</span>\r\n</div>\r\n<div id="speed-charts">\r\n  <section><h4>Snelheidsverdeling van de selectie</h4><div id="speed-distribution"></div></section>\r\n  <section><h4 id="color-speed-heading">Gemiddelde snelheid per kleur</h4><div id="color-speeds"></div></section>\r\n</div>\r\n<h3>Snelheid per kleur en voertuigtype</h3>\r\n\r\n<div id="speed-stats" aria-live="polite"></div>\r\n</aside>\r\n<dialog id="measurements-dialog" aria-labelledby="measurements-title">\r\n<section><h2 id="measurements-title">Metingenoverzicht</h2><button id="close-measurements">Sluiten</button></section>\r\n<p id="measurements-status" role="status"></p>\r\n<div id="measurements-scroll"><table id="measurements-table">\r\n<thead><tr><th>Datum en tijd</th><th>Snelheid</th><th>Kanaal</th><th>Richting</th><th>Lichtstand</th><th>Type</th><th>Kleur</th><th>Foto</th><th>Actie</th></tr></thead>\r\n<tbody id="measurements-rows"></tbody>\r\n</table></div>\r\n<section aria-label="Metingenpagina\xe2\x80\x99s">\r\n<button id="measurements-newer">Nieuwere metingen</button><button id="measurements-older">Oudere metingen</button><button id="measurements-refresh">Vernieuwen</button>\r\n</section>\r\n</dialog>\r\n<dialog id="settings-login" aria-labelledby="settings-title">\r\n<section><h2 id="settings-title">Inloggen bij Straatmeter</h2><button id="close-settings" type="button">Sluiten</button></section>\r\n<p>Meld je aan met de Home Hub-gegevens die op de QNAP zijn bewaard.</p>\r\n<form id="settings-form" method="post">\r\n<label>Home Hub-gebruiker<br><input id="settings-user" autocomplete="username" required style="width:100%"></label>\r\n<label>Home Hub-wachtwoord<br><input id="settings-password" type="password" autocomplete="current-password" required style="width:100%"></label>\r\n<button id="settings-submit">Inloggen</button>\r\n<p id="settings-feedback" role="status"></p>\r\n</form>\r\n</dialog>\r\n<dialog id="gallery-viewer" aria-label="Passagefoto">\r\n<section><time id="viewer-date"></time><button id="close-viewer" autofocus>Sluiten</button></section>\r\n<img id="viewer-photo" alt="Passagefoto met de gemeten snelheid">\r\n<button id="download-photo">Download JPEG</button>\r\n<form id="photo-editor" hidden>\r\n<label>Snelheid op de foto (km/h) <input id="photo-speed" type="number" min="0" max="6000" step="1"></label>\r\n<label>Voertuigtype <select id="photo-vehicle"></select></label>\r\n<label>Kleur <select id="photo-color"></select></label>\r\n<label><input id="photo-learn" type="checkbox" style="width:auto"> Gebruik deze labels als voorbeeld voor herkenning (nieuwe passagefoto\xe2\x80\x99s)</label>\r\n<button type="submit">Gegevens opslaan</button>\r\n<button id="remove-photo" type="button">Foto verwijderen</button>\r\n<p id="photo-feedback" role="status"></p>\r\n</form>\r\n</dialog>\r\n<details open><summary>Meetlijnen instellen</summary>\r\n<p>Sleep A en B naar twee punten op dezelfde rijstrook, op wielhoogte. Meet de afstand tussen de lijnen langs de rijrichting en sla de instellingen op voor dit kanaal.</p>\r\n<form id="measurement">\r\n<label>Afstand A\xe2\x80\x93B in meters<br><input type="number" min="0.1" max="200" step="any" id="meters" required></label>\r\n<button id="reset" type="button">Lijnen terugzetten</button>\r\n<button id="save-measurement">Meting opslaan</button>\r\n<p id="restart"></p>\r\n<p id="note" role="status"></p>\r\n</form>\r\n</details>\r\n<footer>De QNAP bewaart per passage een JPEG. De snelheid is indicatief.</footer>\r\n<script>\r\nconst $ = id => document.getElementById(id)\r\nconst canvas = $(\'screen\'), ctx = canvas.getContext(\'2d\')\r\nconst personalKey = location.hash.slice(1) || sessionStorage.getItem(\'access\')\r\nconst key = personalKey || sessionStorage.getItem(\'settings-session\')\r\nif (personalKey) {\r\n    sessionStorage.setItem(\'access\', personalKey)\r\n    history.replaceState(null, \'\', \'/\')\r\n}\r\nconst api = (path, body) => fetch(path, {\r\n    headers: key ? {\'X-Key\': key} : {}, cache: \'no-store\', signal: AbortSignal.timeout(4500),\r\n    ...(body === undefined ? {} : {method: \'POST\', body: JSON.stringify(body)})\r\n}).then(response => {\r\n    if (!response.ok) {\r\n        const error = new Error(\'HTTP \' + response.status)\r\n        error.status = response.status\r\n        throw error\r\n    }\r\n    return response\r\n})\r\n\r\nconst defaults = () => [[70, 336], [723, 371]]\r\nlet channel, points = defaults(), dirty = false, drag = -1\r\nconst settingsDialog = $(\'settings-login\')\r\n$(\'open-settings\').onclick = () => settingsDialog.showModal()\r\n$(\'close-settings\').onclick = () => settingsDialog.close()\r\n$(\'settings-form\').onsubmit = async event => {\r\n    event.preventDefault()\r\n    const submit = $(\'settings-submit\')\r\n    submit.disabled = true\r\n    try {\r\n        const response = await api(\'/instellingen/login\', {\r\n            user: $(\'settings-user\').value, password: $(\'settings-password\').value\r\n        })\r\n        sessionStorage.setItem(\'settings-session\', (await response.json()).session)\r\n        location.reload()\r\n    } catch (error) {\r\n        const messages = {\r\n            403: \'Gebruikersnaam of wachtwoord geweigerd.\',\r\n            409: \'Er staat nog geen Home Hub-login op de QNAP.\',\r\n            429: \'Te veel pogingen. Probeer het over een minuut opnieuw.\'\r\n        }\r\n        $(\'settings-feedback\').textContent = messages[error.status] || \'De QNAP is tijdelijk niet bereikbaar.\'\r\n    } finally {\r\n        $(\'settings-password\').value = \'\'\r\n        submit.disabled = false\r\n    }\r\n}\r\nlet preview = true, picture, version = 0\r\nfor (let n = 1; n <= 64; n++) $(\'ch\').add(new Option(n, n))\r\n\r\nfunction draw() {\r\n    ctx.fillStyle = \'#09141c\'\r\n    ctx.fillRect(0, 0, 800, 600)\r\n    if (preview && picture) ctx.drawImage(picture, 0, 0)\r\n    points.forEach(([x, y], i) => {\r\n        ctx.fillStyle = \'#63ffcf\'\r\n        ctx.fillRect(x - 2, y - 22, 4, 44)\r\n        ctx.beginPath()\r\n        ctx.arc(x, y - 38, 15, 0, 2 * Math.PI)\r\n        ctx.fill()\r\n        ctx.fillStyle = \'#061820\'\r\n        ctx.font = \'bold 17px system-ui\'\r\n        ctx.textAlign = \'center\'\r\n        ctx.fillText(\'AB\'[i], x, y - 32)\r\n    })\r\n}\r\nfunction changePreview(show) {\r\n    preview = show\r\n    version++\r\n    if (picture) picture.close()\r\n    picture = null\r\n    draw()\r\n}\r\n$(\'link\').onclick = () => changePreview(true)\r\n$(\'stop\').onclick = () => changePreview(false)\r\n\r\nasync function action(path, body, feedback, success) {\r\n    try {\r\n        await api(path, body)\r\n        feedback.textContent = success\r\n        return true\r\n    } catch {\r\n        feedback.textContent = \'Opslaan of verbinden mislukt. Controleer de NAS en probeer opnieuw.\'\r\n        return false\r\n    }\r\n}\r\n$(\'login\').onsubmit = async event => {\r\n    event.preventDefault()\r\n    const body = {user: $(\'user\').value, password: $(\'pass\').value, remember: $(\'remember\').checked}\r\n    $(\'pass\').value = \'\'\r\n    await action(\'/login\', body, $(\'feedback\'), \'Verbinden\xe2\x80\xa6\')\r\n}\r\n$(\'ch\').onchange = async () => {\r\n    $(\'ch\').disabled = true\r\n    await action(\'/kanaal\', {channel: Number($(\'ch\').value)}, $(\'hint\'), \'Kanaal wisselen\xe2\x80\xa6\')\r\n    $(\'ch\').disabled = false\r\n}\r\n$(\'save\').onclick = () => action(\'/bewaar\', {channel}, $(\'hint\'), \'Kanaal opgeslagen.\')\r\n$(\'meters\').oninput = () => { dirty = true }\r\n$(\'reset\').onclick = () => { points = defaults(); dirty = true; draw() }\r\n$(\'measurement\').onsubmit = async event => {\r\n    event.preventDefault()\r\n    $(\'save-measurement\').disabled = true\r\n    const savedPoints = points.map(point => [...point])\r\n    const meters = $(\'meters\').valueAsNumber\r\n    const ok = await action(\'/meting\', {channel, points: savedPoints, meters}, $(\'note\'), \'Meetinstellingen opgeslagen op de QNAP.\')\r\n    if (ok && JSON.stringify(points) === JSON.stringify(savedPoints) && meters === $(\'meters\').valueAsNumber) dirty = false\r\n    $(\'save-measurement\').disabled = false\r\n}\r\nfunction position(event) {\r\n    const rect = canvas.getBoundingClientRect()\r\n    return [(event.clientX - rect.left) * 800 / rect.width, (event.clientY - rect.top) * 600 / rect.height]\r\n}\r\ncanvas.onpointerdown = event => {\r\n    const [x, y] = position(event)\r\n    drag = points.findIndex(([a, b]) => Math.abs(x - a) < 35 && y > b - 60 && y < b + 35)\r\n    if (drag >= 0) canvas.setPointerCapture(event.pointerId)\r\n}\r\ncanvas.onpointermove = event => {\r\n    if (drag < 0) return\r\n    const [x, y] = position(event)\r\n    points[drag] = [Math.round(Math.max(20, Math.min(780, x))), Math.round(Math.max(55, Math.min(575, y)))]\r\n    dirty = true\r\n    draw()\r\n}\r\ncanvas.onlostpointercapture = () => { drag = -1 }\r\n\r\nasync function statusLoop() {\r\n    try {\r\n        const state = await (await api(\'/status\')).json()\r\n        if (channel !== state.channel) {\r\n            channel = state.channel\r\n            dirty = false\r\n            changePreview(preview)\r\n        }\r\n        if (!dirty && drag < 0) {\r\n            points = state.calibration?.points || defaults()\r\n            $(\'meters\').value = state.calibration?.meters ?? \'\'\r\n            draw()\r\n        }\r\n        if (!$(\'ch\').disabled) $(\'ch\').value = channel\r\n        $(\'save\').disabled = state.saved === channel || !state.connected\r\n        $(\'camera\').textContent = (state.saved === channel ? \'Winkeldeurbel\' : \'Home Hub\') + \' \xc2\xb7 \' + channel\r\n        $(\'login\').hidden = state.running\r\n        $(\'restart\').textContent = !state.remembered ? \'Bewaar de Hub-login op de QNAP om automatisch te hervatten.\'\r\n            : dirty || !state.calibration || state.saved !== channel ? \'Klik op Meting opslaan om dit kanaal en de meetinstellingen na een herstart te gebruiken.\'\r\n            : \'Na een herstart hervat de QNAP de meting op kanaal \' + channel + \' met de opgeslagen meetpunten en afstand.\'\r\n        $(\'status\').textContent = (preview ? \'\' : \'Livebeeld verborgen \xc2\xb7 \') + state.message\r\n    } catch (error) {\r\n        if (error.status === 403 && !personalKey) {\r\n            sessionStorage.removeItem(\'settings-session\')\r\n            location.reload()\r\n            return\r\n        }\r\n        $(\'status\').textContent = \'QNAP niet bereikbaar of toegang geweigerd.\'\r\n    }\r\n    setTimeout(statusLoop, 1000)\r\n}\r\nasync function previewLoop() {\r\n    const requestVersion = version\r\n    if (preview) {\r\n        try {\r\n            const next = await createImageBitmap(await (await api(\'/beeld\')).blob())\r\n            if (requestVersion === version) {\r\n                if (picture) picture.close()\r\n                picture = next\r\n                draw()\r\n            } else next.close()\r\n        } catch {\r\n            if (requestVersion === version && picture) {\r\n                picture.close()\r\n                picture = null\r\n                draw()\r\n            }\r\n        }\r\n    }\r\n    setTimeout(previewLoop, picture ? 90 : 700)\r\n}\r\nconst gallery = new Map()\r\nconst viewer = $(\'gallery-viewer\')\r\nconst editor = $(\'photo-editor\')\r\nconst cursors = [null]\r\nlet viewedPhoto, beforeNext, galleryTimer, galleryVersion = 0\r\n$(\'close-viewer\').onclick = () => viewer.close()\r\nviewer.addEventListener(\'close\', () => {\r\n    $(\'viewer-photo\').removeAttribute(\'src\')\r\n    if (viewedPhoto && gallery.get(viewedPhoto.name)?.url !== viewedPhoto.url) {\r\n        URL.revokeObjectURL(viewedPhoto.url)\r\n    }\r\n    viewedPhoto = null\r\n})\r\n$(\'download-photo\').onclick = () => {\r\n    if (!viewedPhoto) return\r\n    const link = document.createElement(\'a\')\r\n    link.href = viewedPhoto.url\r\n    link.download = viewedPhoto.name\r\n    link.click()\r\n}\r\n\r\nfunction passageDate(name) {\r\n    const [, y, m, d, h, min, s] = /^(\\d{4})(\\d\\d)(\\d\\d)T(\\d\\d)(\\d\\d)(\\d\\d)/.exec(name)\r\n    return new Date(y + \'-\' + m + \'-\' + d + \'T\' + h + \':\' + min + \':\' + s + \'Z\')\r\n}\r\n\r\nasync function galleryCard(name) {\r\n    const blob = await (await api(\'/fotos/\' + name)).blob()\r\n    const url = URL.createObjectURL(blob)\r\n    const date = passageDate(name)\r\n    const row = document.createElement(\'li\')\r\n    const button = document.createElement(\'button\')\r\n    const image = document.createElement(\'img\')\r\n    image.alt = \'\'\r\n    image.loading = \'lazy\'\r\n    image.src = url\r\n    const stamp = document.createElement(\'time\')\r\n    stamp.dateTime = date.toISOString()\r\n    button.append(image, stamp)\r\n    const card = {row, url, stamp, date}\r\n    button.onclick = () => {\r\n        viewedPhoto = {name, url}\r\n        $(\'viewer-date\').textContent = stamp.textContent\r\n        $(\'viewer-photo\').src = url\r\n        const {speed, color, vehicle} = card.entry\r\n        $(\'photo-speed\').value = speed ?? \'\'\r\n        $(\'photo-speed\').readOnly = speed !== null\r\n        $(\'photo-color\').value = color\r\n        $(\'photo-learn\').checked = false\r\n        $(\'photo-vehicle\').value = vehicle\r\n        $(\'photo-feedback\').textContent = \'\'\r\n        editor.hidden = !key || !$(\'photo-color\').options.length\r\n        viewer.showModal()\r\n    }\r\n    row.append(button)\r\n    return card\r\n}\r\n\r\nconst dayFilter = $(\'day-filter\'), hourFilter = $(\'hour-filter\')\r\nfor (let i = 0; i < 24; i++) {\r\n    const hour = String(i).padStart(2, \'0\')\r\n    hourFilter.add(new Option(hour + \':00 \xe2\x80\x93 \' + hour + \':59\', hour))\r\n}\r\nconst filters = {dag: dayFilter, uur: hourFilter, min: $(\'min-filter\'), max: $(\'max-filter\'),\r\n    kleur: $(\'color-filter\'), type: $(\'vehicle-filter\'), richting: $(\'direction-filter\')}\r\nlet applied = \'\'\r\nfunction periodQuery() { return new URLSearchParams(applied) }\r\nfunction selectedFilters() {\r\n    const query = new URLSearchParams()\r\n    for (const [key, field] of Object.entries(filters)) if (field.value) query.set(key, field.value)\r\n    return query\r\n}\r\nfunction refreshSelection() {\r\n    filters.max.setCustomValidity(\'\')\r\n    if (filters.min.value && filters.max.value && +filters.min.value > +filters.max.value)\r\n        filters.max.setCustomValidity(\'Kies een maximum dat minstens zo hoog is als het minimum.\')\r\n    for (const field of Object.values(filters)) if (!field.reportValidity()) return\r\n    applied = selectedFilters().toString()\r\n    cursors.length = 1\r\n    changeGallery()\r\n    updatePhotoStats()\r\n}\r\nfor (const field of Object.values(filters)) field.onchange = refreshSelection\r\n$(\'all-photos\').onclick = () => {\r\n    for (const field of Object.values(filters)) field.value = \'\'\r\n    refreshSelection()\r\n}\r\n$(\'fast-photos\').onclick = () => {\r\n    filters.min.value = filters.min.value === \'36\' && !filters.max.value ? \'\' : \'36\'\r\n    filters.max.value = \'\'\r\n    refreshSelection()\r\n}\r\n\r\nasync function archiveLoop() {\r\n    const request = ++galleryVersion\r\n    clearTimeout(galleryTimer)\r\n    try {\r\n        const query = periodQuery()\r\n        if (cursors.at(-1)) query.set(\'voor\', cursors.at(-1))\r\n        const {photos, more} = await (await api(\'/foto-overzicht?\' + query)).json()\r\n        if (request !== galleryVersion) return\r\n        const loaded = await Promise.allSettled(photos.map(async entry => ({\r\n            entry, card: gallery.get(entry.name) || await galleryCard(entry.name)\r\n        })))\r\n        if (request !== galleryVersion) {\r\n            for (const result of loaded) {\r\n                if (result.status !== \'fulfilled\') continue\r\n                const {entry, card} = result.value\r\n                if (gallery.get(entry.name) !== card && viewedPhoto?.url !== card.url) URL.revokeObjectURL(card.url)\r\n            }\r\n            return\r\n        }\r\n        const names = new Set()\r\n        const rows = []\r\n        for (const result of loaded) {\r\n            if (result.status !== \'fulfilled\') continue\r\n            const {entry, card} = result.value\r\n            card.entry = entry\r\n            card.stamp.textContent = card.date.toLocaleString(\'nl-NL\', {timeZone: \'Europe/Amsterdam\'}) + \' \xc2\xb7 \' +\r\n                (entry.speed === null ? \'Snelheid onbekend\' : entry.speed + \' km/h\') +\r\n                \' \xc2\xb7 \' + ({\'A-B\':\'A \xe2\x86\x92 B\', \'B-A\':\'B \xe2\x86\x92 A\'}[entry.direction] || \'Richting onbekend\') +\r\n                \' \xc2\xb7 \' + entry.color + \' \xc2\xb7 \' + entry.vehicle\r\n            gallery.set(entry.name, card)\r\n            names.add(entry.name)\r\n            rows.push(card.row)\r\n        }\r\n        if (rows.some((row, index) => $(\'rows\').children[index] !== row) ||\r\n            $(\'rows\').children.length !== rows.length) $(\'rows\').replaceChildren(...rows)\r\n        if (!query.size && cursors.length === 1) {\r\n            const image = $(\'photo\')\r\n            const previousUrl = image.getAttribute(\'src\')\r\n            const card = gallery.get(names.values().next().value)\r\n            if (card) image.src = card.url\r\n            else image.removeAttribute(\'src\')\r\n            image.hidden = !card\r\n            $(\'empty\').hidden = Boolean(card)\r\n            if (previousUrl && previousUrl !== card?.url && previousUrl !== viewedPhoto?.url &&\r\n                ![...gallery.values()].some(entry => entry.url === previousUrl)) {\r\n                URL.revokeObjectURL(previousUrl)\r\n            }\r\n        }\r\n        for (const [name, card] of gallery) {\r\n            if (names.has(name)) continue\r\n            gallery.delete(name)\r\n            if (viewedPhoto?.url !== card.url && $(\'photo\').getAttribute(\'src\') !== card.url) {\r\n                URL.revokeObjectURL(card.url)\r\n            }\r\n        }\r\n        beforeNext = more ? photos.at(-1)?.name : null\r\n        $(\'older-photos\').disabled = !beforeNext\r\n        $(\'newer-photos\').disabled = cursors.length === 1\r\n        $(\'archive-status\').textContent = rows.length ? \'\'\r\n            : \'Geen opgeslagen passages op deze pagina.\'\r\n    } catch {\r\n        if (request === galleryVersion) $(\'archive-status\').textContent = \'Foto\xe2\x80\x99s zijn tijdelijk niet bereikbaar.\'\r\n    } finally {\r\n        if (request === galleryVersion) galleryTimer = setTimeout(archiveLoop, 4000)\r\n    }\r\n}\r\n\r\nfunction changeGallery() {\r\n    beforeNext = null\r\n    $(\'older-photos\').disabled = true\r\n    $(\'newer-photos\').disabled = true\r\n    $(\'fast-photos\').setAttribute(\'aria-pressed\', String(filters.min.value === \'36\' && !filters.max.value))\r\n    archiveLoop()\r\n}\r\n$(\'older-photos\').onclick = () => { if (beforeNext) { cursors.push(beforeNext); changeGallery() } }\r\n$(\'newer-photos\').onclick = () => { if (cursors.length > 1) { cursors.pop(); changeGallery() } }\r\n\r\nfunction statsTable(title, labels, key, counts) {\r\n    const table = document.createElement(\'table\')\r\n    table.createCaption().textContent = title\r\n    for (const label of labels) {\r\n        const row = table.insertRow()\r\n        const heading = document.createElement(\'th\')\r\n        heading.scope = \'row\'\r\n        heading.textContent = label\r\n        row.append(heading)\r\n        row.insertCell().textContent = counts.reduce((total, entry) =>\r\n            total + (entry[key] === label ? entry.count : 0), 0).toLocaleString(\'nl-NL\')\r\n    }\r\n    return table\r\n}\r\n\r\nconst speedNumber = new Intl.NumberFormat(\'nl-NL\', { maximumFractionDigits: 1 })\r\n\r\nfunction renderSpeedBars(id, entries, unit = \'\') {\r\n    const container = $(id)\r\n    if (!entries.length) {\r\n        container.textContent = \'Geen snelheidsmetingen beschikbaar.\'\r\n        return\r\n    }\r\n    const scale = Math.max(1, ...entries.map(entry => entry.value))\r\n    container.replaceChildren(...entries.map(({ label, value }) => {\r\n        const row = document.createElement(\'div\')\r\n        row.className = \'speed-bar-row\'\r\n        const name = document.createElement(\'span\')\r\n        name.textContent = label\r\n        const track = document.createElement(\'div\')\r\n        track.className = \'speed-bar-track\'\r\n        track.setAttribute(\'aria-hidden\', \'true\')\r\n        const fill = document.createElement(\'span\')\r\n        fill.className = \'speed-bar-fill\'\r\n        fill.style.width = (value / scale * 100) + \'%\'\r\n        track.append(fill)\r\n        const number = document.createElement(\'span\')\r\n        number.textContent = speedNumber.format(value) + unit\r\n        row.append(name, track, number)\r\n        return row\r\n    }))\r\n}\r\n\r\nfunction renderOverallSpeed(counts) {\r\n    const measured = counts.reduce((total, entry) => total + entry.measured, 0)\r\n    const sum = counts.reduce((total, entry) => total + entry.average * entry.measured, 0)\r\n    $(\'overall-speed\').textContent = measured ? speedNumber.format(sum / measured) + \' km/h\' : \'\xe2\x80\x94\'\r\n    $(\'overall-speed-label\').textContent = \'Gemiddelde snelheid van de selectie \xc2\xb7 \' +\r\n        speedNumber.format(measured) + (measured === 1 ? \' meting\' : \' metingen\')\r\n    renderSpeedBars(\'speed-distribution\', measured ? [\r\n        { label: \'< 25 km/h\', value: counts.reduce((total, entry) => total + entry.under25, 0) },\r\n        { label: \'25\xe2\x80\x9335 km/h\', value: counts.reduce((total, entry) => total + entry.from25to35, 0) },\r\n        { label: \'> 35 km/h\', value: counts.reduce((total, entry) => total + entry.above35, 0) }\r\n    ] : [])\r\n}\r\n\r\nfunction renderSpeedStats(counts) {\r\n    const groups = new Map()\r\n    for (const row of counts) {\r\n        const group = groups.get(row.color) || {color:row.color, count:0, measured:0, sum:0,\r\n            minimum:null, maximum:null, under25:0, from25to35:0, above35:0}\r\n        for (const key of [\'count\',\'measured\',\'under25\',\'from25to35\',\'above35\']) group[key] += row[key]\r\n        if (row.measured) {\r\n            group.sum += row.average * row.measured\r\n            group.average = group.sum / group.measured\r\n            group.minimum = Math.min(group.minimum ?? Infinity, row.minimum)\r\n            group.maximum = Math.max(group.maximum ?? -Infinity, row.maximum)\r\n        }\r\n        groups.set(row.color, group)\r\n    }\r\n    const entries = [...groups.values()]\r\n    $(\'color-speed-heading\').textContent = \'Gemiddelde snelheid per kleur \xc2\xb7 \' + (periodQuery().get(\'type\') || \'Alle typen\')\r\n    renderSpeedBars(\'color-speeds\', entries.filter(entry => entry.measured)\r\n        .sort((a, b) => b.average - a.average)\r\n        .map(entry => ({ label: entry.color, value: entry.average })), \' km/h\')\r\n    if (!entries.length) {\r\n        $(\'speed-stats\').textContent = \'Geen foto\xe2\x80\x99s voor deze selectie.\'\r\n        return\r\n    }\r\n    const table = document.createElement(\'table\')\r\n    table.setAttribute(\'aria-label\', \'Snelheidsmetingen per kleur in km/h\')\r\n    const columns = [\'Kleur\', \'Foto\xe2\x80\x99s\', \'Met snelheid\', \'Gem. km/h\', \'Min. km/h\',\r\n        \'Max. km/h\', \'< 25 km/h\', \'25\xe2\x80\x9335 km/h\', \'> 35 km/h\']\r\n    const header = table.createTHead().insertRow()\r\n    for (const column of columns) {\r\n        const heading = document.createElement(\'th\')\r\n        heading.scope = \'col\'\r\n        heading.textContent = column\r\n        header.append(heading)\r\n    }\r\n    const format = value => value == null ? \'\xe2\x80\x94\' : speedNumber.format(value)\r\n    const rows = table.createTBody()\r\n    for (const entry of entries) {\r\n        const row = rows.insertRow()\r\n        const heading = document.createElement(\'th\')\r\n        heading.scope = \'row\'\r\n        heading.textContent = entry.color\r\n        row.append(heading)\r\n        const values = [entry.count, entry.measured, entry.average, entry.minimum, entry.maximum,\r\n            entry.under25, entry.from25to35, entry.above35]\r\n        for (const value of values) row.insertCell().textContent = format(value)\r\n    }\r\n    $(\'speed-stats\').replaceChildren(table)\r\n}\r\n\r\nasync function updatePhotoStats() {\r\n    try {\r\n        const period = periodQuery().toString()\r\n        const stats = await (await api(\'/foto-statistieken?\' + period)).json()\r\n        if (period !== periodQuery().toString()) return\r\n        for (const [id, values] of [[\'photo-color\', stats.colors], [\'photo-vehicle\', stats.vehicles]]) {\r\n            const select = $(id)\r\n            if (!select.options.length) {\r\n                for (const value of values) select.add(new Option(value, value))\r\n            }\r\n        }\r\n        const cars = stats.counts.filter(entry => entry.vehicle === \'Personenauto\')\r\n        const vans = stats.counts.filter(entry => entry.vehicle === \'Bestelauto\')\r\n        for (const [field, values] of [[filters.kleur, stats.colors], [filters.type, stats.vehicles]]) {\r\n            if (field.options.length === 1) for (const value of values) field.add(new Option(value, value))\r\n        }\r\n        const total = stats.counts.reduce((sum, row) => sum + row.count, 0)\r\n        $(\'filter-count\').textContent = total + (total === 1 ? \' foto\' : \' foto\xe2\x80\x99s\') + \' \xc2\xb7 \' +\r\n            stats.overall.measured + (stats.overall.measured === 1 ? \' meting\' : \' metingen\')\r\n        renderOverallSpeed([stats.overall])\r\n        renderSpeedStats(stats.counts)\r\n        $(\'photo-stats\').replaceChildren(\r\n            statsTable(\'Voertuigtypen\', stats.vehicles, \'vehicle\', stats.counts),\r\n            statsTable(\'Kleuren van personenauto\xe2\x80\x99s\', stats.colors, \'color\', cars),\r\n            statsTable(\'Kleuren van bestelauto\xe2\x80\x99s\', stats.colors, \'color\', vans)\r\n        )\r\n        const gb = bytes => (bytes / 1e9).toLocaleString(\'nl-NL\', {maximumFractionDigits: 3}) + \' GB\'\r\n        $(\'photo-storage\').textContent = gb(stats.bytes) + \' aan foto\xe2\x80\x99s. Boven \' + gb(stats.limit) +\r\n            \' ruimt de QNAP de oudste foto\xe2\x80\x99s onder 25 km/h eerst op.\' +\r\n            (stats.bytes > stats.limit && !stats.eligible ? \' Er zijn geen geschikte foto\xe2\x80\x99s om automatisch te verwijderen.\' : \'\')\r\n    } catch {\r\n        $(\'photo-storage\').textContent = \'Statistieken zijn tijdelijk niet bereikbaar.\'\r\n    }\r\n}\r\n\r\nasync function changePhoto(path, data) {\r\n    if (!viewedPhoto) return\r\n    const name = viewedPhoto.name\r\n    const controls = [...editor.querySelectorAll(\'button\')]\r\n    controls.forEach(button => button.disabled = true)\r\n    try {\r\n        await api(path, {name, ...data})\r\n        if (viewedPhoto?.name === name) {\r\n            if (path === \'/foto-verwijderen\') viewer.close()\r\n            else {\r\n                if (data.speed !== null) $(\'photo-speed\').readOnly = true\r\n                $(\'photo-feedback\').textContent = \'Gegevens opgeslagen.\'\r\n            }\r\n        }\r\n        archiveLoop()\r\n        updatePhotoStats()\r\n    } catch {\r\n        $(\'photo-feedback\').textContent = \'Wijziging mislukt. Open de foto opnieuw of meld je opnieuw aan.\'\r\n    } finally {\r\n        controls.forEach(button => button.disabled = false)\r\n    }\r\n}\r\neditor.onsubmit = event => {\r\n    event.preventDefault()\r\n    const speed = $(\'photo-speed\')\r\n    changePhoto(\'/foto-bewerken\', {\r\n        speed: speed.value === \'\' || speed.readOnly ? null : speed.valueAsNumber,\r\n        color: $(\'photo-color\').value, vehicle: $(\'photo-vehicle\').value,\r\n        learn: $(\'photo-learn\').checked\r\n    })\r\n}\r\n$(\'remove-photo\').onclick = () => {\r\n    if (confirm(\'Deze foto definitief verwijderen?\')) changePhoto(\'/foto-verwijderen\', {})\r\n}\r\n\r\nconst measurementsDialog = $(\'measurements-dialog\')\r\nconst measurementPages = [null]\r\nlet nextMeasurementPage\r\n\r\nasync function loadMeasurements() {\r\n    const status = $(\'measurements-status\')\r\n    const cursor = measurementPages.at(-1)\r\n    $(\'measurements-newer\').disabled = $(\'measurements-older\').disabled = true\r\n    status.textContent = \'Metingen laden\xe2\x80\xa6\'\r\n    try {\r\n        const path = \'/metingen\' + (cursor ? \'?voor=\' + encodeURIComponent(cursor) : \'\')\r\n        const {measurements, more} = await (await api(path)).json()\r\n        if (!measurements.length && measurementPages.length > 1) {\r\n            measurementPages.pop()\r\n            return loadMeasurements()\r\n        }\r\n        nextMeasurementPage = more ? measurements.at(-1).name : null\r\n        const rows = document.createDocumentFragment()\r\n        for (const measurement of measurements) {\r\n            const row = rows.appendChild(document.createElement(\'tr\'))\r\n            const date = passageDate(measurement.name).toLocaleString(\'nl-NL\')\r\n            const values = [date, measurement.speed + \' km/h\', measurement.channel,\r\n                measurement.direction?.replace(\'-\', \' \xe2\x86\x92 \'), measurement.dark == null ? \'\xe2\x80\x94\' : measurement.dark ? \'Nachtstand\' : \'Daglicht\',\r\n                measurement.vehicle, measurement.color]\r\n            for (const value of values) row.insertCell().textContent = value ?? \'\xe2\x80\x94\'\r\n            const photoCell = row.insertCell()\r\n            const photoReason = {\r\n                pending: \'Wordt beoordeeld\',\r\n                person: \'Persoon gedetecteerd\',\r\n                no_vehicle: \'Geen voertuig bevestigd\',\r\n                unavailable: \'Herkenning niet beschikbaar\',\r\n                busy: \'Fotowachtrij vol\',\r\n                interrupted: \'Beoordeling onderbroken\',\r\n                error: \'Opslaan mislukt\',\r\n                saved: \'Foto niet meer beschikbaar\',\r\n                saved_dark: \'Foto niet meer beschikbaar\'\r\n            }\r\n            photoCell.textContent = measurement.photo ? \'\' : photoReason[measurement.photo_status] ?? \'\xe2\x80\x94\'\r\n            if (measurement.photo) {\r\n                const link = document.createElement(\'a\')\r\n                link.href = \'/fotos/\' + measurement.name\r\n                link.textContent = \'Bekijk foto\'\r\n                link.target = \'_blank\'\r\n                link.rel = \'noopener\'\r\n                photoCell.append(link)\r\n            }\r\n            const remove = document.createElement(\'button\')\r\n            remove.textContent = \'Verwijder\'\r\n            remove.setAttribute(\'aria-label\', \'Verwijder meting van \' + date)\r\n            remove.onclick = async () => {\r\n                if (!key) {\r\n                    measurementsDialog.close()\r\n                    settingsDialog.showModal()\r\n                    return\r\n                }\r\n                if (!confirm(\'Meting van \' + date + \' definitief verwijderen uit het metingenoverzicht?\')) return\r\n                remove.disabled = true\r\n                try {\r\n                    await api(\'/meting-verwijderen\', {name: measurement.name})\r\n                    await loadMeasurements()\r\n                } catch {\r\n                    status.textContent = \'De meting kon niet worden verwijderd.\'\r\n                    remove.disabled = false\r\n                }\r\n            }\r\n            row.insertCell().append(remove)\r\n        }\r\n        $(\'measurements-rows\').replaceChildren(rows)\r\n        status.textContent = measurements.length ? \'\' : \'Er zijn nog geen metingen.\'\r\n        $(\'measurements-newer\').disabled = measurementPages.length === 1\r\n        $(\'measurements-older\').disabled = !nextMeasurementPage\r\n    } catch {\r\n        status.textContent = \'De metingen zijn tijdelijk niet bereikbaar.\'\r\n    }\r\n}\r\n\r\n$(\'open-measurements\').onclick = () => {\r\n    measurementPages.splice(1)\r\n    measurementsDialog.showModal()\r\n    loadMeasurements()\r\n}\r\n$(\'close-measurements\').onclick = () => measurementsDialog.close()\r\n$(\'measurements-refresh\').onclick = loadMeasurements\r\n$(\'measurements-newer\').onclick = () => {\r\n    measurementPages.pop()\r\n    loadMeasurements()\r\n}\r\n$(\'measurements-older\').onclick = () => {\r\n    if (!nextMeasurementPage) return\r\n    measurementPages.push(nextMeasurementPage)\r\n    loadMeasurements()\r\n}\r\n\r\n$(\'logout\').onclick = async () => {\r\n    try { await api(\'/uitloggen\', {}) }\r\n    finally {\r\n        sessionStorage.removeItem(\'access\')\r\n        sessionStorage.removeItem(\'settings-session\')\r\n        location.replace(\'/\')\r\n    }\r\n}\r\nasync function startSite() {\r\n    if (!key) {\r\n        settingsDialog.oncancel = event => event.preventDefault()\r\n        settingsDialog.showModal()\r\n        return\r\n    }\r\n    try { await api(\'/status\') }\r\n    catch {\r\n        sessionStorage.removeItem(\'access\')\r\n        sessionStorage.removeItem(\'settings-session\')\r\n        location.replace(\'/\')\r\n        return\r\n    }\r\n    document.body.classList.remove(\'locked\')\r\n    draw()\r\n    statusLoop()\r\n    previewLoop()\r\n    archiveLoop()\r\n    updatePhotoStats()\r\n    setInterval(updatePhotoStats, 30000)\r\n}\r\nstartSite()\r\n</script></body></html>\r\n'
ROOT = Path(os.environ.get("DATA_DIR", "/data"))
ADDRESS = os.environ.get("SITE_ADDRESS", "192.168.68.122:8765")
SITE_HOSTS = {ADDRESS.lower(), "192.168.68.120:8765", "hano-nas:8765", "hano-nas.local:8765"}
"""Resolve a paired Reolink device again for every RTSP connection."""
import os
import socket
import subprocess
import time
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path


def local_names(name):
    """Ask the LAN for the configured host, even on systems without mDNS NSS."""
    for group, port, suffix, qclass in (("224.0.0.251", 5353, ".local", 32769),
                                       ("224.0.0.252", 5355, "", 1)):
        labels = (name + suffix).encode("ascii").split(b".")
        query = b"".join(bytes([len(part)]) + part for part in labels) + b"\0"
        token = os.urandom(2)
        packet = token + bytes.fromhex("00000001000000000000") + query + b"\0\1" + qclass.to_bytes(2)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(.75)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255 if suffix else 1)
                sock.sendto(packet, (group, port))
                reply, (ip, _) = sock.recvfrom(4096)
                if reply[:2] == token and len(reply) >= 12 and reply[2] & 128:
                    yield ip
        except OSError:
            continue


def hints(name):
    if os.name != "nt":
        try:
            yield str(IPv4Address((Path(os.getenv("DATA_DIR", "/data")) / "hub-last.txt").read_text().strip()))
        except (OSError, ValueError):
            pass
        if os.getenv("HUB_HINT"):
            yield str(IPv4Address(os.environ["HUB_HINT"]))
    yield name
    yield name + ".local"
    yield from local_names(name)


def neighbors(mac):
    if os.name == "nt":
        rows = subprocess.check_output(
            ["arp.exe", "-a"], creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=3, encoding="ascii", errors="replace"
        ).splitlines()
        column = 1
    else:
        with open("/proc/net/arp", encoding="ascii") as table:
            rows = table.readlines()
        column = 3
    for row in rows:
        fields = row.lower().replace("-", ":").split()
        if len(fields) > column and fields[column] == mac:
            yield fields[0]


def discover_hub(name, mac, network):
    # Only use the paired LAN device, even after DHCP reassigns its old address.
    def paired():
        return [ip for ip in neighbors(mac) if IPv4Address(ip) in network]

    checked = set()

    def reachable():
        for ip in paired():
            if ip in checked:
                continue
            checked.add(ip)
            try:
                with socket.create_connection((ip, 554), timeout=1.5):
                    if ip in paired():
                        return ip
            except OSError:
                pass

    address = reachable()
    if address:
        return address
    for host in hints(name):
        try:
            ip = socket.gethostbyname(host)
            if IPv4Address(ip) in network and ip not in checked:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                    probe.sendto(b"", (ip, 9))
                time.sleep(.35)
                address = reachable()
                if address:
                    return address
        except OSError:
            pass
    # Ask local ONVIF video devices to announce themselves. No authentication
    # or untrusted service URLs are used. Only the paired MAC is accepted.
    import uuid
    probe = (
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        'xmlns:n="http://www.onvif.org/ver10/network/wsdl"><s:Header>'
        '<a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action>'
        f'<a:MessageID>urn:uuid:{uuid.uuid4()}</a:MessageID>'
        '<a:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To></s:Header>'
        '<s:Body><d:Probe><d:Types>n:NetworkVideoTransmitter</d:Types>'
        '</d:Probe></s:Body></s:Envelope>'
    ).encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        udp.sendto(probe, ("239.255.255.250", 3702))
        end = time.monotonic() + 2
        while time.monotonic() < end:
            udp.settimeout(max(.01, end - time.monotonic()))
            try:
                _, (ip, _) = udp.recvfrom(8192)
            except socket.timeout:
                break
            if IPv4Address(ip) in network:
                udp.sendto(b"", (ip, 9))
    address = reachable()
    if address:
        return address
    if checked:
        raise ConnectionError("RTSP")
    raise LookupError("HANOHUB")


def hub_address(name):
    network = IPv4Network(os.environ.get("GALLERY_NETWORK", "192.168.68.0/24"))
    mac = os.environ.get("HUB_MAC", "ec:71:db:4b:69:85").lower().replace("-", ":")
    if os.name == "nt" or os.environ.get("HUB_VERIFY_MAC") == "1":
        address = discover_hub(name, mac, network)
        if os.name != "nt":
            try:
                cache = Path(os.getenv("DATA_DIR", "/data")) / "hub-last.txt"
                if not cache.exists() or cache.read_text() != address:
                    cache.write_text(address)
            except OSError:
                pass
        return address
    # Isolated Docker bridge: the host's neighbour table is not visible.
    for host in (name, name + ".local"):
        try:
            ip = socket.gethostbyname(host)
            if IPv4Address(ip) in network:
                return ip
        except OSError:
            continue
    raise LookupError("HANOHUB")

HUB = os.environ.get("HUB_HOST", "HANOHUB")
GALLERY_NETWORK = ip_network(os.environ.get("GALLERY_NETWORK", "192.168.68.0/24"))
DEFAULT_POINTS = [[70, 336], [723, 371]]
PHOTO_NAME = re.compile(r"\d{8}T\d{12}Z-[0-9a-f]{8}\.jpg")
LOCK = threading.Lock()
SETTINGS_LOCK = threading.Lock()
AUTH_LOCK = threading.Lock()
sessions = {}
login_attempts = {}
SESSION_SECONDS = 8 * 60 * 60
PHOTO_LIMIT = 100_000_000_000
PHOTO_PAGE_SIZE = 30
PHOTO_LOCK = threading.Lock()
COLORS = ("Onbekend", "Wit", "Zwart", "Grijs", "Zilver", "Rood", "Blauw", "Groen",
          "Geel", "Oranje", "Bruin", "Beige", "Overig")
VEHICLES = ("Onbekend", "Personenauto", "Bestelauto", "Motor", "Overig")
CAPTURES = queue.Queue(maxsize=3)


def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def store(path, data):
    temporary = path.with_suffix(".tmp")
    with os.fdopen(os.open(temporary, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "wb") as file:
        file.write(data)
        if path.parent == ROOT:
            file.flush()
            os.fsync(file.fileno())
    temporary.replace(path)
    if path.parent == ROOT and os.name == "posix":
        fd = os.open(ROOT, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def store_json(path, value):
    store(path, json.dumps(value).encode("utf-8"))


from functools import lru_cache
from zoneinfo import ZoneInfo


@lru_cache(maxsize=8192)
def local_hour(prefix):
    try:
        utc = datetime.strptime(prefix, "%Y%m%dT%H").replace(tzinfo=timezone.utc)
        return utc.astimezone(ZoneInfo("Europe/Amsterdam")).strftime("%Y-%m-%d %H")
    except ValueError:
        return ""


def time_filter(query):
    day = query.get("dag", [""])[0]
    hour = query.get("uur", [""])[0]
    if not day and not hour:
        return "1", ()
    if day:
        datetime.strptime(day, "%Y-%m-%d")
    if hour and not re.fullmatch("[01][0-9]|2[0-3]", hour):
        raise ValueError
    return "local_hour(substr(name,1,11)) LIKE ?", ((day or "%") + " " + (hour or "%"),)


PHOTO_SOURCE = "(SELECT p.*, m.direction FROM photo p LEFT JOIN measurement m ON m.name=p.name)"
MEASURE_SOURCE = "(SELECT m.*, p.color, p.vehicle FROM measurement m LEFT JOIN photo p ON p.name=m.name)"


def archive_filter(query):
    period, args = time_filter(query)
    clauses, values = [period], list(args)
    for key, op in (("min", ">="), ("max", "<=")):
        value = query.get(key, [""])[0]
        if value:
            if not re.fullmatch("[0-9]{1,5}", value):
                raise ValueError
            clauses.append("speed " + op + " ?")
            values.append(int(value))
    if query.get("snel") == ["1"]:
        clauses.append("speed > 35")
    for key, column, choices in (("kleur", "color", COLORS), ("type", "vehicle", VEHICLES),
                                 ("richting", "direction", ("A-B", "B-A", "Onbekend"))):
        value = query.get(key, [""])[0]
        if value:
            if value not in choices:
                raise ValueError
            if key == "richting" and value == "Onbekend":
                clauses.append("direction IS NULL")
            else:
                clauses.append(column + " = ?")
                values.append(value)
    return " AND ".join(clauses), values


def open_archive():
    database = sqlite3.connect(ROOT / "foto-index.sqlite", check_same_thread=False)
    database.create_function("local_hour", 1, local_hour, deterministic=True)
    database.row_factory = sqlite3.Row
    with database:
        database.execute("""
            CREATE TABLE IF NOT EXISTS photo (
                name TEXT PRIMARY KEY, size INTEGER NOT NULL, speed INTEGER,
                color TEXT NOT NULL DEFAULT 'Onbekend', vehicle TEXT NOT NULL DEFAULT 'Onbekend'
            )
        """)
        database.execute("CREATE INDEX IF NOT EXISTS fast_photo ON photo(name) WHERE speed > 35")
        database.execute("""CREATE TABLE IF NOT EXISTS recognition (
            name TEXT PRIMARY KEY, features TEXT NOT NULL, color TEXT, vehicle TEXT
        )""")
        database.execute("DELETE FROM recognition WHERE color IS NULL AND vehicle IS NULL AND name NOT IN (SELECT name FROM photo)")
        database.execute("CREATE INDEX IF NOT EXISTS slow_photo ON photo(name) WHERE speed < 25")
        database.execute("CREATE TEMP TABLE found (name TEXT PRIMARY KEY, size INTEGER)")
        database.executemany("INSERT INTO found VALUES (?, ?)", (
            (entry.name, entry.stat(follow_symlinks=False).st_size)
            for entry in os.scandir(photos)
            if PHOTO_NAME.fullmatch(entry.name) and entry.is_file(follow_symlinks=False)
        ))
        database.execute("DELETE FROM photo WHERE name NOT IN (SELECT name FROM found)")
        database.execute("""
            INSERT INTO photo(name, size, color, vehicle)
            SELECT name, size, 'Onbekend', 'Onbekend' FROM found WHERE true
            ON CONFLICT(name) DO UPDATE SET size = excluded.size
        """)
        database.execute("DROP TABLE found")
        database.execute("""CREATE TABLE IF NOT EXISTS measurement (
            name TEXT PRIMARY KEY, speed INTEGER NOT NULL, channel INTEGER, direction TEXT
        )""")
        columns = {column[1] for column in database.execute("PRAGMA table_info(measurement)")}
        if "dark" not in columns:
            database.execute("ALTER TABLE measurement ADD COLUMN dark INTEGER")
        if "photo_status" not in columns:
            database.execute("ALTER TABLE measurement ADD COLUMN photo_status TEXT")
        database.execute("""UPDATE measurement SET photo_status = CASE
            WHEN EXISTS(SELECT 1 FROM photo WHERE photo.name = measurement.name) THEN 'saved'
            ELSE 'interrupted' END WHERE photo_status = 'pending'""")
        database.execute("CREATE TABLE IF NOT EXISTS migration (name TEXT PRIMARY KEY)")
        if database.execute("INSERT OR IGNORE INTO migration VALUES ('measurements-v1')").rowcount:
            database.execute("""INSERT INTO measurement(name, speed)
                SELECT name, speed FROM photo WHERE speed IS NOT NULL""")
        # Verbatim A-B/B-A labels from the original 24 December passage images.
        if database.execute("INSERT OR IGNORE INTO migration VALUES ('direction-20261224')").rowcount:
            database.executemany("UPDATE measurement SET direction=? WHERE name=? AND direction IS NULL", (
                ("A-B", "20261224T150208892115Z-2da1cea9.jpg"),
                ("A-B", "20261224T150240443717Z-f8002aad.jpg"),
                ("B-A", "20261224T150302695634Z-4d53c21e.jpg"),
                ("B-A", "20261224T150305813798Z-5278c9b0.jpg"),
                ("B-A", "20261224T150319441243Z-b1291174.jpg"),
                ("A-B", "20261224T150505268425Z-92851084.jpg"),
                ("B-A", "20261224T150536161921Z-95e93ec8.jpg"),
                ("B-A", "20261224T150604770833Z-d89d4d3d.jpg"),
                ("A-B", "20261224T150731486175Z-fbf22015.jpg"),
                ("B-A", "20261224T150756212202Z-03fc2721.jpg"),
                ("B-A", "20261224T150817008761Z-7ce62ac7.jpg"),
                ("A-B", "20261224T150839315795Z-42f2706e.jpg"),
                ("B-A", "20261224T151018864733Z-7d1a70eb.jpg"),
                ("B-A", "20261224T151049253003Z-40f15277.jpg"),
                ("B-A", "20261224T151107443810Z-4161ac8c.jpg"),
                ("A-B", "20261224T151159023465Z-aaad5242.jpg"),
                ("B-A", "20261224T151255461292Z-22dfdc96.jpg"),
                ("A-B", "20261224T151318464926Z-38d0d6a6.jpg"),
                ("B-A", "20261224T151617149993Z-a2f2bba1.jpg"),
                ("A-B", "20261224T151713879134Z-db1219ae.jpg"),
                ("A-B", "20261224T151731980714Z-899111da.jpg"),
                ("B-A", "20261224T151818445226Z-673b5c10.jpg"),
                ("A-B", "20261224T151836430362Z-3efaa3c7.jpg"),
                ("B-A", "20261224T151910901773Z-ecafc33f.jpg"),
                ("A-B", "20261224T151926423060Z-2df0cb20.jpg"),
                ("B-A", "20261224T151942189302Z-0f4e833c.jpg"),
                ("A-B", "20261224T152027892454Z-bf51b3df.jpg"),
                ("B-A", "20261224T152037256120Z-3205c3af.jpg"),
                ("B-A", "20261224T152041598622Z-fa14c259.jpg"),
                ("A-B", "20261224T152044697229Z-3c26f2db.jpg"),
                ("A-B", "20261224T152048056568Z-27a1ad95.jpg"),
                ("B-A", "20261224T152328876291Z-f2d08aa4.jpg"),
                ("B-A", "20261224T152341687164Z-ccad1168.jpg"),
                ("B-A", "20261224T152448432378Z-ee7e8e28.jpg"),
                ("A-B", "20261224T152616724475Z-dcaa2696.jpg"),
                ("B-A", "20261224T152755854185Z-35c85b4f.jpg"),
                ("A-B", "20261224T152850383071Z-36544fae.jpg"),
                ("A-B", "20261224T152903369138Z-1ebb8f71.jpg"),
                ("B-A", "20261224T153121432281Z-eac6a3f7.jpg"),
                ("B-A", "20261224T153225895266Z-2c393d94.jpg"),
                ("B-A", "20261224T153343007113Z-676d32cc.jpg"),
                ("B-A", "20261224T153346049394Z-15a87c5d.jpg"),
                ("A-B", "20261224T153438868854Z-843884b2.jpg"),
                ("A-B", "20261224T153800351287Z-4d81a029.jpg"),
                ("A-B", "20261224T153938283254Z-8adc82b2.jpg"),
                ("B-A", "20261224T154040474538Z-886ecd48.jpg"),
                ("A-B", "20261224T154219562917Z-2365d4b0.jpg"),
                ("B-A", "20261224T154300241041Z-865f1ea4.jpg"),
                ("B-A", "20261224T154327589135Z-aa1f3094.jpg"),
                ("B-A", "20261224T154351223290Z-439c1a8a.jpg"),
                ("B-A", "20261224T154404739489Z-e34c0019.jpg"),
                ("A-B", "20261224T154535359501Z-cd474659.jpg"),
            ))
        # Reolink playback, local time 16:12 (cyclists) and 16:18 (pedestrians).
        if database.execute("INSERT OR IGNORE INTO migration VALUES ('direction-video-20261224')").rowcount:
            database.executemany("UPDATE measurement SET direction=? WHERE name=? AND direction IS NULL", (
                ("A-B", "20261224T151220284048Z-efabe22e.jpg"),
                ("B-A", "20261224T151821971895Z-dc1cfa4b.jpg"),
            ))
    return database


def remove_photo(name):
    with archive:
        (photos / name).unlink(missing_ok=True)
        archive.execute("DELETE FROM photo WHERE name = ?", (name,))
        archive.execute("DELETE FROM recognition WHERE name = ?", (name,))


def clean_archive():
    with PHOTO_LOCK:
        used = archive.execute("SELECT coalesce(sum(size), 0) FROM photo").fetchone()[0]
        while used > PHOTO_LIMIT:
            batch = archive.execute(
                "SELECT name, size FROM photo WHERE speed < 25 ORDER BY name LIMIT 100"
            ).fetchall()
            if not batch:
                break
            for name, size in batch:
                remove_photo(name)
                used -= size
                if used <= PHOTO_LIMIT:
                    return


def archive_maintenance():
    while True:
        try:
            clean_archive()
        except (OSError, sqlite3.Error) as error:
            print(f"Fotoarchief opschonen mislukt: {error}", file=sys.stderr)
        time.sleep(60)


def calibration(value):
    points, meters = value["points"], float(value["meters"])
    if not math.isfinite(meters) or not 0.1 <= meters <= 200 or len(points) != 2:
        raise ValueError()
    clean = []
    for x, y in points:
        if not (20 <= x <= 780 and 55 <= y <= 575):
            raise ValueError()
        clean.append([round(x), round(y)])
    if clean[0] == clean[1]:
        raise ValueError()
    return {"points": clean, "meters": meters}


@dataclass
class VehicleTrack:
    box: tuple
    stamp: float
    velocity: float = 0
    sightings: int = 1
    first_crossing: tuple | None = None
    completed: bool = False
    best: tuple | None = None
    gray: object = None
    last_seen: float | None = None
    pending: tuple | None = None
    motion_steps: int = 0


def box_center(box):
    return (box[0] + box[2]) / 2


def overlap(a, b):
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1])
    return intersection / (area - intersection) if intersection else 0


class LineMotion:
    """Pair separate motion onsets at the two calibrated lines when no vehicle is tracked."""
    def __init__(self, points):
        self.points = points
        self.previous = None
        self.active = [False, False]
        self.first = None
        self.until = -math.inf

    def update(self, stamp, gray, frame, enabled, dark):
        if not enabled:
            self.previous = self.first = None
            self.active = [False, False]
            return []
        strips = [gray.crop((x-6, y-22, x+6, y+22))
                  for x, y in self.points]
        previous, self.previous = self.previous, strips
        if previous is None or stamp < self.until:
            return []
        from PIL import ImageChops
        active = [sum(ImageChops.difference(a, b).histogram()[26:]) > .2 * a.width * a.height
                  for a, b in zip(strips, previous)]
        starts = [i for i in range(2) if active[i] and not self.active[i]]
        self.active = active
        if len(starts) == 2:
            self.first = None
        if len(starts) != 1:
            return []
        line = starts[0]
        if self.first is None or stamp - self.first[1] > 9:
            self.first = line, stamp
            return []
        elapsed = stamp - self.first[1]
        if line == self.first[0]:
            return []
        self.first = None
        if elapsed < .25:
            return []
        self.until = stamp + 1
        return [(elapsed, "A-B" if line else "B-A", (0, frame, None, None, dark))]


class LightMode:
    """Require sustained changes so headlights and shadows don't switch modes."""
    def __init__(self):
        self.dark = None
        self.since = None

    def update(self, stamp, brightness, sky=None):
        # The upper centre of this camera sees the sky, even when the road
        # and brick houses are dark. Ignore isolated lamps and headlights.
        if sky is not None:
            brightness = max(brightness, sky * .8)
        if self.dark is None:
            self.dark = brightness < 115
        switch = brightness > 125 if self.dark else brightness < 105
        if not switch:
            self.since = None
        elif self.since is None or stamp < self.since:
            self.since = stamp
        elif stamp - self.since >= 4:
            self.dark = not self.dark
            self.since = None
        return self.dark


class VehicleTracker:
    def __init__(self, points, flow=None):
        self.lines = [point[0] for point in points]
        self.tracks = []
        self.last = None
        self.flow = flow
        self.history = deque(maxlen=12)

    def update(self, stamp, detections, frame, dark, person, gray=None):
        if self.last is not None and stamp <= self.last:
            self.tracks.clear()
            self.history.clear()
        self.last = stamp
        self.tracks = [track for track in self.tracks if stamp - track.stamp <= .75 and
                       (track.last_seen is None or stamp - track.last_seen <= .85)]
        available = set(range(len(detections)))
        pairs = []
        for index, track in enumerate(self.tracks):
            elapsed = stamp - track.stamp
            x = box_center(track.box)
            predicted = x + track.velocity * elapsed
            for candidate, (_, _, box) in enumerate(detections):
                dx = box_center(box) - x
                dy = abs(box[3] - track.box[3])
                drift = abs(box_center(box) - predicted)
                # Perspective accelerates the apparent motion near the center of this wide-angle view.
                # The first match has no velocity estimate yet.
                tolerance = 850 if track.sightings == 1 and not track.motion_steps else 440
                if dy <= 80 and abs(dx) <= 38 + 1000 * elapsed and drift <= 45 + tolerance * elapsed:
                    if abs(track.velocity) > 65 and dx * track.velocity < 0 and abs(dx) > 25:
                        continue
                    pairs.append((drift + dy * 1.4 - 20 * overlap(track.box, box), index, candidate))
        matched = set()
        passages = []
        assignments = []
        for _, index, candidate in sorted(pairs):
            if index in matched or candidate not in available:
                continue
            matched.add(index)
            available.remove(candidate)
            assignments.append((index, detections[candidate], True))
        if self.flow is not None and gray is not None:
            for index, track in enumerate(self.tracks):
                if index in matched or track.gray is None:
                    continue
                box = self.flow(track.gray, gray, track.box)
                if box is not None:
                    assignments.append((index, (0, 7, box), False))
        for index, (score, kind, box), observed in assignments:
            track = self.tracks[index]
            start, end = box_center(track.box), box_center(box)
            elapsed = stamp - track.stamp
            crossed = [(line, (position - start) / (end - start))
                       for line, position in enumerate(self.lines)
                       if start < position <= end or end <= position < start]
            direction = 1 if end > start else -1
            track.velocity = .4 * track.velocity + .6 * (end - start) / elapsed
            if observed:
                track.sightings += 1
                track.last_seen = stamp
            elif abs(end - start) >= 3:
                track.motion_steps += 1
            if observed and not person and min(self.lines) - 25 <= end <= max(self.lines) + 25:
                quality = score - abs(end - sum(self.lines) / 2) / 800
                if track.best is None or quality > track.best[0]:
                    track.best = quality, frame, kind, box, dark
            for line, fraction in sorted(crossed, key=lambda crossing: crossing[1]):
                when = track.stamp + elapsed * fraction
                first = track.first_crossing
                if first is None or first[0] == line or first[2] != direction:
                    track.first_crossing = line, when, direction
                elif not track.completed and track.pending is None and .25 <= when - first[1] <= 9:
                    track.pending = (when - first[1], "A-B" if line == 1 else "B-A",
                                     track.best if not person else None)
                else:
                    track.first_crossing = line, when, direction
            confirmed = track.sightings >= 3 or (track.sightings >= 2 and track.motion_steps >= 2)
            if track.pending and confirmed:
                passages.append(track.pending)
                track.pending = None
                track.completed = True
            track.stamp, track.box, track.gray = stamp, box, gray
        for candidate in sorted(available):
            score, kind, box = detections[candidate]
            track = VehicleTrack(box, stamp, gray=gray, last_seen=stamp)
            if not person:
                track.best = score - abs(box_center(box) - sum(self.lines) / 2) / 800, frame, kind, box, dark
            if self.flow is not None and gray is not None:
                later_box, later_gray, later_stamp = box, gray, stamp
                for past_stamp, past_gray in reversed(self.history):
                    if stamp - past_stamp > .65:
                        break
                    past_box = self.flow(later_gray, past_gray, later_box)
                    if past_box is None:
                        break
                    start, end = box_center(past_box), box_center(later_box)
                    for line, position in enumerate(self.lines):
                        if start < position <= end or end <= position < start:
                            when = past_stamp + (later_stamp - past_stamp) * (position - start) / (end - start)
                            track.first_crossing = line, when, 1 if end > start else -1
                    later_box, later_gray, later_stamp = past_box, past_gray, past_stamp
            self.tracks.append(track)
        if gray is not None:
            self.history.append((stamp, gray))
        return passages


class VehicleRecognition:
    def __init__(self):
        import cv2
        import numpy

        self.cv, self.np = cv2, numpy
        cv2.setNumThreads(4)
        directory = ROOT / "model"
        directory.mkdir(exist_ok=True)
        names = ("deploy.prototxt", "mobilenet_iter_73000.caffemodel")
        for name in names:
            path = directory / name
            if not path.exists():
                url = "https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/master/" + name
                with urlopen(url, timeout=30) as response:
                    data = response.read(25_000_001)
                if not 0 < len(data) <= 25_000_000:
                    raise ValueError("Ongeldig modelbestand")
                store(path, data)
        self.net = cv2.dnn.readNetFromCaffe(*(str(directory / name) for name in names))
        self.lock = threading.Lock()
        self.night_net = None
        try:
            night_path = directory / "yolox_tiny.onnx"
            if not night_path.exists():
                url = ("https://github.com/Megvii-BaseDetection/YOLOX/releases/download/"
                       "0.1.1rc0/yolox_tiny.onnx")
                with urlopen(url, timeout=30) as response:
                    data = response.read(30_000_001)
                if not 0 < len(data) <= 30_000_000:
                    raise ValueError("Ongeldig nachtmodelbestand")
                store(night_path, data)
            self.night_net = cv2.dnn.readNetFromONNX(str(night_path))
        except Exception as error:
            print(f"Nachtmodel niet beschikbaar ({type(error).__name__}); standaardmodel wordt gebruikt.", flush=True)
        grids, strides = [], []
        for stride in (8, 16, 32):
            y, x = numpy.mgrid[:416 // stride, :416 // stride]
            grids.append(numpy.stack((x, y), axis=-1).reshape(-1, 2))
            strides.extend([stride] * x.size)
        self.night_grid = numpy.concatenate(grids)
        self.night_strides = numpy.array(strides)[:, None]

    def objects(self, bgr):
        cv, np = self.cv, self.np
        blob = cv.dnn.blobFromImage(bgr, 1 / 127.5, (300, 300), (127.5,) * 3)
        with self.lock:
            self.net.setInput(blob)
            return self.net.forward().reshape(-1, 7).copy()

    def candidates(self, detections, points, size, offset=(0, 0), minimum_score=.65):
        width, height = size
        ox, oy = offset
        candidates = []
        for _, kind, score, left, top, right, bottom in detections:
            if int(kind) not in (6, 7, 14) or score < minimum_score:
                continue
            box = (ox + max(0, round(left * width)), oy + max(0, round(top * height)),
                   ox + min(width, round(right * width)), oy + min(height, round(bottom * height)))
            l, t, r, b = box
            if r - l >= 24 and b - t >= 18 and any(
                l - 12 <= x <= r + 12 and t - 22 <= y <= b + 22 for x, y in points
            ):
                candidates.append((float(score), int(kind), box))
        return candidates

    @staticmethod
    def sees_person(detections):
        return any(int(row[1]) == 15 and row[2] >= .25 for row in detections)

    def detect(self, image, point, *, other_point=None):
        bgr = self.cv.cvtColor(self.np.asarray(image), self.cv.COLOR_RGB2BGR)
        detections = self.objects(bgr)
        if self.sees_person(detections):
            return None
        points = (point,) if other_point is None else (point, other_point)
        candidates = self.candidates(detections, points, image.size)
        if not candidates or (other_point is not None and len(candidates) != 1):
            return None
        _, kind, box = max(candidates)
        return kind, image.crop(box)

    def brighten(self, bgr):
        cv, np = self.cv, self.np
        lab = cv.cvtColor(bgr, cv.COLOR_BGR2LAB)
        contrast = cv.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(lab[:, :, 0])
        lab[:, :, 0] = np.uint8(255 * np.power(contrast / 255, .72))
        return cv.cvtColor(lab, cv.COLOR_LAB2BGR)

    def motion(self, before, after, box):
        cv, np = self.cv, self.np
        height, width = before.shape
        l, t, r, b = box
        l, t, r, b = max(0, l + 5), max(0, t + 5), min(width, r - 5), min(height, b - 5)
        if r - l < 12 or b - t < 12:
            return None
        corners = cv.goodFeaturesToTrack(before[t:b, l:r], 36, .025, 5)
        if corners is None or len(corners) < 6:
            return None
        corners += np.float32((l, t))
        moved, valid, _ = cv.calcOpticalFlowPyrLK(before, after, corners, None, winSize=(23, 23), maxLevel=3)
        if moved is None:
            return None
        back, reverse, _ = cv.calcOpticalFlowPyrLK(after, before, moved, None, winSize=(23, 23), maxLevel=3)
        if back is None:
            return None
        good = valid.ravel().astype(bool) & reverse.ravel().astype(bool)
        good &= np.linalg.norm((back - corners).reshape(-1, 2), axis=1) < 2.5
        offsets = (moved - corners).reshape(-1, 2)[good]
        if len(offsets) < 6:
            return None
        center = np.median(offsets, axis=0)
        inliers = offsets[np.linalg.norm(offsets - center, axis=1) <= 6]
        if len(inliers) < 6 or len(inliers) < len(offsets) * .65:
            return None
        dx, dy = map(round, np.median(inliers, axis=0))
        if abs(dx) > 160 or abs(dy) > 55:
            return None
        return box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy

    def night_objects(self, bgr):
        cv, np = self.cv, self.np
        height, width = bgr.shape[:2]
        scale = 416 / max(height, width)
        w, h = round(width * scale), round(height * scale)
        padded = np.full((416, 416, 3), 114, dtype=np.uint8)
        padded[:h, :w] = cv.resize(bgr, (w, h))
        blob = cv.dnn.blobFromImage(padded)
        with self.lock:
            self.night_net.setInput(blob)
            outputs = self.night_net.forward()[0].copy()
        scores = outputs[:, 4:5] * outputs[:, 5:]
        classes = scores.argmax(axis=1)
        confidence = scores.max(axis=1)
        mask = np.isin(classes, (0, 2, 3, 5, 7)) & (confidence >= .25)
        boxes = outputs[mask, :4].copy()
        boxes[:, :2] = (boxes[:, :2] + self.night_grid[mask]) * self.night_strides[mask] / scale
        boxes[:, 2:] = np.exp(boxes[:, 2:]) * self.night_strides[mask] / scale
        result = []
        kinds = {0: 15, 2: 7, 3: 14, 5: 6, 7: 6}
        for (x, y, w, h), score, kind in zip(boxes, confidence[mask], classes[mask]):
            result.append((0, kinds[kind], float(score), (x - w / 2) / width, (y - h / 2) / height,
                           (x + w / 2) / width, (y + h / 2) / height))
        return result

    def traffic(self, image, points, light, stamp):
        cv, np = self.cv, self.np
        bgr = cv.cvtColor(np.asarray(image), cv.COLOR_RGB2BGR)
        width, height = image.size
        top = max(0, min(y for _, y in points) - 135)
        bottom = min(height, max(y for _, y in points) + 150)
        street = bgr[top:bottom:4, ::4]
        sky = bgr[height//7:height//3:4, width//4:3*width//4:4]
        dark = light.update(stamp, np.median(cv.cvtColor(street, cv.COLOR_BGR2GRAY)),
                            np.median(cv.cvtColor(sky, cv.COLOR_BGR2GRAY)))
        if dark and self.night_net is not None:
            detections = self.night_objects(bgr[top:bottom])
            confidence = .29
        else:
            crop = bgr[top:bottom]
            detections = self.objects(self.brighten(crop) if dark else crop)
            confidence = .38 if dark else .46
        scans = [(detections, width, bottom - top, 0, top)]
        person = any(self.sees_person(rows) for rows, *_ in scans)
        candidates = []
        for rows, w, h, ox, oy in scans:
            for _, kind, score, left, upper, right, lower in rows:
                if int(kind) not in (6, 7, 14) or score < confidence:
                    continue
                box = (ox + max(0, round(left * w)), oy + max(0, round(upper * h)),
                       ox + min(w, round(right * w)), oy + min(h, round(lower * h)))
                l, t, r, b = box
                if r - l >= 24 and b - t >= 18 and min(y for _, y in points) - 30 <= b <= bottom:
                    candidates.append((float(score), int(kind), box))
        unique = []
        for candidate in sorted(candidates, reverse=True):
            if all(overlap(candidate[2], known[2]) < .35 for known in unique):
                unique.append(candidate)
        return unique, dark, person

    def photo_contains_person(self, image, dark):
        cv = self.cv
        bgr = cv.cvtColor(self.np.asarray(image), cv.COLOR_RGB2BGR)
        if self.sees_person(self.objects(bgr)):
            return True
        if not dark:
            return False
        if self.night_net is not None and any(
            self.sees_person(self.night_objects(bgr[:, left:right]))
            for left, right in ((0, 480), (320, 800))
        ):
            return True
        adjusted = self.brighten(bgr)
        return self.sees_person(self.objects(adjusted)) or any(
            self.sees_person(self.objects(adjusted[:, left:right]))
            for left, right in ((0, 480), (320, 800))
        )


def pixel_color(h, s, v):
    if v < 64:
        return "Zwart"
    if s < 42:
        if v > 205:
            return "Wit"
        return "Grijs" if v < 155 else "Zilver"
    if h < 10 or h >= 232:
        return "Rood"
    if h < 28:
        return "Bruin" if v < 146 else "Oranje"
    if h < 48:
        return "Beige" if s < 100 else "Geel"
    if h < 115:
        return "Groen"
    if h < 185:
        return "Blauw"
    return "Overig"


def vehicle_features(crop):
    width, height = crop.size
    paint = crop.crop((width // 5, height * 2 // 5, width * 4 // 5, height * 4 // 5))
    pixels = list(paint.resize((20, 12)).convert("HSV").getdata())
    counts = [0] * len(COLORS)
    for pixel in pixels:
        counts[COLORS.index(pixel_color(*pixel))] += 1
    color = [count / len(pixels) for count in counts]
    light = sum(pixel[2] for pixel in pixels) / len(pixels)
    shape = [value / 255 for value in crop.convert("L").resize((12, 8)).getdata()]
    mean = sum(shape) / len(shape)
    return color, [min(width / height, 5) / 5] + [value - mean for value in shape], light


def learned_label(vector, samples, feature, column, limit):
    neighbors = []
    for sample in samples:
        if sample[column] is None:
            continue
        previous = json.loads(sample["features"])[feature]
        distance = math.sqrt(sum((a - b) ** 2 for a, b in zip(vector, previous)) / len(vector))
        if feature == 1:
            distance += abs(vector[0] - previous[0]) / 2
        if distance <= limit:
            neighbors.append((distance, sample[column]))
    closest = sorted(neighbors)[:3]
    if len(closest) >= 2 and len({label for _, label in closest}) == 1:
        return closest[0][1]
    return None


def classify_vehicle(kind, palette, shape, light, samples):
    dominant = max(range(len(COLORS)), key=palette.__getitem__)
    color = "Onbekend"
    if light >= 50:
        color = learned_label(palette, samples, 0, "color", .12) or (
            COLORS[dominant] if palette[dominant] >= .55 else "Onbekend")
    vehicle = "Overig" if kind == 14 else (
        learned_label(shape, samples, 1, "vehicle", .13) or ("Overig" if kind == 6 else "Onbekend"))
    return color, vehicle


def train_archive(points):
    with PHOTO_LOCK:
        if archive.execute("SELECT 1 FROM migration WHERE name = 'archive-training-v1'").fetchone():
            return
        rows = archive.execute("""SELECT p.name, p.color, p.vehicle, r.features
            FROM photo p LEFT JOIN recognition r ON r.name = p.name
            WHERE (p.color != 'Onbekend' OR p.vehicle != 'Onbekend')
              AND r.color IS NULL AND r.vehicle IS NULL""").fetchall()
    trained = 0
    for row in rows:
        features = row["features"]
        if features is None:
            try:
                with Image.open(photos / row["name"]) as source:
                    image = source.convert("RGB").resize((800, 600), Image.Resampling.LANCZOS)
                detected = recognition.detect(image, points[0], other_point=points[1])
                if detected is None:
                    continue
                palette, shape, _ = vehicle_features(detected[1])
                features = json.dumps([palette, shape])
            except OSError:
                continue
        with PHOTO_LOCK, archive:
            trained += archive.execute("""INSERT INTO recognition(name, features, color, vehicle)
                SELECT p.name, ?, nullif(p.color, 'Onbekend'), nullif(p.vehicle, 'Onbekend')
                FROM photo p WHERE p.name = ? AND p.color = ? AND p.vehicle = ?
                ON CONFLICT(name) DO UPDATE SET color = excluded.color, vehicle = excluded.vehicle
                WHERE recognition.color IS NULL AND recognition.vehicle IS NULL""",
                (features, row["name"], row["color"], row["vehicle"])).rowcount
    with PHOTO_LOCK, archive:
        archive.execute("INSERT OR IGNORE INTO migration VALUES ('archive-training-v1')")
    print(f"Herkenning aangevuld met {trained} archieffoto's.", flush=True)


def save_photo(selection, config, passage, channel, now, name, speed):
    elapsed, direction = passage
    _, frame, kind, box, dark = selection
    image = frame.reformat(width=800, height=600, format="rgb24").to_image()
    if recognition.photo_contains_person(image, dark):
        return "person"
    status = "saved_dark" if dark else "saved"
    color = vehicle = "Onbekend"
    if box is not None:
        palette, shape, light = vehicle_features(image.crop(box))
        with PHOTO_LOCK:
            samples = archive.execute("""SELECT features, color, vehicle FROM recognition
                WHERE color IS NOT NULL OR vehicle IS NOT NULL ORDER BY rowid DESC LIMIT 1000""").fetchall()
        color, vehicle = classify_vehicle(kind, palette, shape, light, samples)
    image = frame.to_image()
    image = ImageOps.autocontrast(image, cutoff=1, preserve_tone=True)
    image = image.filter(ImageFilter.UnsharpMask(radius=1.3, percent=70, threshold=4))
    sx, sy = image.width / 800, image.height / 600
    speed_font = ImageFont.load_default(size=max(1, round(34 * sy)))
    label_font = ImageFont.load_default(size=max(1, round(18 * sy)))
    draw = ImageDraw.Draw(image)
    for label, (x, y) in zip("AB", config["points"]):
        draw.line((x * sx, (y - 22) * sy, x * sx, (y + 22) * sy), fill="#63ffcf", width=max(1, round(4 * sx)))
        draw.text(((x - 6) * sx, (y - 45) * sy), label, fill="#ffffff", font=label_font, stroke_width=2, stroke_fill="#0b141a")
    draw.rectangle((0, 0, image.width, 82 * sy), fill="#0b141a")
    draw.text((18 * sx, 5 * sy), f"{speed} km/u  |  {direction}", fill="#63ffcf", font=speed_font)
    draw.text((18 * sx, 50 * sy), f"{now:%d-%m-%Y %H:%M:%S} UTC  |  Kanaal {channel}  |  {elapsed:.2f} s",
              fill="white", font=label_font)
    output = io.BytesIO()
    image.save(output, "JPEG", quality=95, subsampling=0)
    with PHOTO_LOCK, archive:
        store(photos / name, output.getbuffer())
        archive.execute("INSERT INTO photo(name, size, speed, color, vehicle) VALUES (?, ?, ?, ?, ?)",
                        (name, output.tell(), speed, color, vehicle))
        if box is not None:
            archive.execute("INSERT INTO recognition(name, features) VALUES (?, ?)",
                            (name, json.dumps([palette, shape])))
    return status


def process_captures():
    while True:
        selection, config, passage, channel, now, name, speed = CAPTURES.get()
        try:
            status = save_photo(selection, config, passage, channel, now, name, speed)
        except Exception as error:
            print(f"Passagefoto overgeslagen: {error}", file=sys.stderr)
            status = "error"
        with PHOTO_LOCK, archive:
            archive.execute("UPDATE measurement SET photo_status = ? WHERE name = ?", (status, name))


def connect(user, password):
    global latest, message
    failures = 0
    while True:
        with LOCK:
            channel, version = channel_now, revision
            config = settings.get(str(channel))
            latest = None
            message = f"Verbinden met kanaal {channel}..."
        tracker = VehicleTracker(config["points"], recognition.motion) if config and recognition else None
        motion = LineMotion(config["points"]) if config else None
        light = LightMode()
        last_tracking = -math.inf
        last_detection = -math.inf
        last_person = -math.inf
        dark = person = False
        stage = "Hub zoeken"
        try:
            address = hub_address(HUB)
            stage = "RTSP openen"
            url = f'rtsp://{quote(user, safe="")}:{quote(password, safe="")}@{address}:554/Preview_{channel:02d}_main'
            with av.open(url, options={"rtsp_transport": "tcp", "allowed_media_types": "video"},
                         timeout=(8, 6)) as source:
                stage = "Videobeeld ontvangen"
                last_preview = -math.inf
                last_change = time.monotonic()
                for frame in source.decode(video=0):
                    with LOCK:
                        if version != revision:
                            break
                    stamp = frame.time if frame.time is not None else time.monotonic()
                    if time.monotonic() - last_change > 15:
                        raise TimeoutError("Geen nieuwe beelden")
                    image = frame.reformat(width=800, height=600, format="rgb24").to_image()
                    if stamp < last_preview or stamp - last_preview >= 0.065:
                        output = io.BytesIO()
                        image.save(output, "JPEG", quality=84)
                        with LOCK:
                            if version != revision:
                                break
                            latest = time.monotonic(), output.getvalue(), stamp
                            message = (
                                ("Alleen bewegingsmeting zonder foto's." if config else "Stel de meetlijnen in.")
                                if recognition is None else
                                ("Licht meten…" if light.dark is None else
                                 ("Nachtstand" if dark else "Daglicht") + " · Voertuigen volgen tussen de meetlijnen.") if config else
                                "Sla de meetlijnen en afstand op om te meten."
                            )
                        if last_preview == -math.inf:
                            print(f"Livebeeld ontvangen op kanaal {channel}.", flush=True)
                        failures = 0
                        last_change = time.monotonic()
                        last_preview = stamp
                    if motion is None or 0 <= stamp - last_tracking < .07:
                        continue
                    last_tracking = stamp
                    detections = []
                    if tracker and not 0 <= stamp - last_detection < (.21 if dark else .16):
                        last_detection = stamp
                        detections, dark, person = recognition.traffic(image, config["points"], light, stamp)
                        if person and stamp - last_person > 4:
                            print("Persoon in beeld; geen passagefoto van dit beeld.", flush=True)
                        if person:
                            last_person = stamp
                    gray = image.convert("L")
                    passages = tracker.update(stamp, detections, frame, dark, person,
                                              recognition.np.asarray(gray)) if tracker else []
                    idle = not tracker or (not person and not tracker.tracks and not passages)
                    passages.extend(motion.update(stamp, gray, frame, idle, dark))
                    for elapsed, direction, selection in passages:
                        with SETTINGS_LOCK:
                            if version != revision:
                                break
                            now = datetime.now(timezone.utc)
                            name = now.strftime("%Y%m%dT%H%M%S%fZ") + "-" + secrets.token_hex(4) + ".jpg"
                            speed = round(config["meters"] * 3.6 / elapsed)
                            status = "person" if selection is None else "pending"
                            if not tracker:
                                status, selection = "unavailable", None
                            with PHOTO_LOCK, archive:
                                archive.execute("""INSERT INTO measurement(name, speed, channel, direction, photo_status, dark)
                                    VALUES (?, ?, ?, ?, ?, ?)""",
                                    (name, speed, channel, direction, status, int(dark) if tracker else None))
                            if selection is not None:
                                try:
                                    CAPTURES.put_nowait((selection, config, (elapsed, direction), channel, now, name, speed))
                                except queue.Full:
                                    with PHOTO_LOCK, archive:
                                        archive.execute("UPDATE measurement SET photo_status = 'busy' WHERE name = ?",
                                                        (name,))
                if version != revision:
                    continue
                raise EOFError("Stream afgesloten")
        except Exception as error:
            if version != revision:
                continue
            denied = stage == "RTSP openen" and (
                getattr(error, "errno", None) in (401, 403)
                or re.search(r"\b(401|403)\b|unauthorized|forbidden", str(error), re.I)
            )
            failures = min(failures + 1, 5)
            delay = 300 if denied else min(30, 2 ** failures)
            if denied:
                reason = "Toegang geweigerd door de Hub. Controleer de inloggegevens."
            elif stage == "Hub zoeken":
                reason = ("Hub gevonden, RTSP-poort 554 niet bereikbaar."
                          if isinstance(error, ConnectionError) else "Home Hub nog niet gevonden.")
            else:
                reason = f"{stage} mislukt op kanaal {channel}."
            with LOCK:
                if revision != version:
                    continue
                latest = None
                message = f"{reason} Nieuwe poging over {delay} s."
            # Never include exception text: PyAV may include the login URL.
            print(f"{message} ({type(error).__name__})", flush=True)
            until = time.monotonic() + delay
            while version == revision and time.monotonic() < until:
                time.sleep(.25)



class Page(BaseHTTPRequestHandler):
    def trusted_peer(self):
        peer = self.client_address[0]
        return (ip_address(peer) in GALLERY_NETWORK or
                load_json(ROOT / "browser-station.json", None) == peer)

    def local_host(self):
        if self.trusted_peer():
            return self.headers.get("Host", "").lower()
        return ""

    def log_message(self, *args):
        pass

    def authorized(self):
        key = self.headers.get("X-Key", "")
        supplied = hashlib.sha256(key.encode()).hexdigest()
        if secrets.compare_digest(supplied, os.environ["ACCESS_HASH"]):
            return True
        with AUTH_LOCK:
            return sessions.get(key, 0) > time.monotonic()

    def settings_login(self, body):
        peer = self.client_address[0]
        if not self.trusted_peer():
            return self.send_error(403)
        username, password = body["user"], body["password"]
        if not all(isinstance(value, str) and value for value in (username, password)):
            raise ValueError()
        now = time.monotonic()
        with AUTH_LOCK:
            for address in list(login_attempts):
                if login_attempts[address][0] <= now:
                    del login_attempts[address]
            until, attempts = login_attempts.get(peer, (now + 60, 0))
            if attempts >= 5:
                return self.send_error(429)
            login_attempts[peer] = until, attempts + 1
        credentials = load_json(ROOT / "hub-login.json", None)
        if not credentials:
            return self.send_error(409)
        user_ok = secrets.compare_digest(username.encode(), credentials[0].encode())
        password_ok = secrets.compare_digest(password.encode(), credentials[1].encode())
        if not (user_ok and password_ok):
            return self.send_error(403)
        with AUTH_LOCK:
            for token in list(sessions):
                if sessions[token] <= now:
                    del sessions[token]
            token = secrets.token_urlsafe(32)
            sessions[token] = now + SESSION_SECONDS
        self.reply(json.dumps({"session": token}).encode(), "application/json")

    def reply(self, body, mime, status=200, headers=None):
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, str(value))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def do_GET(self):
        if self.path.startswith("/koppel/"):
            peer = ip_address(self.client_address[0])
            digest = hashlib.sha256(self.path[8:].encode()).hexdigest()
            if (self.headers.get("Host", "").lower() not in SITE_HOSTS
                    or not any(peer in ip_network(net) for net in
                               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
                    or not secrets.compare_digest(digest, os.getenv("PAIR_HASH", ""))):
                return self.send_error(403)
            with AUTH_LOCK:
                target = ROOT / "browser-station.json"
                if target.exists():
                    return self.send_error(403)
                store_json(target, str(peer))
            return self.reply(b"", "text/plain", 303, {"Location": "/", "Referrer-Policy": "no-referrer"})
        if self.local_host() not in SITE_HOSTS:
            return self.send_error(403)
        if self.path == "/":
            return self.reply(PAGE, "text/html; charset=utf-8")
        url = urlsplit(self.path)
        if not self.authorized():
            return self.send_error(403)
        if self.path == "/status":
            with LOCK:
                result = {
                    "message": message, "channel": channel_now, "saved": saved,
                    "connected": bool(latest and time.monotonic() - latest[0] < 3),
                    "running": bool(worker and worker.is_alive()),
                    "calibration": settings.get(str(channel_now)),
                    "remembered": (ROOT / "hub-login.json").exists(),
                }
            return self.reply(json.dumps(result).encode(), "application/json")
        if self.path == "/beeld":
            with LOCK:
                picture, channel, saved_channel = latest, channel_now, saved
            if picture and time.monotonic() - picture[0] < 3:
                return self.reply(picture[1], "image/jpeg", headers={
                    "X-Time": picture[2], "X-Channel": channel, "X-Saved": saved_channel,
                })
            return self.send_error(404)
        if self.path == "/fotos":
            with PHOTO_LOCK:
                names = [row[0] for row in archive.execute("SELECT name FROM photo ORDER BY name DESC LIMIT 30")]
            return self.reply(json.dumps(names).encode(), "application/json")
        if url.path == "/metingen":
            before = parse_qs(url.query).get("voor", ["~"])[0]
            if before != "~" and not PHOTO_NAME.fullmatch(before):
                return self.send_error(400)
            with PHOTO_LOCK:
                entries = [dict(row) for row in archive.execute("""SELECT m.name, m.speed, m.channel,
                    m.direction, m.dark, m.photo_status, p.name IS NOT NULL AS photo, p.color, p.vehicle
                    FROM measurement m LEFT JOIN photo p ON p.name = m.name
                    WHERE m.name < ? ORDER BY m.name DESC LIMIT ?""",
                    (before, PHOTO_PAGE_SIZE + 1))]
            return self.reply(json.dumps({"measurements": entries[:PHOTO_PAGE_SIZE],
                                          "more": len(entries) > PHOTO_PAGE_SIZE}).encode(),
                              "application/json")
        if url.path in ("/foto-overzicht", "/foto-statistieken"):
            try:
                period, params = archive_filter(parse_qs(url.query))
            except ValueError:
                return self.send_error(400)
        if url.path == "/foto-overzicht":
            query = parse_qs(url.query)
            before = query.get("voor", [None])[0]
            if before is not None and not PHOTO_NAME.fullmatch(before):
                return self.send_error(400)
            sql = ("SELECT name, speed, color, vehicle, direction FROM " + PHOTO_SOURCE +
                   " WHERE name < ? AND " + period + " ORDER BY name DESC LIMIT ?")
            with PHOTO_LOCK:
                entries = [dict(row) for row in archive.execute(sql, (before or "~", *params, PHOTO_PAGE_SIZE + 1))]
            return self.reply(json.dumps({"photos": entries[:PHOTO_PAGE_SIZE],
                                          "more": len(entries) > PHOTO_PAGE_SIZE}).encode(), "application/json")
        if url.path == "/foto-statistieken":
            with PHOTO_LOCK:
                counts = [dict(row) for row in archive.execute(
                    """SELECT color, vehicle, count(*) AS count, count(speed) AS measured,
                              avg(speed) AS average, min(speed) AS minimum, max(speed) AS maximum,
                              count(CASE WHEN speed < 25 THEN 1 END) AS under25,
                              count(CASE WHEN speed BETWEEN 25 AND 35 THEN 1 END) AS from25to35,
                              count(CASE WHEN speed > 35 THEN 1 END) AS above35
                       FROM """ + PHOTO_SOURCE + " WHERE " + period + " GROUP BY vehicle, color", params
                )]
                overall = dict(archive.execute("""SELECT count(*) AS measured, avg(speed) AS average,
                    count(CASE WHEN speed < 25 THEN 1 END) AS under25,
                    count(CASE WHEN speed BETWEEN 25 AND 35 THEN 1 END) AS from25to35,
                    count(CASE WHEN speed > 35 THEN 1 END) AS above35
                    FROM """ + MEASURE_SOURCE + " WHERE " + period, params).fetchone())
                used, eligible = archive.execute(
                    "SELECT coalesce(sum(size), 0), count(CASE WHEN speed < 25 THEN 1 END) FROM photo"
                ).fetchone()
            result = {"counts": counts, "overall": overall, "bytes": used, "eligible": eligible, "limit": PHOTO_LIMIT,
                      "colors": COLORS, "vehicles": VEHICLES}
            return self.reply(json.dumps(result).encode(), "application/json")
        name = self.path.removeprefix("/fotos/")
        if self.path.startswith("/fotos/") and PHOTO_NAME.fullmatch(name):
            try:
                return self.reply((photos / name).read_bytes(), "image/jpeg")
            except FileNotFoundError:
                pass
        self.send_error(404)

    def json_body(self):
        size = int(self.headers.get("Content-Length", 0))
        if not 1 <= size <= 4096:
            raise ValueError()
        return json.loads(self.rfile.read(size))

    def do_POST(self):
        global channel_now, saved, revision, latest, message, worker
        host = self.local_host()
        if host not in SITE_HOSTS or self.headers.get("Origin", "").lower() != "http://" + host:
            return self.send_error(403)
        if self.path != "/instellingen/login" and not self.authorized():
            return self.send_error(403)
        try:
            body = self.json_body()
            if self.path == "/instellingen/login":
                return self.settings_login(body)
            if self.path == "/uitloggen":
                with AUTH_LOCK:
                    sessions.pop(self.headers.get("X-Key", ""), None)
                return self.reply(b"{}", "application/json")
            if self.path == "/meting-verwijderen":
                name = body["name"]
                if not PHOTO_NAME.fullmatch(name):
                    raise ValueError()
                with PHOTO_LOCK, archive:
                    deleted = archive.execute("DELETE FROM measurement WHERE name = ?", (name,)).rowcount
                if not deleted:
                    return self.send_error(404)
                return self.reply(b"", "text/plain", 204)
            if self.path == "/foto-bewerken":
                name, color, vehicle = body["name"], body["color"], body["vehicle"]
                speed = body.get("speed")
                if not PHOTO_NAME.fullmatch(name) or color not in COLORS or vehicle not in VEHICLES or (
                    speed is not None and (type(speed) is not int or not 0 <= speed <= 6000)
                ):
                    raise ValueError()
                with PHOTO_LOCK, archive:
                    updated = archive.execute(
                        "UPDATE photo SET speed = coalesce(speed, ?), color = ?, vehicle = ? WHERE name = ?",
                        (speed, color, vehicle, name),
                    ).rowcount
                    if updated and body.get("learn") is True:
                        archive.execute("UPDATE recognition SET color = ?, vehicle = ? WHERE name = ?",
                                        (None if color == "Onbekend" else color,
                                         None if vehicle == "Onbekend" else vehicle, name))
                if not updated:
                    return self.send_error(404)
                return self.reply(b"", "text/plain", 204)
            if self.path == "/foto-verwijderen":
                name = body["name"]
                if not PHOTO_NAME.fullmatch(name):
                    raise ValueError()
                with PHOTO_LOCK:
                    remove_photo(name)
                return self.reply(b"", "text/plain", 204)
            with SETTINGS_LOCK, LOCK:
                if self.path == "/login":
                    if worker and worker.is_alive():
                        return self.send_error(409)
                    user, password = body["user"], body["password"]
                    remember = body["remember"]
                    if not all(isinstance(value, str) and value for value in (user, password)) or type(remember) is not bool:
                        raise ValueError()
                    if remember:
                        store_json(ROOT / "hub-login.json", [user, password])
                    else:
                        (ROOT / "hub-login.json").unlink(missing_ok=True)
                    message = "Verbinden..."
                    worker = threading.Thread(target=connect, args=(user, password), daemon=True)
                    worker.start()
                elif self.path == "/kanaal":
                    channel = body["channel"]
                    if type(channel) is not int or not 1 <= channel <= 64:
                        raise ValueError()
                    channel_now = channel
                    revision += 1
                    latest = None
                    message = "Kanaal wisselen..." if worker and worker.is_alive() else "Log in bij de Hub."
                elif self.path == "/bewaar":
                    if body["channel"] != channel_now or not latest or time.monotonic() - latest[0] >= 3:
                        return self.send_error(409)
                    store_json(ROOT / "metingen.json", {**settings, "start": channel_now})
                    saved = channel_now
                elif self.path == "/meting":
                    if body["channel"] != channel_now:
                        return self.send_error(409)
                    config = calibration(body)
                    updated = {**settings, str(channel_now): config, "start": channel_now}
                    store_json(ROOT / "metingen.json", updated)
                    settings[str(channel_now)] = config
                    saved = channel_now
                    revision += 1
                else:
                    return self.send_error(404)
        except (ValueError, KeyError, TypeError):
            return self.send_error(400)
        except (OSError, sqlite3.Error):
            return self.send_error(500)
        self.reply(b"", "text/plain", 204)


def main():
    global PAGE, av, Image, ImageDraw, ImageFont, ImageFilter, ImageOps, photos, settings, archive, recognition
    global saved, channel_now, revision, latest, message, worker
    if PAGE is None:
        PAGE = Path(__file__).with_name("nas.html").read_bytes()
    ROOT.mkdir(exist_ok=True, parents=True)
    lib = ROOT / "lib"
    sys.path.insert(0, str(lib))
    if not (lib / "ready").exists():
        subprocess.run([sys.executable, "-m", "pip", "install", "--only-binary=:all:", "--no-cache-dir",
                        "--upgrade", "--target", str(lib), "av==16.0.1", "Pillow>=11.3,<13"], check=True)
        (lib / "ready").touch()
    import av
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
    av.logging.set_level(av.logging.PANIC)
    recognition = None
    try:
        if not (lib / "vehicle-filter-ready").exists():
            subprocess.run([sys.executable, "-m", "pip", "install", "--only-binary=:all:", "--no-cache-dir",
                            "--target", str(lib), "opencv-python-headless==4.12.0.88"], check=True)
            (lib / "vehicle-filter-ready").touch()
        recognition = VehicleRecognition()
    except Exception as error:
        print(f"Voertuigfilter niet beschikbaar: {error}", file=sys.stderr)
    photos = ROOT / "fotos"
    photos.mkdir(exist_ok=True)
    archive = open_archive()
    threading.Thread(target=process_captures, daemon=True).start()
    threading.Thread(target=archive_maintenance, daemon=True).start()
    settings = load_json(ROOT / "metingen.json", {})
    pref = ROOT / "kanaal.txt"
    saved = settings.pop("start", None)
    if saved is None:
        saved = int(pref.read_text()) if pref.exists() else 0
        if not saved and len(settings) == 1:
            saved = int(next(iter(settings)))
    channel_now = saved or 1
    if recognition is not None:
        training_points = settings.get(str(channel_now), {}).get("points", DEFAULT_POINTS)
        threading.Thread(target=train_archive, args=(training_points,), daemon=True).start()
    revision = 0
    latest = worker = None
    message = "Log in bij de Hub."
    credentials = load_json(ROOT / "hub-login.json", None)
    if credentials:
        worker = threading.Thread(target=connect, args=credentials, daemon=True)
        worker.start()
    ThreadingHTTPServer(("0.0.0.0", 8765), Page).serve_forever()


if __name__ == "__main__":
    main()
