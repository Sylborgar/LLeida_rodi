<?php
/**
 * guardar_foto.php - Endpoint interno (AJAX) que registra en MySQL
 * cada foto de rueda aceptada por la API de análisis.
 * Recibe JSON: {id_expediente, captura, posicion, rol, ok, forzada}
 * El campo ok=1 solo se escribe si la API aceptó la foto.
 */
session_start();
header('Content-Type: application/json; charset=utf-8');

if (empty($_SESSION['tecnico_id'])) {
    http_response_code(401);
    echo json_encode(['ok' => false, 'error' => 'sin sesion']);
    exit;
}

// CSRF por cabecera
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
$captura      = (string)($entrada['captura'] ?? '');
$posicion     = (string)($entrada['posicion'] ?? '');
$rol          = (string)($entrada['rol'] ?? '');
$okFoto       = !empty($entrada['ok']);
$forzada      = !empty($entrada['forzada']);

$accion = (string)($entrada['accion'] ?? '');
$esEliminar = ($accion === 'eliminar');

// Validaciones (la acción eliminar no necesita captura)
if ($idExpediente <= 0
    || !in_array($posicion, ['FL', 'FR', 'RL', 'RR'], true)
    || !in_array($rol, ['rueda', 'medida', 'dot', 'estado'], true)
    || (!$esEliminar && !preg_match('/^[A-Za-z0-9_-]{1,64}$/', $captura))) {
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

// Acción especial: eliminar una foto concreta ya hecha
if (($entrada['accion'] ?? '') === 'eliminar') {
    $stmt = $conn->prepare('DELETE FROM foto_rueda WHERE id_expediente = ? AND posicion = ? AND rol = ?');
    $stmt->bind_param('iss', $idExpediente, $posicion, $rol);
    $stmt->execute();
    $filas = $stmt->affected_rows;
    $stmt->close();
    $conn->close();
    echo json_encode(['ok' => true, 'eliminadas' => $filas]);
    exit;
}

// Una fila por (expediente, posicion, rol): se actualiza si se repite
$stmt = $conn->prepare(
    'INSERT INTO foto_rueda (id_expediente, captura, posicion, rol, ok, forzada)
     VALUES (?, ?, ?, ?, ?, ?)
     ON DUPLICATE KEY UPDATE ok = VALUES(ok), forzada = VALUES(forzada), fecha = CURRENT_TIMESTAMP'
);
$stmt->bind_param('isssii', $idExpediente, $captura, $posicion, $rol, $okFoto, $forzada);
$correcto = $stmt->execute();
$stmt->close();
$conn->close();

echo json_encode(['ok' => $correcto]);
