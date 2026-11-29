// Visor 3D de daños. Uso:
//   /damage/viewer/                      -> lista de sesiones de la API, carga la última
//   /damage/viewer/?session=<id>         -> una sesión concreta
//   index.html?src=sample_damages.json   -> archivo local (desarrollo, sin API)
//   ...&api=http://localhost:8000        -> si el visor no lo sirve la propia API
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { buildProceduralCar } from './procedural_car.js';
import { hasNamedParts, splitIntoParts } from './glb_parts.js';

const q = new URLSearchParams(location.search);
const API = q.get('api') ?? (location.pathname.includes('/damage/viewer')
  ? location.pathname.split('/damage/viewer')[0] : null);
const $ = id => document.getElementById(id);
const EMBED = q.get('embed') === '1', LANG = q.get('lang') === 'es' ? 'es' : 'ca';
const T = {
  ca: { hint: 'Arrossega per girar · pessiga per fer zoom · toca un número', fitxa: "Fitxa d'entrada", part: 'Peça', type: 'Tipus',
        conf: 'Confiança', frames: 'Fotogrames', video: 'Al vídeo', none: 'Sense danys detectats amb prou confiança.',
        dmg: 'danys', fr: 'fotogrames', analyzing: 'Analitzant', relabel: 'Reetiquetat (el model deia: ' },
  es: { hint: 'Arrastra para girar · pellizca para zoom · toca un número', fitxa: 'Ficha de entrada', part: 'Pieza', type: 'Tipo',
        conf: 'Confianza', frames: 'Fotogramas', video: 'En el vídeo', none: 'No se han detectado daños con suficiente confianza.',
        dmg: 'daños', fr: 'fotogramas', analyzing: 'Analizando', relabel: 'Reetiquetado (el modelo decía: ' },
}[LANG];
const lab = d => (LANG === 'es' ? d.label_es ?? CFG.CLASS_ES?.[d.class] : null) ?? d.label_ca;
const prt = d => (LANG === 'es' ? d.part_es ?? CFG.PART_ES?.[d.part] : null) ?? d.part_ca;
if (EMBED) document.body.classList.add('embed');
document.getElementById('hint').textContent = T.hint;
document.querySelector('#side h2').textContent = T.fitxa;
document.querySelectorAll('#detail dt').forEach((dt, i) => dt.textContent = [T.part, T.type, T.conf, T.frames, T.video][i]);
const CAM_R = 4.6, CAM_H = 1.5, CAR_CENTER = new THREE.Vector3(0, 0.7, 0);

let CFG = { PART_TO_MESH: {}, CLASS_CA: {}, CLASS_COLOR: {} };
let car, carMeshes = [], markers = [], doc = null, base = '', selected = null;
const original = new Map(); // malla -> material original

// ---------------------------------------------------------------- escena
const canvas = $('c');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.shadowMap.enabled = true;
const scene = new THREE.Scene();
scene.background = new THREE.Color(EMBED ? 0x36373a : 0x0f1419);
const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 100);
camera.position.set(5.5, 3.2, 5.5);
const controls = new OrbitControls(camera, canvas);
controls.target.copy(CAR_CENTER);
controls.enableDamping = true;
controls.minDistance = 3; controls.maxDistance = 14;
controls.maxPolarAngle = Math.PI * 0.49;
scene.add(new THREE.HemisphereLight(0xdfe9f3, 0x1a1f24, 1.4));
const sun = new THREE.DirectionalLight(0xffffff, 2.2);
sun.position.set(4, 8, 3); sun.castShadow = true; sun.shadow.mapSize.set(1024, 1024);
Object.assign(sun.shadow.camera, { left: -4, right: 4, top: 4, bottom: -4 });
scene.add(sun);
const ground = new THREE.Mesh(new THREE.CircleGeometry(6, 64), new THREE.MeshStandardMaterial({ color: EMBED ? 0x2c2d2f : 0x1b222a, roughness: 1 }));
ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true; scene.add(ground);
// flecha "davant" en el suelo
const arrow = new THREE.Mesh(new THREE.ConeGeometry(0.15, 0.4, 3), new THREE.MeshBasicMaterial({ color: 0x3a4652 }));
arrow.rotation.set(-Math.PI / 2, 0, -Math.PI / 2); arrow.position.set(2.9, 0.01, 0); scene.add(arrow);

