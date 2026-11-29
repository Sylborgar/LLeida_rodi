<?php
/**
 * panel.php - Panel principal del técnico
 * Listado de expedientes (acceso a cada uno) + menú de funciones
 * + botón de crear un nuevo expediente.
 */
session_start();

// Protección: solo técnicos con sesión iniciada
if (empty($_SESSION['tecnico_id'])) {
    header('Location: login.php');
    exit;
}
$esAdmin = ($_SESSION['tecnico_rol'] ?? '') === 'admin';

require __DIR__ . '/conexion.php';

if (empty($_SESSION['csrf'])) {
    $_SESSION['csrf'] = bin2hex(random_bytes(32));
}

$expedientes = [];
$conn = conectar();
if (!is_null($conn)) {
    $resultado = $conn->query('SELECT id, nombre_cliente, matricula_coche, estado, creado_en FROM expediente ORDER BY id DESC');
    while ($fila = $resultado->fetch_assoc()) {
        $expedientes[] = $fila;
    }
    $conn->close();
}

$eliminado = isset($_GET['eliminado']);
?>
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="theme-color" content="#404140">
    <title>Panel | Rodi Motor Services</title>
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

        <!-- Menú de funciones -->
        <div class="menu-contenedor">
            <button class="menu-btn" id="btnMenu" aria-label="Abrir menú" aria-expanded="false">
                <i class="fa-solid fa-bars"></i>
            </button>
            <nav class="menu-desplegable" id="menuPrincipal" aria-label="Menú principal">
                <p class="menu-titulo">Menú</p>
                <a class="menu-item" href="nuevo_expediente.php">
                    <i class="fa-solid fa-car-side"></i> Nuevo expediente
                </a>
                <a class="menu-item" href="healthcheck.php">
                    <i class="fa-solid fa-heart-pulse"></i> Estado del servidor
                </a>
                <?php if ($esAdmin): ?>
                <a class="menu-item" href="usuarios.php">
                    <i class="fa-solid fa-users-gear"></i> Gestión de usuarios
                </a>
                <?php endif; ?>
                <div class="menu-sep"></div>
                <a class="menu-item menu-salir" href="logout.php">
                    <i class="fa-solid fa-right-from-bracket"></i> Cerrar sesión
                </a>
            </nav>
        </div>
    </div>
</header>

<main class="panel-contenedor">
    <h1 class="panel-saludo">Hola, <?= htmlspecialchars($_SESSION['tecnico_nombre']) ?></h1>
    <p class="panel-sub">¿Qué hacemos hoy en el taller?</p>

    <!-- Botón GRANDE: crear nuevo expediente -->
    <a href="nuevo_expediente.php" class="boton-nuevo">
        <span class="boton-nuevo-icono"><i class="fa-solid fa-plus"></i></span>
        <span class="boton-nuevo-texto">
            Nuevo expediente
            <small>entrada de vehículo al taller</small>
        </span>
    </a>

    <h2 class="seccion-titulo">Mis expedientes (<?= count($expedientes) ?>)</h2>

    <?php if ($eliminado): ?>
        <div class="mensaje-ok"><i class="fa-solid fa-circle-check"></i> Expediente eliminado correctamente</div>
    <?php endif; ?>

    <?php if (empty($expedientes)): ?>
        <div class="vacio">
            <i class="fa-solid fa-folder-open vacio-icono"></i>
            Todavía no hay expedientes.<br>
            Crea el primero con el botón de arriba.
        </div>
    <?php else: ?>
        <?php foreach ($expedientes as $e): ?>
            <?php $codigo = 'EXP-' . sprintf('%04d', $e['id']); ?>
            <div class="tarjeta-exp">
                <a class="tarjeta-exp-enlace" href="expediente.php?id=<?= (int)$e['id'] ?>">
                    <p class="exp-codigo-mini"><?= htmlspecialchars($codigo) ?></p>
                    <p class="exp-cliente"><?= htmlspecialchars($e['nombre_cliente']) ?></p>
                    <p class="exp-detalle">
                        <span class="chip-matricula"><?= htmlspecialchars($e['matricula_coche']) ?></span>
                        <span class="badge-estado <?= htmlspecialchars($e['estado']) ?>"><?= htmlspecialchars($e['estado']) ?></span>
                    </p>
                </a>
                <form class="tarjeta-exp-eliminar" method="post" action="eliminar_expediente.php"
                      onsubmit="return confirm('¿Eliminar <?= htmlspecialchars($codigo) ?> de <?= htmlspecialchars($e['nombre_cliente']) ?>? Se borrarán sus fotos e informes.');">
                    <input type="hidden" name="csrf" value="<?= htmlspecialchars($_SESSION['csrf']) ?>">
                    <input type="hidden" name="id" value="<?= (int)$e['id'] ?>">
                    <button type="submit" class="boton-eliminar-mini" aria-label="Eliminar <?= htmlspecialchars($codigo) ?>">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                </form>
            </div>
        <?php endforeach; ?>
    <?php endif; ?>
</main>

<script>
    // Abrir/cerrar el menú; se cierra al tocar fuera
    const btnMenu = document.getElementById('btnMenu');
    const menu = document.getElementById('menuPrincipal');
    btnMenu.addEventListener('click', function (e) {
        e.stopPropagation();
        const abierto = menu.classList.toggle('abierto');
        this.setAttribute('aria-expanded', abierto ? 'true' : 'false');
    });
    document.addEventListener('click', function (e) {
        if (!menu.contains(e.target) && e.target !== btnMenu) {
            menu.classList.remove('abierto');
            btnMenu.setAttribute('aria-expanded', 'false');
        }
    });
</script>

</body>
</html>
