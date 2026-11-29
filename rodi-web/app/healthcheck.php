<?php
/**
 * healthcheck.php - Comprobación del estado del servidor
 * Rodi Vision - Server
 * Devuelve texto plano y código HTTP 200 (todo OK) o 500 (fallo).
 */

header('Content-Type: text/plain; charset=utf-8');
http_response_code(200);

require __DIR__ . '/conexion.php';

echo "HEALTHCHECK - Rodi Vision - Server\n";
echo "----------------------------------\n";

// 1. PHP
echo "PHP       : OK (version " . PHP_VERSION . ")\n";

// 2. Servidor web
echo "Servidor  : OK (" . ($_SERVER['SERVER_SOFTWARE'] ?? 'no disponible') . ")\n";

// 3. Base de datos (usando conexion.php)
$conn = conectar();

if (is_null($conn)) {
    echo "MySQL     : ERROR - no se pudo conectar con " . DB_NAME . " como " . DB_USER . "\n";
    echo "ESTADO    : FALLO\n";
    http_response_code(500);
    exit;
}

echo "MySQL     : OK (conectado a '" . DB_NAME . "' como '" . DB_USER . "')\n";

// 4. Datos reales: la tabla 'estado' existe y tiene contenido
$resultado = $conn->query("SELECT COUNT(*) AS total FROM estado");

if ($resultado === false) {
    echo "Tabla     : ERROR - no se pudo consultar 'estado'\n";
    echo "ESTADO    : FALLO\n";
    http_response_code(500);
    $conn->close();
    exit;
}

$fila = $resultado->fetch_assoc();
echo "Tabla     : OK ('estado' accesible, " . $fila['total'] . " registro/s)\n";

$conn->close();

echo "----------------------------------\n";
echo "ESTADO    : TODO FUNCIONA CORRECTAMENTE\n";
?>
