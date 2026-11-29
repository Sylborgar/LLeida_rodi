<?php
/**
 * estado_lecturas.php - Estado de la lectura IA por rueda (JSON ligero).
 * Lo usa el expediente para auto-refrescarse mientras las lecturas
 * se están generando en segundo plano.
 * Respuesta: {ok, lecturas: {"FL": {estado, needs_review, confirmado, confianza_global}, ...}}
 */
session_start();
header('Content-Type: application/json; charset=utf-8');

if (empty($_SESSION['tecnico_id'])) {
    http_response_code(401);
    echo json_encode(['ok' => false, 'error' => 'sin sesion']);
    exit;
}

$id = (int)($_GET['exp'] ?? 0);
if ($id <= 0) {
    http_response_code(400);
    echo json_encode(['ok' => false, 'error' => 'exp invalido']);
    exit;
}

require __DIR__ . '/conexion.php';
$conn = conectar();
if (is_null($conn)) {
    http_response_code(503);
    echo json_encode(['ok' => false, 'error' => 'sin bd']);
    exit;
}

// Captura = código del expediente (EXP-0001) + posiciones con fotos
$stmt = $conn->prepare('SELECT DISTINCT posicion FROM foto_rueda WHERE id_expediente = ? AND ok = 1');
$stmt->bind_param('i', $id);
$stmt->execute();
$res = $stmt->get_result();
$posiciones = [];
while ($f = $res->fetch_assoc()) $posiciones[] = $f['posicion'];
$stmt->close();
$conn->close();

$captura = 'EXP-' . sprintf('%04d', $id);

$lecturas = [];
foreach ($posiciones as $p) {
    $ctx = stream_context_create(['http' => ['timeout' => 10, 'ignore_errors' => true]]);
    $res = @file_get_contents(
        "http://127.0.0.1:8000/capturas/" . rawurlencode($captura) . "/ruedas/{$p}/lectura",
        false, $ctx
    );
    $codigo = 0;
    foreach ($http_response_header ?? [] as $h) {
        if (preg_match('#^HTTP/\S+\s+(\d{3})#', $h, $m)) $codigo = (int)$m[1];
    }

    if ($codigo === 200) {
        $l = json_decode($res, true);
        $lecturas[$p] = [
            'estado'           => 'lista',
            'needs_review'     => $l['needs_review'] ?? null,
            'confirmado'       => $l['confirmado'] ?? null,
            'confianza_global' => $l['confianza_global'] ?? null
        ];
    } elseif ($codigo === 404) {
        $lecturas[$p] = ['estado' => 'pendiente'];   // la lectura sigue generándose
    } else {
        $lecturas[$p] = ['estado' => 'error'];
    }
}

echo json_encode(['ok' => true, 'lecturas' => $lecturas]);
