<?php
/**
 * guardar_lectura.php - Backend de CONFIRMACIÓN de una rueda.
 * Lo llama la ficha (JS) después del PUT a la API.
 *
 * 1. NO se fía del navegador: vuelve a pedir GET /api/.../lectura
 *    server-side y comprueba confirmado: true.
 * 2. Guarda en Informacion las rutas de las fotos de esa rueda
 *    (idempotente).
 * 3. Si TODAS las ruedas fotografiadas del expediente están
 *    confirmadas, guarda la fila en Informe:
 *    jsons = {"FL": <LecturaRueda confirmada>, ...}
 */
session_start();
header('Content-Type: application/json; charset=utf-8');

if (empty($_SESSION['tecnico_id'])) {
    http_response_code(401);
    echo json_encode(['ok' => false, 'error' => 'sin sesion']);
    exit;
}
if (!hash_equals($_SESSION['csrf'] ?? '', $_SERVER['HTTP_X_CSRF'] ?? '')) {
    http_response_code(403);
    echo json_encode(['ok' => false, 'error' => 'csrf']);
    exit;
}

$entrada = json_decode(file_get_contents('php://input'), true);
if (!is_array($entrada)) {
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'json invalido']);
    exit;
}

$idExpediente = (int)($entrada['id_expediente'] ?? 0);
$captura      = trim((string)($entrada['captura'] ?? ''));
$posicion     = strtoupper(trim((string)($entrada['posicion'] ?? '')));

$mapaPos = ['BL' => 'RL', 'BR' => 'RR'];
if (isset($mapaPos[$posicion])) $posicion = $mapaPos[$posicion];

function log_fallo(string $motivo, array $datos): void {
    @file_put_contents('/tmp/rodi_fallos.log', date('H:i:s') . " | " . $motivo . " | " . substr((string)json_encode($datos), 0, 500) . "\n", FILE_APPEND);
}

if ($idExpediente <= 0
    || !preg_match('/^[A-Za-z0-9_-]{1,64}$/', $captura)
    || !in_array($posicion, ['FL', 'FR', 'RL', 'RR'], true)) {
    log_fallo('datos invalidos (guardar_lectura)', $entrada);
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'datos invalidos']);
    exit;
}

require __DIR__ . '/conexion.php';
$conn = conectar();
if (is_null($conn)) {
    http_response_code(503);
    echo json_encode(['ok' => false, 'error' => 'sin bd']);
    exit;
}

// El expediente debe existir
$stmt = $conn->prepare('SELECT id FROM expediente WHERE id = ?');
$stmt->bind_param('i', $idExpediente);
$stmt->execute();
$existe = $stmt->get_result()->fetch_assoc();
$stmt->close();
if (!$existe) {
    http_response_code(404);
    echo json_encode(['ok' => false, 'error' => 'expediente no existe']);
    $conn->close();
    exit;
}

function api_get(string $url, ?int &$codigo = null) {
    $ctx = stream_context_create(['http' => ['timeout' => 30, 'ignore_errors' => true]]);
    $res = @file_get_contents($url, false, $ctx);
    $codigo = 0;
    foreach ($http_response_header ?? [] as $h) {
        if (preg_match('#^HTTP/\S+\s+(\d{3})#', $h, $m)) $codigo = (int)$m[1];
    }
    return $res === false ? null : json_decode($res, true);
}

// 1. Releer la lectura SERVER-SIDE y comprobar confirmado:true
$lectura = api_get("http://127.0.0.1:8000/capturas/" . rawurlencode($captura) . "/ruedas/{$posicion}/lectura", $codigo);
if ($codigo === 0 || $lectura === null) {
    http_response_code(502);
    echo json_encode(['ok' => false, 'error' => 'api no disponible']);
    $conn->close();
    exit;
}
if ($codigo === 404) {
    http_response_code(409);
    echo json_encode(['ok' => false, 'error' => 'sin lectura en la api']);
    $conn->close();
    exit;
}
if (($lectura['confirmado'] ?? false) !== true) {
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'no confirmado en la api']);
    $conn->close();
    exit;
}

// 2. Informacion: rutas de las fotos de esta rueda (idempotente)
foreach (($lectura['fotos'] ?? []) as $rol => $_ruta) {
    if (!in_array($rol, ['rueda', 'medida', 'dot', 'estado'], true)) continue;
    $ruta = "data/wheels/info/{$captura}/{$posicion}/{$rol}.jpg";
    $etiqueta = $posicion . '_' . $rol;
    $stmt = $conn->prepare('SELECT id FROM informacion WHERE id_expediente = ? AND etiqueta = ?');
    $stmt->bind_param('is', $idExpediente, $etiqueta);
    $stmt->execute();
    $ya = $stmt->get_result()->fetch_assoc();
    $stmt->close();
    if (!$ya) {
        $stmt = $conn->prepare('INSERT INTO informacion (id_expediente, ruta_imagen, etiqueta) VALUES (?, ?, ?)');
        $stmt->bind_param('iss', $idExpediente, $ruta, $etiqueta);
        $stmt->execute();
        $stmt->close();
    }
}

// 3. ¿Todas las ruedas fotografiadas están confirmadas?
$stmt = $conn->prepare('SELECT DISTINCT posicion FROM foto_rueda WHERE id_expediente = ? AND ok = 1');
$stmt->bind_param('i', $idExpediente);
$stmt->execute();
$res = $stmt->get_result();
$posiciones = [];
while ($f = $res->fetch_assoc()) $posiciones[] = $f['posicion'];
$stmt->close();

$todas = count($posiciones) > 0;
$jsons = [];
foreach ($posiciones as $p) {
    $l = api_get("http://127.0.0.1:8000/capturas/" . rawurlencode($captura) . "/ruedas/{$p}/lectura", $codigo);
    if ($codigo !== 200 || $l === null || ($l['confirmado'] ?? false) !== true) {
        $todas = false;
        break;
    }
    $jsons[$p] = $l;
}

// 4. Si todas confirmadas: fila en Informe (una por expediente)
$informeGenerado = false;
if ($todas) {
    $stmt = $conn->prepare('DELETE FROM informe WHERE id_expediente = ?');
    $stmt->bind_param('i', $idExpediente);
    $stmt->execute();
    $stmt->close();

    $json = json_encode($jsons, JSON_UNESCAPED_UNICODE);
    // id_informacion = NULL: el informe agrega TODAS las fotos del expediente,
    // no una imagen concreta (la columna admite NULL: ON DELETE SET NULL).
    $stmt = $conn->prepare('INSERT INTO informe (id_expediente, id_informacion, jsons) VALUES (?, NULL, ?)');
    $stmt->bind_param('is', $idExpediente, $json);
    $stmt->execute();
    $stmt->close();
    $informeGenerado = true;
}

$conn->close();
echo json_encode([
    'ok' => true,
    'guardado' => true,
    'ruedas_confirmadas' => count($jsons),
    'informe_generado' => $informeGenerado
]);
