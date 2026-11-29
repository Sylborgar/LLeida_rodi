<?php
/**
 * nuevo_expediente.php - Formulario de creación de expediente
 * Paso 1: datos del cliente y del vehículo.
 * Guarda en las tablas `clientes` y `expediente` y redirige
 * automáticamente a la página independiente del expediente creado.
 */
session_start();

// Protección: solo técnicos con sesión iniciada
if (empty($_SESSION['tecnico_id'])) {
    header('Location: login.php');
    exit;
}

require __DIR__ . '/conexion.php';

if (empty($_SESSION['csrf'])) {
    $_SESSION['csrf'] = bin2hex(random_bytes(32));
}

$error = '';
$valores = ['nombre' => '', 'apellidos' => '', 'correo' => '', 'modelo_coche' => '', 'matricula_coche' => ''];

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $token = $_POST['csrf'] ?? '';

    foreach (array_keys($valores) as $campo) {
        $valores[$campo] = trim($_POST[$campo] ?? '');
    }
    // Matrícula normalizada (mayúsculas, sin espacios ni guiones)
    $matricula = strtoupper(preg_replace('/[\s-]/', '', $valores['matricula_coche']));

    if (!hash_equals($_SESSION['csrf'], $token)) {
        $error = 'Sesión no válida. Vuelve a intentarlo.';
    } elseif ($valores['nombre'] === '' || $valores['apellidos'] === '' || $valores['correo'] === ''
           || $valores['modelo_coche'] === '' || $valores['matricula_coche'] === '') {
        $error = 'Rellena todos los campos.';
    } elseif (mb_strlen($valores['nombre']) > 100) {
        $error = 'El nombre es demasiado largo (máx. 100).';
    } elseif (mb_strlen($valores['apellidos']) > 150) {
        $error = 'Los apellidos son demasiado largos (máx. 150).';
    } elseif (!filter_var($valores['correo'], FILTER_VALIDATE_EMAIL)) {
        $error = 'El correo electrónico no tiene un formato válido.';
    } elseif (mb_strlen($valores['modelo_coche']) > 100) {
        $error = 'El modelo del coche es demasiado largo (máx. 100).';
    } elseif (!preg_match('/^[A-Z0-9]{5,8}$/', $matricula)) {
        $error = 'La matrícula no tiene un formato válido (ej. 1234ABC).';
    } else {
        $conn = conectar();
        if (is_null($conn)) {
            $error = 'Error de conexión con la base de datos.';
        } else {
            // Cliente y expediente se crean juntos: transacción
            $conn->begin_transaction();
            try {
                $stmt = $conn->prepare('INSERT INTO clientes (nombre, apellidos, correo, modelo_coche, matricula_coche) VALUES (?, ?, ?, ?, ?)');
                $stmt->bind_param('sssss', $valores['nombre'], $valores['apellidos'], $valores['correo'], $valores['modelo_coche'], $matricula);
                $stmt->execute();
                $idCliente = $conn->insert_id;
                $stmt->close();

                $nombreCompleto = $valores['nombre'] . ' ' . $valores['apellidos'];
                $stmt = $conn->prepare('INSERT INTO expediente (id_cliente, nombre_cliente, matricula_coche) VALUES (?, ?, ?)');
                $stmt->bind_param('iss', $idCliente, $nombreCompleto, $matricula);
                $stmt->execute();
                $idExpediente = $conn->insert_id;
                $stmt->close();

                $conn->commit();

                // Redirige automáticamente a la página independiente del expediente
                header('Location: expediente.php?id=' . $idExpediente . '&nuevo=1');
                exit;
            } catch (Throwable $e) {
                $conn->rollback();
                $error = 'Error al guardar el expediente. Inténtalo de nuevo.';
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
    <title>Nuevo expediente | Rodi Motor Services</title>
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
    <h1 class="panel-saludo">Nuevo expediente</h1>
    <p class="panel-sub">Paso 1 de 2 · Datos del cliente y del vehículo</p>

    <?php if ($error !== ''): ?>
        <div class="mensaje-error"><?= htmlspecialchars($error) ?></div>
    <?php endif; ?>

    <div class="login-caja formulario-caja">
        <form method="post" action="nuevo_expediente.php" autocomplete="off">
            <input type="hidden" name="csrf" value="<?= htmlspecialchars($_SESSION['csrf']) ?>">

            <p class="grupo-titulo"><i class="fa-solid fa-user"></i> Datos del cliente</p>

            <div class="campo">
                <label for="nombre">Nombre</label>
                <input type="text" id="nombre" name="nombre"
                       placeholder="ej. Jordi" maxlength="100"
                       value="<?= htmlspecialchars($valores['nombre']) ?>" required autofocus>
            </div>

            <div class="campo">
                <label for="apellidos">Apellidos</label>
                <input type="text" id="apellidos" name="apellidos"
                       placeholder="ej. Pérez Gómez" maxlength="150"
                       value="<?= htmlspecialchars($valores['apellidos']) ?>" required>
            </div>

            <div class="campo">
                <label for="correo">Correo electrónico</label>
                <input type="email" id="correo" name="correo"
                       placeholder="ej. jordi@correo.com" maxlength="150"
                       value="<?= htmlspecialchars($valores['correo']) ?>" required>
            </div>

            <p class="grupo-titulo"><i class="fa-solid fa-car"></i> Datos del vehículo</p>

            <div class="campo">
                <label for="modelo_coche">Modelo del coche</label>
                <input type="text" id="modelo_coche" name="modelo_coche"
                       placeholder="ej. Seat Ibiza 1.6 TDI" maxlength="100"
                       value="<?= htmlspecialchars($valores['modelo_coche']) ?>" required>
            </div>

            <div class="campo">
                <label for="matricula_coche">Matrícula</label>
                <input type="text" id="matricula_coche" name="matricula_coche"
                       placeholder="ej. 1234ABC" maxlength="10"
                       value="<?= htmlspecialchars($valores['matricula_coche']) ?>"
                       autocapitalize="characters" required>
            </div>

            <button type="submit" class="boton-principal">
                <i class="fa-solid fa-folder-plus"></i>&nbsp; Crear expediente
            </button>
        </form>
    </div>
</main>

</body>
</html>
