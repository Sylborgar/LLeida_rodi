<?php
/**
 * logout.php - Cierra la sesión del técnico
 */
session_start();

// Borrar todas las variables de sesión
$_SESSION = [];

// Eliminar la cookie de sesión
if (ini_get('session.use_cookies')) {
    $parametros = session_get_cookie_params();
    setcookie(session_name(), '', time() - 42000,
        $parametros['path'], $parametros['domain'],
        $parametros['secure'], $parametros['httponly']);
}

session_destroy();

// Quitar también la cookie que protege /api y /fotos-api
setcookie('rodi_api', '', ['expires' => time() - 42000, 'path' => '/', 'httponly' => true]);

header('Location: login.php');
exit;
