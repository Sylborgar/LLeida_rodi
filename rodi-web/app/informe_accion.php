<?php
/**
 * informe_accion.php - Los tres botones del informe.
 *   ?exp=ID&accion=generar    -> genera el PDF, lo registra en `informe` y vuelve al expediente
 *   ?exp=ID&accion=ver        -> sirve el ultimo PDF EN LINEA (visualizar, no descarga)
 *   ?exp=ID&accion=descargar  -> sirve el ultimo PDF como DESCARGA
 */
session_start();

if (empty($_SESSION['tecnico_id'])) {
    header('Location: login.php');
    exit;
}

require __DIR__ . '/conexion.php';
require_once __DIR__ . '/informe_pdf.php';

$idExp  = (int)($_GET['exp'] ?? 0);
$accion = (string)($_GET['accion'] ?? '');
$tecnico = (string)($_SESSION['tecnico_nombre'] ?? $_SESSION['tecnico'] ?? $_SESSION['usuario'] ?? '');

$conn = conectar();
if (is_null($conn)) { http_response_code(500); exit('Sin conexión a la base de datos.'); }

$stmt = $conn->prepare('SELECT id FROM expediente WHERE id = ?');
$stmt->bind_param('i', $idExp);
$stmt->execute();
$exp = $stmt->get_result()->fetch_assoc();
$stmt->close();
if (!$exp) { http_response_code(404); exit('Expediente no encontrado.'); }

$codigo = 'EXP-' . sprintf('%04d', $idExp);

/* -------------------------------------------------- generar */
if ($accion === 'generar') {
    $res = informe_generar($conn, $idExp, $tecnico);
    if (empty($res['ok'])) {
        @file_put_contents('/tmp/rodi_fallos.log', date('H:i:s') . " | informe_pdf | " . ($res['error'] ?? '?') . "\n", FILE_APPEND);
        $conn->close();
        header('Location: expediente.php?id=' . $idExp . '&informe=error');
        exit;
    }
    // registrar el informe (id_informacion NULL si la columna lo permite, 0 si no)
    $q = $conn->query("SELECT IS_NULLABLE FROM information_schema.COLUMNS
                       WHERE TABLE_SCHEMA = 'rodi_motor' AND TABLE_NAME = 'informe' AND COLUMN_NAME = 'id_informacion'");
    $nullable = $q && (($q->fetch_assoc()['IS_NULLABLE'] ?? 'YES') === 'YES');
    $idInfo = $nullable ? null : 0;
    $json = json_encode([
        'archivo'  => basename($res['archivo']),
        'fecha'    => date('Y-m-d H:i:s'),
        'tecnico'  => $tecnico,
        'codigo'   => $res['codigo'],
    ], JSON_UNESCAPED_UNICODE);
    $stmt = $conn->prepare('INSERT INTO informe (id_expediente, id_informacion, jsons) VALUES (?, ?, ?)');
    $stmt->bind_param('iis', $idExp, $idInfo, $json);
    $stmt->execute();
    $stmt->close();
    $conn->close();
    header('Location: expediente.php?id=' . $idExp . '&informe=generado');
    exit;
}

/* ------------------------------------------ ver / descargar */
if ($accion === 'ver' || $accion === 'descargar') {
    $stmt = $conn->prepare('SELECT jsons FROM informe WHERE id_expediente = ? ORDER BY id DESC LIMIT 1');
    $stmt->bind_param('i', $idExp);
    $stmt->execute();
    $row = $stmt->get_result()->fetch_assoc();
    $stmt->close();
    $conn->close();

    $archivo = null;
    if ($row) {
        $meta = json_decode((string)$row['jsons'], true);
        $nombre = basename((string)($meta['archivo'] ?? ''));
        if ($nombre !== '' && is_file(DIR_INFORMES . '/' . $nombre)) {
            $archivo = DIR_INFORMES . '/' . $nombre;
        }
    }
    if ($archivo === null) { http_response_code(404); exit('Todavía no hay informe generado para este expediente.'); }

    $nombreSalida = 'Rodi_Informe_' . $codigo . '_' . date('Ymd_Hi') . '.pdf';
    header('Content-Type: application/pdf');
    header('Content-Length: ' . (string)filesize($archivo));
    header('Cache-Control: no-store');
    header('Content-Disposition: ' . ($accion === 'ver' ? 'inline' : 'attachment') . '; filename="' . $nombreSalida . '"');
    readfile($archivo);
    exit;
}

http_response_code(400);
exit('Acción no válida.');