function resize() {
  const { clientWidth: w, clientHeight: h } = canvas.parentElement;
  renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix();
}
addEventListener('resize', resize);

let camGoal = null;
renderer.setAnimationLoop(() => {
  if (camGoal) {
    camera.position.lerp(camGoal, 0.08);
    if (camera.position.distanceTo(camGoal) < 0.02) camGoal = null;
  }
  controls.update();
  fadeHidden();
  renderer.render(scene, camera);
});

// Marcadores tapados por el coche: semitransparentes (siguen siendo clicables)
const occ = new THREE.Raycaster();
function fadeHidden() {
  for (const m of markers) {
    const dir = m.position.clone().sub(camera.position), dist = dir.length();
    occ.set(camera.position, dir.normalize()); occ.far = dist - 0.08;
    const hidden = occ.intersectObjects(carMeshes, false).length > 0;
    m.material.opacity = hidden ? 0.3 : 1; m.material.transparent = true;
  }
}

// ---------------------------------------------------------------- coche
async function loadCar() {
  try {
    const spec = await (await fetch('assets/car.json')).json();
    const gltf = await new GLTFLoader().loadAsync('assets/' + spec.file);
    let g = gltf.scene;
    const names = Object.values(CFG.PART_TO_MESH).flat();
    if (!hasNamedParts(g, names.length ? names : ['Bumper_F', 'Door_FL'])) g = splitIntoParts(g, spec.split);
    const car = new THREE.Group();
    car.add(g);
    g.rotation.y = THREE.MathUtils.degToRad(spec.rotation_y_deg ?? 0);
    car.updateMatrixWorld(true);
    let box = new THREE.Box3().setFromObject(car), size = box.getSize(new THREE.Vector3());
    car.scale.setScalar((spec.length_m ?? 4.2) / Math.max(size.x, size.z));
    car.updateMatrixWorld(true);
    box = new THREE.Box3().setFromObject(car);
    const c = box.getCenter(new THREE.Vector3());
    car.position.set(-c.x, -box.min.y, -c.z);
    car.traverse(o => {
      if (!o.isMesh) return;
      o.castShadow = o.receiveShadow = true;
      if (o.material?.map) o.material = paintMaterial(o.material, BODY_GRAY);  // carrocería gris neutra
      if (q.get('parts')) {  // depuración: cada pieza de un color
        let h = 0; for (const ch of o.name) h = (h * 31 + ch.charCodeAt(0)) % 360;
        o.material = new THREE.MeshStandardMaterial({ color: new THREE.Color().setHSL(h / 360, 0.7, 0.5) });
      }
    });
    car.name = 'GLBCar';
    return car;
  } catch (e) {
    console.warn('Sin GLB, coche procedural:', e);
    return buildProceduralCar(); // sin GLB: coche de cajas con las mismas piezas
  }
}

// Pintura del GLB (técnica de web_utils/modelo_coche.html): los píxeles rojos de la textura
// (la carrocería) se sustituyen por uPaint; cristales, faros y ruedas quedan intactos.
const BODY_GRAY = '#b4b9bf';
function paintMaterial(base, hex) {
  const mat = base.clone();
  const paint = { value: new THREE.Color().setStyle(hex, THREE.SRGBColorSpace) };
  mat.userData.paint = paint;
  if (mat.roughness !== undefined) mat.roughness = 0.35;
  mat.onBeforeCompile = shader => {
    shader.uniforms.uPaint = paint;
    shader.fragmentShader = 'uniform vec3 uPaint;' + '\n' + shader.fragmentShader.replace('#include <map_fragment>', `
      #include <map_fragment>
      float otro = max(diffuseColor.g, diffuseColor.b);
      if (diffuseColor.r > otro * 1.15 + 0.012) {
        float mezcla = smoothstep(0.01, 0.06, diffuseColor.r - otro);
        diffuseColor.rgb = mix(diffuseColor.rgb, uPaint * clamp(diffuseColor.r * 1.15, 0.32, 1.0), mezcla);
      }`);
  };
  mat.customProgramCacheKey = () => 'rodi-paint';
  return mat;
}

