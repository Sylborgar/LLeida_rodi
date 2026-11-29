<?php
/**
 * login.php - Panel de inicio de sesión para técnicos del taller
 * Rodi Motor Services
 */

session_start();
require __DIR__ . '/conexion.php';

// ---------- Token CSRF ----------
if (empty($_SESSION['csrf'])) {
    $_SESSION['csrf'] = bin2hex(random_bytes(32));
}

$error = '';

// ---------- Procesar el formulario ----------
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $usuario   = trim($_POST['usuario'] ?? '');
    $contrasena = $_POST['contrasena'] ?? '';
    $token     = $_POST['csrf'] ?? '';

    // Validar token CSRF
    if (!hash_equals($_SESSION['csrf'], $token)) {
        $error = 'Sesión no válida. Vuelve a intentarlo.';
    } elseif ($usuario === '' || $contrasena === '') {
        $error = 'Rellena usuario y contraseña.';
    } else {
        $conn = conectar();

        if (is_null($conn)) {
            $error = 'Error de conexión con la base de datos.';
        } else {
            // Consulta preparada (evita inyección SQL)
            $stmt = $conn->prepare('SELECT id, usuario, contrasena, nombre, rol FROM tecnico WHERE usuario = ?');
            $stmt->bind_param('s', $usuario);
            $stmt->execute();
            $resultado = $stmt->get_result();
            $tecnico = $resultado->fetch_assoc();
            $stmt->close();
            $conn->close();

            // Verificar contraseña con hash seguro
            if ($tecnico && password_verify($contrasena, $tecnico['contrasena'])) {
                session_regenerate_id(true);           // evita fijación de sesión
                $_SESSION['tecnico_id']      = (int) $tecnico['id'];
                $_SESSION['tecnico_usuario'] = $tecnico['usuario'];
                $_SESSION['tecnico_nombre']  = $tecnico['nombre'] ?: $tecnico['usuario'];
                $_SESSION['tecnico_rol']     = $tecnico['rol'];

                // Cookie para el gate de Apache en /api y /fotos-api
                setcookie('rodi_api', '1', [
                    'expires'  => time() + 604800,
                    'path'     => '/',
                    'httponly' => true,
                    'samesite' => 'Lax'
                ]);

                header('Location: panel.php');
                exit;
            }

            // Mensaje genérico (no se revela si el usuario existe)
            $error = 'Usuario o contraseña incorrectos.';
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
    <title>Iniciar sesión | Rodi Motor Services</title>
    <link rel="icon" type="image/png" href="assets/img/logo_rodi.png">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Fira+Sans+Condensed:wght@400;600;700&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css">
    <link rel="stylesheet" href="assets/css/estilo.css?v=7">
</head>
<body>

<main class="login-contenedor">
    <div class="login-caja">
        <!-- Logo oficial de la empresa -->
        <img src="assets/img/logo_rodi.png" alt="Rodi Motor Services" class="logo-img">

        <p class="login-subtitulo">Acceso empleados del taller</p>

        <?php if ($error !== ''): ?>
            <div class="mensaje-error"><?= htmlspecialchars($error) ?></div>
        <?php endif; ?>

        <form method="post" action="login.php" autocomplete="on">
            <input type="hidden" name="csrf" value="<?= htmlspecialchars($_SESSION['csrf']) ?>">

            <div class="campo">
                <label for="usuario">Usuario</label>
                <input type="text" id="usuario" name="usuario"
                       placeholder="Tu usuario"
                       autocomplete="username"
                       autocapitalize="none"
                       required autofocus>
            </div>

            <div class="campo">
                <label for="contrasena">Contraseña</label>
                <div class="campo-password">
                    <input type="password" id="contrasena" name="contrasena"
                           placeholder="••••••••"
                           autocomplete="current-password" required>
                    <button type="button" class="toggle-ver" id="toggleVer"
                            aria-label="Mostrar contraseña">
                        <i class="fa-solid fa-eye" id="iconoVer"></i>
                    </button>
                </div>
            </div>

            <button type="submit" class="boton-principal">
                <i class="fa-solid fa-right-to-bracket"></i>&nbsp; Entrar
            </button>
        </form>

        <p class="login-pie">Rodi Motor Services © <?= date('Y') ?></p>
    </div>
</main>

<script>
    // Mostrar / ocultar contraseña (útil en móvil)
    document.getElementById('toggleVer').addEventListener('click', function () {
        const input = document.getElementById('contrasena');
        const icono = document.getElementById('iconoVer');
        const visible = input.type === 'text';
        input.type = visible ? 'password' : 'text';
        icono.className = visible ? 'fa-solid fa-eye' : 'fa-solid fa-eye-slash';
        this.setAttribute('aria-label', visible ? 'Mostrar contraseña' : 'Ocultar contraseña');
    });
</script>

</body>
</html>
