<?php
/**
 * nuevo_usuario.php - Crear un nuevo técnico (solo administradores)
 * Guarda el usuario en la tabla tecnico con la contraseña como hash.
 */
session_start();

// Protección: solo administradores
if (empty($_SESSION['tecnico_id']) || ($_SESSION['tecnico_rol'] ?? '') !== 'admin') {
    header('Location: panel.php');
    exit;
}

require __DIR__ . '/conexion.php';

if (empty($_SESSION['csrf'])) {
    $_SESSION['csrf'] = bin2hex(random_bytes(32));
}

$error = '';
$exito = '';
$valores = ['usuario' => '', 'nombre' => '', 'rol' => 'tecnico'];

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $usuario   = trim($_POST['usuario'] ?? '');
    $nombre    = trim($_POST['nombre'] ?? '');
    $contrasena = $_POST['contrasena'] ?? '';
    $contrasena2 = $_POST['contrasena2'] ?? '';
    $rol       = ($_POST['rol'] ?? '') === 'admin' ? 'admin' : 'tecnico';
    $token     = $_POST['csrf'] ?? '';

    $valores['usuario'] = $usuario;
    $valores['nombre']  = $nombre;
    $valores['rol']     = $rol;

    if (!hash_equals($_SESSION['csrf'], $token)) {
        $error = 'Sesión no válida. Vuelve a intentarlo.';
    } elseif ($usuario === '' || $contrasena === '') {
        $error = 'Rellena usuario y contraseña.';
    } elseif (!preg_match('/^[a-zA-Z0-9._-]{3,30}$/', $usuario)) {
        $error = 'El usuario debe tener 3-30 caracteres (letras, números, . _ -).';
    } elseif (strlen($contrasena) < 6) {
        $error = 'La contraseña debe tener al menos 6 caracteres.';
    } elseif ($contrasena !== $contrasena2) {
        $error = 'Las contraseñas no coinciden.';
    } else {
        $conn = conectar();
        if (is_null($conn)) {
            $error = 'Error de conexión con la base de datos.';
        } else {
            // Comprobar si el usuario ya existe
            $stmt = $conn->prepare('SELECT id FROM tecnico WHERE usuario = ?');
            $stmt->bind_param('s', $usuario);
            $stmt->execute();
            $existe = $stmt->get_result()->fetch_assoc();
            $stmt->close();

            if ($existe) {
                $error = 'Ese nombre de usuario ya existe.';
            } else {
                $hash = password_hash($contrasena, PASSWORD_DEFAULT);
                $stmt = $conn->prepare('INSERT INTO tecnico (usuario, contrasena, rol, nombre) VALUES (?, ?, ?, ?)');
                $stmt->bind_param('ssss', $usuario, $hash, $rol, $nombre);
                if ($stmt->execute()) {
                    $exito = 'Usuario "' . $usuario . '" creado correctamente.';
                    $valores = ['usuario' => '', 'nombre' => '', 'rol' => 'tecnico'];
                } else {
                    $error = 'Error al crear el usuario.';
                }
                $stmt->close();
            }
            $conn->close();
        }
    }
}
?>
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="theme-color" content="#404140">
    <title>Nuevo usuario | Rodi Motor Services</title>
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
        <a href="usuarios.php" class="boton-salir">
            <i class="fa-solid fa-arrow-left"></i> Volver
        </a>
    </div>
</header>

<main class="panel-contenedor">
    <h1 class="panel-saludo">Nuevo usuario</h1>
    <p class="panel-sub">Dar acceso al panel a un técnico del taller</p>

    <?php if ($error !== ''): ?>
        <div class="mensaje-error"><?= htmlspecialchars($error) ?></div>
    <?php endif; ?>
    <?php if ($exito !== ''): ?>
        <div class="mensaje-ok"><i class="fa-solid fa-circle-check"></i> <?= htmlspecialchars($exito) ?></div>
    <?php endif; ?>

    <div class="login-caja formulario-caja">
        <form method="post" action="nuevo_usuario.php" autocomplete="off">
            <input type="hidden" name="csrf" value="<?= htmlspecialchars($_SESSION['csrf']) ?>">

            <div class="campo">
                <label for="usuario">Usuario</label>
                <input type="text" id="usuario" name="usuario"
                       placeholder="ej. jperez"
                       value="<?= htmlspecialchars($valores['usuario']) ?>"
                       autocapitalize="none" required autofocus>
            </div>

            <div class="campo">
                <label for="nombre">Nombre completo</label>
                <input type="text" id="nombre" name="nombre"
                       placeholder="ej. Jordi Pérez"
                       value="<?= htmlspecialchars($valores['nombre']) ?>">
            </div>

            <div class="campo">
                <label for="rol">Rol</label>
                <div class="campo-select">
                    <select id="rol" name="rol">
                        <option value="tecnico" <?= $valores['rol'] === 'tecnico' ? 'selected' : '' ?>>Técnico</option>
                        <option value="admin" <?= $valores['rol'] === 'admin' ? 'selected' : '' ?>>Administrador</option>
                    </select>
                    <i class="fa-solid fa-chevron-down"></i>
                </div>
            </div>

            <div class="campo">
                <label for="contrasena">Contraseña</label>
                <div class="campo-password">
                    <input type="password" id="contrasena" name="contrasena"
                           placeholder="Mínimo 6 caracteres"
                           autocomplete="new-password" required>
                    <button type="button" class="toggle-ver" data-ver="contrasena" aria-label="Mostrar contraseña">
                        <i class="fa-solid fa-eye"></i>
                    </button>
                </div>
            </div>

            <div class="campo">
                <label for="contrasena2">Confirmar contraseña</label>
                <div class="campo-password">
                    <input type="password" id="contrasena2" name="contrasena2"
                           placeholder="Repite la contraseña"
                           autocomplete="new-password" required>
                    <button type="button" class="toggle-ver" data-ver="contrasena2" aria-label="Mostrar contraseña">
                        <i class="fa-solid fa-eye"></i>
                    </button>
                </div>
            </div>

            <button type="submit" class="boton-principal">
                <i class="fa-solid fa-user-plus"></i>&nbsp; Crear usuario
            </button>
        </form>
    </div>
</main>

<script>
    // Ver / ocultar las contraseñas
    document.querySelectorAll('.toggle-ver').forEach(function (btn) {
        btn.addEventListener('click', function () {
            const input = document.getElementById(this.dataset.ver);
            const icono = this.querySelector('i');
            const visible = input.type === 'text';
            input.type = visible ? 'password' : 'text';
            icono.className = visible ? 'fa-solid fa-eye' : 'fa-solid fa-eye-slash';
            this.setAttribute('aria-label', visible ? 'Mostrar contraseña' : 'Ocultar contraseña');
        });
    });
</script>

</body>
</html>