function meshesFor(part, d) {
  const names = CFG.PART_TO_MESH[part] ?? d?.meshes ?? [];
  const out = [];
  for (const n of names) {
    const o = car.getObjectByName(n);
    if (o) o.traverse(m => { if (m.isMesh && !m.name.endsWith('_rim')) out.push(m); });
  }
  return out;
}

function resetColors() {
  for (const [m, mat] of original) m.material = mat;
  original.clear();
}

function paint(meshes, hex) {
  for (const m of meshes) {
    if (!original.has(m)) original.set(m, m.material);
    const base = original.get(m);
    if (base.userData?.paint) {  // GLB: repintar solo la carrocería de esa pieza
      const mat = paintMaterial(base, hex);
      mat.emissive = new THREE.Color(hex).multiplyScalar(0.12);
      m.material = mat;
      continue;
    }
    const mat = base.clone();
    mat.color = new THREE.Color(hex);
    if (mat.emissive) mat.emissive = new THREE.Color(hex).multiplyScalar(0.25);
    if (mat.transparent !== undefined) { mat.transparent = false; mat.opacity = 1; }
    m.material = mat;
  }
}

// ---------------------------------------------------------------- marcadores
function sprite(num, hex, isNew = false) {
  const s = 128, cv = document.createElement('canvas'); cv.width = cv.height = s;
  const g = cv.getContext('2d');
  g.beginPath(); g.arc(s / 2, s / 2, s / 2 - 6, 0, Math.PI * 2);
  g.fillStyle = hex; g.fill(); g.lineWidth = isNew ? 14 : 8; g.strokeStyle = isNew ? '#ffd60a' : '#fff'; g.stroke();
  g.fillStyle = '#fff'; g.font = 'bold 64px system-ui'; g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillText(String(num), s / 2, s / 2 + 3);
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(cv), depthTest: false }));
  sp.scale.setScalar(0.26); sp.renderOrder = 10;
  return sp;
}

function centerOf(meshes) {
  const b = new THREE.Box3(); meshes.forEach(m => b.expandByObject(m));
  return b.getCenter(new THREE.Vector3());
}

// Cámara virtual en (R·cosθ, h, R·sinθ) mirando al coche; rayo por bbox_uv.
function markerPosition(d, targets) {
  const th = THREE.MathUtils.degToRad(d.azimuth_deg);
  const [fw, fh] = doc.meta?.frame_wh ?? [9, 16];
  const vc = new THREE.PerspectiveCamera(60, fw / fh, 0.1, 50);
  vc.position.set(CAM_R * Math.cos(th), CAM_H, CAM_R * Math.sin(th));
  vc.lookAt(CAR_CENTER); vc.updateMatrixWorld(); vc.updateProjectionMatrix();
  const rc = new THREE.Raycaster();
  const lift = h => h.point.clone().add(h.face ? h.face.normal.clone().transformDirection(h.object.matrixWorld).multiplyScalar(0.06) : new THREE.Vector3());
  rc.setFromCamera(new THREE.Vector2(d.bbox_uv[0] * 2 - 1, 1 - d.bbox_uv[1] * 2), vc);
  if (targets.length) {
    let hit = rc.intersectObjects(targets, false)[0];
    if (hit) return lift(hit);
    const c = centerOf(targets);               // rayo de la cámara al centro de la pieza
    rc.set(vc.position, c.clone().sub(vc.position).normalize());
    hit = rc.intersectObjects(targets, false)[0];
    return hit ? lift(hit) : c;
  }
  const hit = rc.intersectObjects(carMeshes, false)[0];
  return hit ? lift(hit) : CAR_CENTER.clone();
}

// ---------------------------------------------------------------- datos
const mmss = t => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;
const color = d => CFG.CLASS_COLOR[d.class] ?? d.color ?? '#e4572e';

