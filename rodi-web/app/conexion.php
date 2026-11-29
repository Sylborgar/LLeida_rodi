<?php
/**
 * conexion.php - Configuración de conexión a la base de datos MySQL
 * Rodi Vision - Server
 *
 * Uso desde otra página PHP:
 *   require 'conexion.php';
 *   $conn = conectar();
 */

// Credenciales de la base de datos
define('DB_HOST', '127.0.0.1');
define('DB_USER', 'user');
define('DB_PASS', 'asdf1234');
define('DB_NAME', 'rodi_motor');

/**
 * Crea y devuelve la conexión MySQLi.
 * Si falla, devuelve null (el resultado se comprueba con is_null).
 */
function conectar() {
    $conn = new mysqli(DB_HOST, DB_USER, DB_PASS, DB_NAME);
    if ($conn->connect_error) {
        return null;
    }
    return $conn;
}
?>
