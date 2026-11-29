<?php
/**
 * guardar_correccion.php - Guarda correcciones MANUALES del técnico
 * sobre la lectura IA en `lectura_manual` (MySQL) y recalcula el
 * % de validación de la rueda en `ruedas_validacion`.
 * NO llama a la API ni confirma nada: eso se hará al generar el informe.
 * Entrada: {id_expediente, posicion, valores: {campo: valor|null}}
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
    @file_put_contents('/tmp/rodi_fallos.log', date('H:i:s') . " | json invalido | " . substr((string)file_get_contents('php://input'), 0, 400) . "\n", FILE_APPEND);
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'json invalido']);
    exit;
}

$idExpediente = (int)($entrada['id_expediente'] ?? 0);
$posicion     = strtoupper(trim((string)($entrada['posicion'] ?? '')));
$valores      = $entrada['valores'] ?? null;

// Coacción de variantes antiguas de posición (clientes en caché)
$mapaPos = ['BL' => 'RL', 'BR' => 'RR'];
if (isset($mapaPos[$posicion])) $posicion = $mapaPos[$posicion];

$camposValidos = ['marca', 'modelo', 'medida', 'indice_carga', 'velocidad', 'dot'];

// LOG de diagnóstico: ver qué envía exactamente el cliente
function log_fallo(string $motivo, array $datos): void {
    @file_put_contents('/tmp/rodi_fallos.log', date('H:i:s') . " | " . $motivo . " | " . substr((string)json_encode($datos), 0, 500) . "\n", FILE_APPEND);
}

if ($idExpediente <= 0 || !in_array($posicion, ['FL', 'FR', 'RL', 'RR'], true) || !is_array($valores)) {
    log_fallo('datos invalidos: exp/pos/valores', $entrada);
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'datos invalidos', 'detalle' => 'expediente=' . $idExpediente . ' posicion=' . $posicion]);
    exit;
}

// Campos no reconocidos se IGNORAN (no bloquean el guardado)
$invalidos = array_diff(array_keys($valores), $camposValidos);
$validos   = array_intersect_key($valores, array_flip($camposValidos));

if (count($validos) === 0) {
    // Nada que guardar (p.ej. doble clic): respuesta correcta sin efecto
    echo json_encode(['ok' => true, 'guardados' => 0]);
    exit;
}
if (count($invalidos) > 0) {
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'datos invalidos', 'detalle' => 'campos no reconocidos: ' . implode(', ', $invalidos)]);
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

// Upsert de cada corrección manual
$stmt = $conn->prepare(
    'INSERT INTO lectura_manual (id_expediente, posicion, campo, valor)
     VALUES (?, ?, ?, ?)
     ON DUPLICATE KEY UPDATE valor = VALUES(valor), fecha = CURRENT_TIMESTAMP'
);
foreach ($validos as $campo => $valor) {
    $valorStr = ($valor === null || $valor === '') ? null : (string)$valor;
    $stmt->bind_param('isss', $idExpediente, $posicion, $campo, $valorStr);
    $stmt->execute();
}
$stmt->close();

// ---------- Recalcular y guardar el % de validación de la rueda ----------
$captura = 'EXP-' . sprintf('%04d', $idExpediente);
$ctx = stream_context_create(['http' => ['timeout' => 30, 'ignore_errors' => true]]);
$res = @file_get_contents(
    "http://127.0.0.1:8000/capturas/" . rawurlencode($captura) . "/ruedas/{$posicion}/lectura",
    false, $ctx
);
$lectura = $res === false ? null : json_decode($res, true);
$camposLectura = is_array($lectura) ? ($lectura['campos'] ?? []) : [];

// Los 10 puntos del desglose: [campo_base, es_derivada_de_medida]
$puntos = [
    ['marca', false], ['modelo', false], ['medida', false],
    ['medida', true], ['medida', true], ['medida', true], ['medida', true],
    ['indice_carga', false], ['velocidad', false], ['dot', false],
];
$verdes = 0;
foreach ($puntos as [$campoBase, $esMedida]) {
    if (isset($validos[$campoBase])) {
        $verdes++;                          // corregido a mano -> verde
        continue;
    }
    $nivelApi = $camposLectura[$campoBase]['nivel'] ?? 'baja';
    if ($esMedida && $campoBase === 'medida') {
        $nivelApi = $camposLectura['medida']['nivel'] ?? 'baja';
    }
    if ($nivelApi === 'alta') $verdes++;
}

// Si la lectura ya está confirmada en la API, todos sus campos son verdes
if (is_array($lectura) && ($lectura['confirmado'] ?? false) === true) {
    $verdes = 10;
}

$pct = (int)round($verdes / 10 * 100);

$stmt = $conn->prepare(
    'INSERT INTO ruedas_validacion (id_expediente, posicion, puntos_verdes, puntos_totales, porcentaje)
     VALUES (?, ?, ?, 10, ?)
     ON DUPLICATE KEY UPDATE puntos_verdes = VALUES(puntos_verdes),
        porcentaje = VALUES(porcentaje), fecha = CURRENT_TIMESTAMP'
);
$verdesI = (int)$verdes;
$stmt->bind_param('isii', $idExpediente, $posicion, $verdesI, $pct);
$stmt->execute();
$stmt->close();
$conn->close();

echo json_encode(['ok' => true, 'guardados' => count($validos), 'validacion' => ['verdes' => $verdes, 'total' => 10, 'porcentaje' => $pct]]);
