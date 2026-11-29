// Trocea un GLB de una sola malla en piezas con nombre (Bumper_F, Door_FL, Wheel_RR…).
// Cada triángulo se asigna a una pieza por su posición normalizada y su normal:
//   u: largo, -1 detrás … +1 delante   v: alto, 0 suelo … 1 techo   w: ancho, -1 izquierda … +1 derecha
// Los umbrales están en assets/car.json (ajustados a coche.glb). Si el GLB ya trae mallas con
// los nombres de PART_TO_MESH, no se trocea.
import * as THREE from 'three';

const DEF = {
  front: '+z', right: '-x',
  belt_v: 0.62,                 // línea de cintura (debajo carrocería, encima lunas)
  wheels: { front_u: 0.61, rear_u: -0.525, center_v: 0.24, radius_m: 0.42, min_abs_w: 0.7 },
  hood_u: 0.42, trunk_u: -0.8, windshield_u: [0.12, 0.5], rear_window_u: [-0.85, -0.4], roof_v: 0.86,
  front_face_u: 0.84, rear_face_u: -0.9, lamp_v: 0.33, lamp_w: 0.42,
  side_w: 0.55, fender_u: 0.36, door_split_u: -0.02, quarter_u: -0.4, rocker_v: 0.2,
};

function axisFn(spec) {           // '+z' -> p => p.z ; '-x' -> p => -p.x
  const s = spec[0] === '-' ? -1 : 1, k = spec[1];
  return p => s * p[k];
}

function classify(c, n, P) {
  const { u, v, w } = c, side = w >= 0 ? 'R' : 'L', aw = Math.abs(w);
  const W = P.wheels;
  for (const [tag, wu] of [['F', W.front_u], ['R', W.rear_u]]) {
    if (aw > W.min_abs_w && Math.hypot((u - wu) * P._halfL, (v - W.center_v) * P._H) < W.radius_m) return `Wheel_${tag}${side}`;
  }
  const up = n.v > 0.75, sideFacing = Math.abs(n.w) > 0.55;
  if (v >= P.belt_v) {
    if (up) {
      if (u > P.hood_u) return 'Hood';
      if (u < P.trunk_u) return 'Trunk';
      if (v > P.roof_v) return 'Roof';
      return u > 0 ? 'Windshield' : 'Rear_Window';
    }
    if (aw > P.side_w && sideFacing) {
      if (u > P.fender_u + 0.12) return `Fender_F${side}`;
      if (u < P.trunk_u) return `Quarter_R${side}`;
      return u > P.door_split_u ? `Window_F${side}` : `Window_R${side}`;
    }
    if (u > P.windshield_u[0] && u < P.windshield_u[1]) return 'Windshield';
    if (u >= P.windshield_u[1]) return 'Hood';
    if (u > P.rear_window_u[0] && u < P.rear_window_u[1]) return 'Rear_Window';
    if (u <= P.rear_window_u[0]) return 'Trunk';
    return 'Roof';
  }
  // por debajo de la cintura
  if (u > P.front_face_u) {
    if (v > P.lamp_v && aw > P.lamp_w) return side === 'R' ? 'Headlight_R' : 'Headlight_L';
    return up && v > P.lamp_v ? 'Hood' : 'Bumper_F';
  }
  if (up && u > P.hood_u && v > P.lamp_v) return 'Hood';
  if (u < P.rear_face_u) {
    if (v > P.lamp_v + 0.1 && aw > P.lamp_w) return side === 'R' ? 'Taillight_R' : 'Taillight_L';
    return v > P.lamp_v + 0.1 ? 'Trunk' : 'Bumper_R';
  }
  if (aw > P.side_w) {
    if (v < P.rocker_v && u < P.fender_u && u > P.quarter_u) return `Rocker_${side}`;
    if (u > P.fender_u) return `Fender_F${side}`;
    if (u > P.door_split_u) return `Door_F${side}`;
    if (u > P.quarter_u) return `Door_R${side}`;
    return `Quarter_R${side}`;
  }
  if (u > 0.6) return 'Bumper_F';
  if (u < -0.75) return 'Bumper_R';
  return 'Body_core';
}

// Copia los triángulos `tris` de una geometría no indexada (todas sus attributes)
function subGeometry(geo, tris) {
  const out = new THREE.BufferGeometry();
  for (const [name, attr] of Object.entries(geo.attributes)) {
    const k = attr.itemSize, src = attr.array, dst = new src.constructor(tris.length * 3 * k);
    let o = 0;
    for (const t of tris) for (let i = t * 3 * k, e = i + 3 * k; i < e; i++) dst[o++] = src[i];
    out.setAttribute(name, new THREE.BufferAttribute(dst, k, attr.normalized));
  }
  return out;
}

export function hasNamedParts(root, names) {
  return names.some(n => root.getObjectByName(n));
}

// Devuelve un Group con una malla por pieza (coordenadas originales del GLB).
export function splitIntoParts(root, params = {}) {
  const P = { ...DEF, ...params, wheels: { ...DEF.wheels, ...(params.wheels || {}) } };
  root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(root), size = box.getSize(new THREE.Vector3()), ctr = box.getCenter(new THREE.Vector3());
  const fwd = axisFn(P.front), right = axisFn(P.right);
  const halfL = Math.abs(fwd(size)) / 2, halfW = Math.abs(right(size)) / 2;
  P._halfL = halfL; P._H = size.y;
  const norm = p => ({ u: (fwd(p) - fwd(ctr)) / halfL, v: (p.y - box.min.y) / size.y, w: (right(p) - right(ctr)) / halfW });
  const group = new THREE.Group();
  group.name = 'GLBCar';
  const a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3(), nrm = new THREE.Vector3();
  root.traverse(obj => {
    if (!obj.isMesh) return;
    const geo = (obj.geometry.index ? obj.geometry.toNonIndexed() : obj.geometry.clone()).applyMatrix4(obj.matrixWorld);
    const pos = geo.attributes.position, buckets = {};
    for (let t = 0; t < pos.count / 3; t++) {
      a.fromBufferAttribute(pos, 3 * t); b.fromBufferAttribute(pos, 3 * t + 1); c.fromBufferAttribute(pos, 3 * t + 2);
      nrm.subVectors(c, b).cross(new THREE.Vector3().subVectors(a, b)).normalize();
      const cen = a.clone().add(b).add(c).divideScalar(3);
      const part = classify(norm(cen), { v: nrm.y, w: right(nrm) }, P);
      (buckets[part] ??= []).push(t);
    }
    for (const [part, tris] of Object.entries(buckets)) {
      const m = new THREE.Mesh(subGeometry(geo, tris), obj.material);
      m.name = part;
      group.add(m);
    }
  });
  return group;
}
