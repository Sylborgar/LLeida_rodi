<?php
/**
 * usuarios.php - Gestión de usuarios (solo administradores)
 * Lista todos los técnicos del taller y permite crear nuevos.
 */
session_start();

// Protección: solo administradores
if (empty($_SESSION['tecnico_id']) || ($_SESSION['tecnico_rol'] ?? '') !== 'admin') {
    header('Location: panel.php');
    exit;
}

require __DIR__ . '/conexion.php';

$usuarios = [];
$conn = conectar();
if (!is_null($conn)) {
    $resultado = $conn->query('SELECT id, usuario, nombre, rol, creado_en FROM tecnico ORDER BY id');
    while ($fila = $resultado->fetch_assoc()) {
        $usuarios[] = $fila;
    }
    $conn->close();
}
?>
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="theme-color" content="#404140">
    <title>Usuarios | Rodi Motor Services</title>
    <link rel="icon" type="image/png" href="assets/img/logo_rodi.png">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Fira+Sans+Condensed:wght@400;600;700&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css">
    <link rel="stylesheet" href="assets/css/estilo.css">
</head>
<body>

<header class="cabecera">
    <img src="assets/img/logo_rodi.png" alt="Rodi Motor Services" class="logo-img-mini">
    <div class="cabecera-datos">
        <span class="cabecera-usuario">
            <i class="fa-solid fa-user"></i> <?= htmlspecialchars($_SESSION['tecnico_usuario']) ?>
        </span>
        <a href="panel.php" class="boton-salir">
            <i class="fa-solid fa-arrow-left"></i> Volver
        </a>
    </div>
</header>

<main class="panel-contenedor">
    <h1 class="panel-saludo">Gestión de usuarios</h1>
    <p class="panel-sub">Técnicos con acceso al panel del taller</p>

    <a href="nuevo_usuario.php" class="boton-nuevo">
        <span class="boton-nuevo-icono"><i class="fa-solid fa-user-plus"></i></span>
        <span class="boton-nuevo-texto">
            Nuevo usuario
            <small>dar acceso a un técnico</small>
        </span>
    </a>

    <h2 class="seccion-titulo">Usuarios registrados (<?= count($usuarios) ?>)</h2>

    <?php if (empty($usuarios)): ?>
        <div class="vacio">
            <i class="fa-solid fa-users vacio-icono"></i>
            No hay usuarios registrados.
        </div>
    <?php else: ?>
        <?php foreach ($usuarios as $u): ?>
            <div class="usuario-fila">
                <i class="fa-solid fa-user icono"></i>
                <div class="datos">
                    <p class="nombre"><?= htmlspecialchars($u['nombre'] ?: $u['usuario']) ?></p>
                    <p class="usuario-linea">
                        @<?= htmlspecialchars($u['usuario']) ?>
                        · desde <?= htmlspecialchars($u['creado_en']) ?>
                    </p>
                </div>
                <span class="badge-rol <?= htmlspecialchars($u['rol']) ?>">
                    <i class="fa-solid <?= $u['rol'] === 'admin' ? 'fa-shield-halved' : 'fa-wrench' ?>"></i>
                    <?= htmlspecialchars($u['rol']) ?>
                </span>
            </div>
        <?php endforeach; ?>
    <?php endif; ?>
</main>

</body>
</html>
