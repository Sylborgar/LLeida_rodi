// Coche procedural de respaldo: cada pieza es una malla con el nombre que usa PART_TO_MESH.
// Ejes: el coche mira a +X, arriba +Y, su derecha es +Z (igual que config.py).
import * as THREE from 'three';

const PAINT = 0xc9d1d9, CORE = 0x8f9aa6, GLASS = 0x1c2733, TYRE = 0x1d1d1d;

function mat(color, extra = {}) {
  return new THREE.MeshStandardMaterial({ color, metalness: 0.35, roughness: 0.45, ...extra });
}

// Caja por extremos [x0,x1] [y0,y1] [z0,z1]
function box(name, [x0, x1], [y0, y1], [z0, z1], color = PAINT, extra) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(x1 - x0, y1 - y0, z1 - z0), mat(color, extra));
  m.position.set((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2);
  m.name = name;
  return m;
}

// Panel plano entre dos puntos del perfil lateral (x,y), ancho en z
function slope(name, [xa, ya], [xb, yb], width, color, extra) {
  const len = Math.hypot(xb - xa, yb - ya);
  const m = new THREE.Mesh(new THREE.BoxGeometry(len, 0.03, width), mat(color, extra));
  m.position.set((xa + xb) / 2, (ya + yb) / 2, 0);
  m.rotation.z = Math.atan2(yb - ya, xb - xa);
  m.name = name;
  return m;
}

// Ventanilla lateral: polígono en (x,y) colocado en el lado z
function sideWindow(name, pts, z) {
  const s = new THREE.Shape(pts.map(([x, y]) => new THREE.Vector2(x, y)));
  const m = new THREE.Mesh(new THREE.ShapeGeometry(s),
    mat(GLASS, { side: THREE.DoubleSide, metalness: 0.1, roughness: 0.1 }));
  m.position.z = z;
  m.name = name;
  return m;
}

export function buildProceduralCar() {
  const car = new THREE.Group();
  car.name = 'ProceduralCar';
  const add = (...ms) => ms.forEach(m => car.add(m));

  // Núcleo (no son piezas: no se colorean)
  add(box('Body_core', [-2.0, 2.0], [0.22, 0.86], [-0.86, 0.86], CORE));
  const prof = new THREE.Shape([[1.25, 0.86], [0.45, 1.40], [-1.45, 1.40], [-1.95, 0.92], [-1.95, 0.86]]
    .map(([x, y]) => new THREE.Vector2(x, y)));
  const cabin = new THREE.Mesh(new THREE.ExtrudeGeometry(prof, { depth: 1.5, bevelEnabled: false }), mat(GLASS));
  cabin.position.z = -0.75;
  cabin.name = 'Cabin_core';
  add(cabin);

  // Frontal
  add(box('Bumper_F', [1.98, 2.1], [0.22, 0.6], [-0.86, 0.86]),
    box('Grille', [2.1, 2.12], [0.42, 0.56], [-0.38, 0.38], 0x30363d),
    box('Plate_F', [2.1, 2.125], [0.27, 0.38], [-0.25, 0.25], 0xf5f5f5),
    box('Headlight_L', [1.96, 2.08], [0.6, 0.72], [-0.84, -0.45], 0xfff8dc, { emissive: 0x333322 }),
    box('Headlight_R', [1.96, 2.08], [0.6, 0.72], [0.45, 0.84], 0xfff8dc, { emissive: 0x333322 }),
    box('Hood', [1.25, 2.04], [0.86, 0.9], [-0.84, 0.84]));
  // Trasera
  add(box('Bumper_R', [-2.1, -1.98], [0.22, 0.6], [-0.86, 0.86]),
    box('Trunk', [-2.05, -1.95], [0.6, 0.92], [-0.6, 0.6]),
    box('Plate_R', [-2.075, -2.05], [0.66, 0.77], [-0.25, 0.25], 0xf5f5f5),
    box('Taillight_L', [-2.06, -1.96], [0.62, 0.8], [-0.84, -0.6], 0xb3261e, { emissive: 0x330000 }),
    box('Taillight_R', [-2.06, -1.96], [0.62, 0.8], [0.6, 0.84], 0xb3261e, { emissive: 0x330000 }));
  // Techo y lunas
  add(box('Roof', [-1.45, 0.45], [1.40, 1.45], [-0.74, 0.74]),
    slope('Windshield', [1.25, 0.88], [0.45, 1.42], 1.42, GLASS, { metalness: 0.1, roughness: 0.1 }),
    slope('Rear_Window', [-1.45, 1.42], [-1.97, 0.93], 1.42, GLASS, { metalness: 0.1, roughness: 0.1 }));

  // Laterales: izquierda z<0, derecha z>0
  for (const [S, z, sg] of [['L', -0.88, -1], ['R', 0.88, 1]]) {
    const F = `F${S}`, R = `R${S}`;
    const zz = sg < 0 ? [z - 0.02, z + 0.02] : [z - 0.02, z + 0.02];
    add(box(`Fender_${F}`, [1.0, 1.98], [0.6, 0.86], zz),
      box(`Door_${F}`, [0.02, 1.0], [0.32, 0.88], zz),
      box(`Door_${R}`, [-0.95, 0.0], [0.32, 0.88], zz),
      box(`Quarter_${R}`, [-1.98, -0.95], [0.6, 0.88], zz),
      box(`Rocker_${S}`, [-0.95, 1.0], [0.22, 0.32], zz, 0x59636e),
      box(`Mirror_${S}`, [0.85, 1.03], [0.9, 1.02], sg < 0 ? [-1.0, -0.86] : [0.86, 1.0]));
    add(sideWindow(`Window_${F}`, [[0.9, 0.9], [0.43, 1.36], [-0.25, 1.36], [-0.25, 0.9]], sg * 0.77),
      sideWindow(`Window_${R}`, [[-0.3, 0.9], [-0.3, 1.36], [-1.4, 1.36], [-1.85, 0.94]], sg * 0.77));
    for (const [W, x] of [[F, 1.35], [R, -1.35]]) {
      const w = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.32, 0.22, 32), mat(TYRE, { metalness: 0.1, roughness: 0.9 }));
      w.rotation.x = Math.PI / 2;
      w.position.set(x, 0.32, sg * 0.8);
      w.name = `Wheel_${W}`;
      const rim = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.2, 0.23, 24), mat(0xb0b7bf, { metalness: 0.8, roughness: 0.3 }));
      rim.name = `Wheel_${W}_rim`;
      w.add(rim);
      add(w);
    }
  }
  car.traverse(o => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
  return car;
}