function render(d0) {
  doc = d0;
  resetColors();
  markers.forEach(m => scene.remove(m)); markers = [];
  closeDetail();
  // piezas dañadas: si una pieza tiene varios daños, gana el de mayor confianza
  const byPart = {};
  for (const d of doc.damages) if (!byPart[d.part] || byPart[d.part].confidence < d.confidence) byPart[d.part] = d;
  if (!q.get('parts')) for (const d of Object.values(byPart)) paint(meshesFor(d.part, d), color(d));
  for (const d of doc.damages) {
    const sp = sprite(d.id, color(d), d.new);
    sp.position.copy(markerPosition(d, meshesFor(d.part, d)));
    sp.userData.damage = d;
    scene.add(sp); markers.push(sp);
  }
  // leyenda: todas las clases, apagadas las que no aparecen
  const present = new Set(doc.damages.map(d => d.class));
  $('legend').innerHTML = Object.entries(LANG === 'es' && CFG.CLASS_ES ? CFG.CLASS_ES : CFG.CLASS_CA).map(([k, v]) =>
    `<span class="${present.has(k) ? '' : 'off'}"><i style="background:${CFG.CLASS_COLOR[k]}"></i>${v}</span>`).join('');
  // fitxa
  $('list').innerHTML = doc.damages.length ? doc.damages.map(d => `
    <li data-id="${d.id}"><span class="num" style="background:${color(d)}">${d.id}</span>
    <span class="txt"><b>${lab(d)}</b> · ${prt(d)}${d.new ? ' <em class="new">NOU</em>' : ''}
    <small>${Math.round(d.confidence * 100)} % · ${d.n_frames} ${T.fr}${d.time_s ? ' · ' + mmss(d.time_s[0]) : ''}</small></span></li>`).join('')
    : `<li class="empty">${T.none}</li>`;
  $('list').querySelectorAll('li[data-id]').forEach(li =>
    li.onclick = () => select(doc.damages.find(d => d.id === +li.dataset.id)));
  $('warnings').innerHTML = (doc.warnings ?? []).map(w => `⚠ ${w}`).join('<br>');
  status(`${doc.video} · ${doc.damages.length} ${T.dmg}`);
}

function select(d) {
  selected = d;
  document.querySelectorAll('#list li').forEach(li => li.classList.toggle('sel', +li.dataset.id === d.id));
  $('dTitle').innerHTML = `<span style="color:${color(d)}">${d.id}</span> ${lab(d)} · ${prt(d)}`;
  $('dPart').textContent = prt(d);
  $('dClass').textContent = lab(d);
  $('dConf').textContent = `${Math.round(d.confidence * 100)} %`;
  $('dFrames').textContent = d.n_frames;
  $('dTime').textContent = d.time_s ? `${mmss(d.time_s[0])} – ${mmss(d.time_s[1])}` : '–';
  $('dNote').textContent = d.relabeled_from?.length ? `${T.relabel}${d.relabeled_from.join(', ')})` : '';
  $('dImg').src = base + d.best_frame;
  $('dZoom').src = base + (d.zoom_frame ?? d.best_frame);
  $('dZoom').hidden = !d.zoom_frame;
  $('dShots').innerHTML = (d.shots ?? []).map(s =>
    `<figure><img src="${base + s.image}" alt="" loading="lazy"><figcaption>${mmss(s.time_s)}</figcaption></figure>`).join('');
  $('dShots').querySelectorAll('img').forEach(im => im.onclick = () => open(im.src, '_blank'));
  $('detail').hidden = false;
  parent.postMessage({ type: 'rodi-damage-select', id: d.id }, '*');
  const th = THREE.MathUtils.degToRad(d.azimuth_deg), r = camera.position.distanceTo(controls.target);
  camGoal = new THREE.Vector3(r * Math.cos(th), Math.max(1.6, camera.position.y), r * Math.sin(th));
}
function closeDetail() { $('detail').hidden = true; parent.postMessage({ type: 'rodi-damage-select', id: null }, '*'); selected = null; document.querySelectorAll('#list li').forEach(li => li.classList.remove('sel')); }
$('close').onclick = closeDetail;
for (const id of ['dImg', 'dZoom']) $(id).onclick = e => open(e.target.src, '_blank');

// clic en marcador o en pieza dañada
const ray = new THREE.Raycaster(), down = new THREE.Vector2();
canvas.addEventListener('pointerdown', e => down.set(e.clientX, e.clientY));
canvas.addEventListener('pointerup', e => {
  if (down.distanceTo(new THREE.Vector2(e.clientX, e.clientY)) > 6 || !doc) return; // era un arrastre
  const r = canvas.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1), camera);
  const m = ray.intersectObjects(markers, false)[0];
  if (m) return select(m.object.userData.damage);
  const hit = ray.intersectObjects(carMeshes, false)[0];
  const d = hit && doc.damages.find(d => meshesFor(d.part, d).includes(hit.object));
  if (d) select(d);
});

