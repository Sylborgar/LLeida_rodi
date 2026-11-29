<?php
/**
 * eliminar_expediente.php - Elimina un expediente (solo POST)
 * La clave ajena con ON DELETE CASCADE borra también sus
 * imágenes (informacion) e informes (informe).
 */
session_start();

if (empty($_SESSION['tecnico_id'])) {
    header('Location: login.php');
    exit;
}

// Solo se acepta POST con token CSRF válido
if ($_SERVER['REQUEST_METHOD'] !== 'POST' || !hash_equals($_SESSION['csrf'] ?? '', $_POST['csrf'] ?? '')) {
    header('Location: panel.php');
    exit;
}

$id = (int)($_POST['id'] ?? 0);

if ($id > 0) {
    require __DIR__ . '/conexion.php';
    $conn = conectar();
    if (!is_null($conn)) {
        $stmt = $conn->prepare('DELETE FROM expediente WHERE id = ?');
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $stmt->close();
        $conn->close();
    }
}

header('Location: panel.php?eliminado=1');
exit;
