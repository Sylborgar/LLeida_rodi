<?php
/**
 * conexion.php - Conexion a la base de datos MySQL (rodi_motor).
 *
 * LAS CREDENCIALES NO ESTAN EN EL REPO: viven en config_local.php
 * (crealo a partir de config_local.php.example; esta en .gitignore).
 */

define('DB_HOST', '127.0.0.1');
define('DB_NAME', 'rodi_motor');

if (is_file(__DIR__ . '/config_local.php')) {
    require __DIR__ . '/config_local.php';
} else {
    die('Falta config_local.php: copia config_local.php.example y pon tus credenciales.');
}

/** Crea y devuelve la conexion MySQLi. Si falla, devuelve null. */
function conectar() {
    $conn = new mysqli(DB_HOST, DB_USER, DB_PASS, DB_NAME);
    if ($conn->connect_error) {
        return null;
    }
    return $conn;
}
?>