function status(t) { $('status').textContent = t; }

// La página que incrusta el visor puede seleccionar un daño: postMessage({type:'rodi-damage-select', id})
addEventListener('message', e => {
  if (e.source === window || e.data?.type !== 'rodi-damage-select' || !doc) return;
  const d = doc.damages.find(x => x.id === e.data.id);
  d ? select(d) : closeDetail();
});

async function loadSession(id) {
  base = `${API}/damage/results/${encodeURIComponent(id)}/`;
  const r = await fetch(`${API}/damage/${encodeURIComponent(id)}`);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  render(await r.json());
  const u = new URLSearchParams(location.search); u.set('session', id); u.delete('select');
  history.replaceState(null, '', '?' + u);
}

async function loadFile(src) {
  base = src.includes('/') ? src.slice(0, src.lastIndexOf('/') + 1) : '';
  render(await (await fetch(src)).json());
}

async function refreshSessions(selectId) {
  const r = await fetch(`${API}/damage/sessions`);
  const list = await r.json();
  $('sessions').innerHTML = list.map(s =>
    `<option value="${s.session_id}">${s.session_id} (${s.n_damages ?? '?'})</option>`).join('');
  $('sessions').onchange = () => loadSession($('sessions').value).catch(e => status('Error: ' + e.message));
  const id = selectId ?? list[0]?.session_id;
  if (id) { $('sessions').value = id; await loadSession(id); }
  else status('Encara no hi ha sessions: puja un vídeo.');
}

// pujar vídeo
$('file').onchange = async () => {
  const f = $('file').files[0];
  if (!f || API === null) return;
  const btn = $('uploadBtn'); btn.classList.add('busy');
  status(`Analitzant ${f.name}… pot trigar uns minuts`);
  try {
    const fd = new FormData(); fd.append('video', f);
    const r = await fetch(`${API}/damage/analyze`, { method: 'POST', body: fd });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? `HTTP ${r.status}`);
    const { session_id } = await r.json();
    for (;;) {  // el análisis corre en segundo plano: consultar el estado
      await new Promise(ok => setTimeout(ok, 3000));
      const st = await (await fetch(`${API}/damage/${encodeURIComponent(session_id)}/status`)).json();
      if (st.status === 'error') throw new Error(st.error);
      if (st.status === 'done') break;
      status(`${T.analyzing} ${f.name}… ${Math.round((st.progress ?? 0) * 100)} %`);
    }
    await refreshSessions(session_id);
  } catch (e) { status('Error: ' + e.message); }
  finally { btn.classList.remove('busy'); $('file').value = ''; }
};

// ---------------------------------------------------------------- arranque
(async () => {
  resize();
  try { CFG = await (await fetch('part_to_mesh.json')).json(); } catch { /* se usan d.meshes/d.color */ }
  car = await loadCar();
  scene.add(car);
  car.traverse(o => { if (o.isMesh) carMeshes.push(o); });
  if (q.get('parts')) {
    const n = {}; car.traverse(o => { if (o.isMesh) n[o.name] = (o.geometry.attributes.position.count / 3) | 0; });
    document.title = 'PARTS ' + JSON.stringify(n);
  }
  try {
    if (q.get('src')) await loadFile(q.get('src'));
    else if (API === null) { $('uploadBtn').hidden = true; $('sessions').hidden = true; await loadFile('sample_damages.json'); }
    else if (EMBED && q.get('session')) await loadSession(q.get('session'));
    else await refreshSessions(q.get('session'));
  } catch (e) {
    status(`No s'ha pogut carregar (${e.message}); es mostra l'exemple.`);
    await loadFile('sample_damages.json');
  }
  if (q.get('az') !== null) {  // vista inicial desde un azimut (0 delante, 90 derecha…)
    const th = THREE.MathUtils.degToRad(+q.get('az'));
    camera.position.set(7 * Math.cos(th), 3, 7 * Math.sin(th));
  }
  const pre = doc?.damages.find(d => d.id === +q.get('select'));
  if (pre) select(pre);
})();
