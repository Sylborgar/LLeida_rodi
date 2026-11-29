<?php
/**
 * camara_ruedas.php - Pantalla de cámara para las fotos de las ruedas
 * 4 ruedas (FL, FR, RL, RR) x 4 roles (rueda, medida, dot, estado).
 * Requiere HTTPS: getUserMedia no funciona sobre HTTP.
 */
session_start();

if (empty($_SESSION['tecnico_id'])) {
    header('Location: login.php');
    exit;
}

require __DIR__ . '/conexion.php';

if (empty($_SESSION['csrf'])) {
    $_SESSION['csrf'] = bin2hex(random_bytes(32));
}

$id = (int)($_GET['exp'] ?? 0);

$exp = null;
if ($id > 0) {
    $conn = conectar();
    if (!is_null($conn)) {
        $stmt = $conn->prepare('SELECT id, matricula_coche FROM expediente WHERE id = ?');
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $exp = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        $conn->close();
    }
}

if (!$exp) {
    header('Location: panel.php');
    exit;
}

// Id de sesión de captura: el código del expediente (captura = id del expediente)
$captura = 'EXP-' . sprintf('%04d', $exp['id']);

// Posición preseleccionada si llega por URL (?pos=FL)
$posInicial = strtoupper(trim($_GET['pos'] ?? ''));
if (!in_array($posInicial, ['FL', 'FR', 'RL', 'RR'], true)) {
    $posInicial = '';
}

// Fotos de ruedas ya registradas en MySQL (para continuar la sesión)
$fotosPrevias = [];
$conn = conectar();
if (!is_null($conn)) {
    $stmt = $conn->prepare('SELECT posicion, rol FROM foto_rueda WHERE id_expediente = ? AND ok = 1');
    $stmt->bind_param('i', $id);
    $stmt->execute();
    $res = $stmt->get_result();
    while ($fila = $res->fetch_assoc()) {
        $fotosPrevias[$fila['posicion']][] = $fila['rol'];
    }
    $stmt->close();
    $conn->close();
}
?>
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <meta name="theme-color" content="#000000">
    <title>Cámara de ruedas | Rodi Motor Services</title>
    <link rel="icon" type="image/png" href="assets/img/logo_rodi.png">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css">
    <link href="https://fonts.googleapis.com/css2?family=Fira+Sans+Condensed:wght@400;600;700&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="assets/css/estilo.css?v=7">
    <link rel="stylesheet" href="assets/css/camara.css?v=7">
</head>
<body class="camara">

<!-- Vídeo + máscara a pantalla completa -->
<div class="escena" id="escena">
    <video id="video" autoplay playsinline muted></video>
    <canvas id="mascara"></canvas>
</div>

<!-- Barra superior: progreso -->
<div class="barra-superior">
    <div class="fila1">
        <a href="expediente.php?id=<?= $id ?>" class="camara-volver" id="btnVolver" aria-label="Volver">
            <i class="fa-solid fa-arrow-left"></i>
        </a>
        <div class="camara-titulo">
            <span id="tituloPosicion">FL · rueda</span>
            <small id="tituloExpediente">EXP · <?= htmlspecialchars($exp['matricula_coche']) ?> · <?= htmlspecialchars($captura) ?></small>
        </div>
        <button type="button" class="btn-linterna" id="btnSelector" aria-label="Elegir rueda y foto">
            <i class="fa-solid fa-list-check"></i>
        </button>
        <button type="button" class="btn-linterna" id="btnLinterna" aria-label="Linterna" hidden>
            <i class="fa-solid fa-bolt"></i>
        </button>
    </div>
    <div class="puntos" id="puntos"></div>
    <div class="miniaturas" id="miniaturas"></div>
</div>

<!-- Mensaje grande de la API -->
<div class="barra-mensaje">
    <span class="mensaje-texto" id="mensaje">Preparando cámara…</span>
</div>

<!-- Controles inferiores -->
<div class="barra-inferior">
    <button type="button" class="btn-capturar-igualmente" id="btnForzar" title="Sube la foto aunque la guía no esté verde">
        <i class="fa-solid fa-camera"></i> Capturar igualmente
    </button>
