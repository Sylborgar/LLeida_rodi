<?php
/**
 * registrar_foto.php - Endpoint interno (AJAX) llamado tras subir una
 * foto con ok:true a la API de análisis.
 *
 * 1. Verifica SERVER-SIDE contra la API (GET .../check) que la foto existe.
 * 2. Si existe: registra la ruta en `informacion`
 *    (data/wheels/info/<captura>/<pos>/<rol>.jpg) y la fila de estado
 *    en `foto_rueda` (UI + sesiones).
 * Si la API no está disponible, solo guarda el estado de UI.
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

$accion       = (string)($entrada['accion'] ?? 'registrar');
$idExpediente = (int)($entrada['id_expediente'] ?? 0);
$captura      = trim((string)($entrada['captura'] ?? ''));
$posicion     = strtoupper(trim((string)($entrada['posicion'] ?? '')));
$rol          = strtolower(trim((string)($entrada['rol'] ?? '')));
$forzada      = !empty($entrada['forzada']);

$mapaPos = ['BL' => 'RL', 'BR' => 'RR'];
if (isset($mapaPos[$posicion])) $posicion = $mapaPos[$posicion];

function log_fallo(string $motivo, array $datos): void {
    @file_put_contents('/tmp/rodi_fallos.log', date('H:i:s') . " | " . $motivo . " | " . substr((string)json_encode($datos), 0, 500) . "\n", FILE_APPEND);
}

$esEliminar = ($accion === 'eliminar');

if ($idExpediente <= 0
    || !preg_match('/^[A-Za-z0-9_-]{1,64}$/', $captura)
    || !in_array($posicion, ['FL', 'FR', 'RL', 'RR'], true)
    || !in_array($rol, ['rueda', 'medida', 'dot', 'estado'], true)) {
    log_fallo('datos invalidos (registrar_foto)', $entrada);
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

$etiqueta = $posicion . '_' . $rol;

// ---------- Acción eliminar: borra el fichero + foto_rueda + informacion ----------
if ($esEliminar) {
    // Fichero de la foto y lectura de esa rueda en el disco de la API
    @unlink('/opt/lleida_rodi/data/wheels/info/' . $captura . '/' . $posicion . '/' . $rol . '.jpg');
    @unlink('/opt/lleida_rodi/data/wheels/processed/' . $captura . '/' . $posicion . '/lectura.json');

    $stmt = $conn->prepare('DELETE FROM foto_rueda WHERE id_expediente = ? AND posicion = ? AND rol = ?');
    $stmt->bind_param('iss', $idExpediente, $posicion, $rol);
    $stmt->execute();
    $stmt->close();

    $stmt = $conn->prepare('DELETE FROM informacion WHERE id_expediente = ? AND etiqueta = ?');
    $stmt->bind_param('is', $idExpediente, $etiqueta);
    $stmt->execute();
    $stmt->close();

    // 3. Las correcciones manuales de ESA rueda también se eliminan
    $stmt = $conn->prepare('DELETE FROM lectura_manual WHERE id_expediente = ? AND posicion = ?');
    $stmt->bind_param('is', $idExpediente, $posicion);
    $stmt->execute();
    $stmt->close();
    $conn->close();
    echo json_encode(['ok' => true, 'eliminada' => true]);
    exit;
}

// ---------- Registrar: verifica en la API y guarda ----------
$verificado = false;
$check = @file_get_contents(
    "http://127.0.0.1:8000/capturas/" . rawurlencode($captura) . "/ruedas/{$posicion}/check"
);
if ($check !== false) {
    $c = json_decode($check, true);
    if (is_array($c) && isset($c['faltan']) && !in_array($rol, $c['faltan'], true)) {
        $verificado = true;   // la API confirma que tiene esa foto
    }
}

// Estado de UI (foto_rueda): una fila por (expediente, posicion, rol)
$stmt = $conn->prepare(
    'INSERT INTO foto_rueda (id_expediente, captura, posicion, rol, ok, forzada)
     VALUES (?, ?, ?, ?, 1, ?)
     ON DUPLICATE KEY UPDATE ok = 1, forzada = VALUES(forzada), fecha = CURRENT_TIMESTAMP'
);
$stmt->bind_param('isssi', $idExpediente, $captura, $posicion, $rol, $forzada);
$stmt->execute();
$stmt->close();

// Ruta de la foto en Informacion (solo si la API la tiene en disco)
if ($verificado) {
    $ruta = "data/wheels/info/{$captura}/{$posicion}/{$rol}.jpg";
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

$conn->close();
echo json_encode(['ok' => true, 'verificado' => $verificado]);