</div>

<!-- Overlay de VALIDACIÓN: el recepcionista acepta o repite la foto -->
<div class="overlay-revision" id="overlayRevision">
    <img id="fotoRevision" alt="Foto capturada">
    <p class="revision-titulo">¿La foto es correcta?</p>
    <div class="revision-acciones">
        <button type="button" class="boton-secundario" id="btnRepetirFoto">
            <i class="fa-solid fa-rotate-right"></i> Repetir
        </button>
        <button type="button" class="boton-principal" id="btnAceptarFoto">
            <i class="fa-solid fa-check"></i> Aceptar foto
        </button>
    </div>
</div>

<!-- Overlay SELECTOR: elegir rueda, foto y orden -->
<div class="overlay-selector" id="overlaySelector">
    <img src="assets/img/logo_rodi.png" alt="Rodi Motor Services" class="logo-img-mini">
    <p class="selector-titulo">1 · Elige la rueda</p>
    <div class="selector-chips" id="selRuedas"></div>
    <p class="selector-titulo">2 · Elige la foto</p>
    <div class="selector-chips" id="selFotos"></div>
    <p class="selector-estado" id="selEstado"></p>
    <div class="selector-acciones">
        <button type="button" class="boton-eliminar" id="btnEliminarSlot" hidden>
            <i class="fa-solid fa-trash"></i> Eliminar esta foto
        </button>
        <button type="button" class="boton-principal" id="btnHacerFoto">
            <i class="fa-solid fa-camera"></i> Hacer foto
        </button>
        <button type="button" class="boton-secundario" id="btnTerminarSel" hidden>
            <i class="fa-solid fa-check"></i> Terminar
        </button>
        <a href="expediente.php?id=<?= $id ?>" class="boton-secundario enlace-secundario">
            <i class="fa-solid fa-arrow-left"></i> Volver al expediente
        </a>
    </div>
</div>

<!-- Overlay de subida -->
<div class="overlay-comprobando" id="overlayComprobando">
    <div class="comprobando-caja">
        <div class="spinner"></div>
        <p class="comprobando-texto">Subiendo foto…</p>
    </div>
</div>

<!-- Marca de éxito -->
<div class="check-marcador" id="checkMarcador">
    <div class="circulo-check"><i class="fa-solid fa-check"></i></div>
</div>

<!-- Pantallas de estado (permiso denegado / fin / error fatal) -->
<div class="pantalla-estado" id="pantallaEstado" hidden>
    <img src="assets/img/logo_rodi.png" alt="Rodi Motor Services" class="logo-img-mini">
    <div class="estado-icono"><i class="fa-solid fa-video" id="estadoIcono"></i></div>
    <h2 id="estadoTitulo">Cámara</h2>
    <p id="estadoTexto"></p>
    <div class="estado-acciones" id="estadoAcciones"></div>
</div>

<script>
    // Configuración inyectada por PHP
    const EXP_ID   = <?= (int)$id ?>;
    const CAPTURA  = "<?= htmlspecialchars($captura) ?>";
    const POS_INICIAL = "<?= htmlspecialchars($posInicial) ?>";
    const CSRF     = "<?= htmlspecialchars($_SESSION['csrf']) ?>";
    const POSICIONES = ["FL", "FR", "RL", "RR"];
    const FOTOS_PREVIAS = <?= json_encode($fotosPrevias ?: new stdClass()) ?>;
    const ETIQUETAS_POSICION = { FL: "Delantera izquierda", FR: "Delantera derecha", RL: "Trasera izquierda", RR: "Trasera derecha" };
    const CONSEJOS = {
        rueda:  "Encuadra la rueda entera dentro del círculo",
        medida: "Gira el móvil para que el texto quede horizontal dentro del rectángulo",
        dot:    "Busca el óvalo que empieza por DOT",
        estado: "Encuadra los surcos de la banda de rodadura"
    };
    const COLORES = { rojo: "#e53935", amarillo: "#fbc02d", verde: "#43a047" };
</script>
<script src="assets/js/camara_ruedas.js?v=8"></script>

</body>
</html>
