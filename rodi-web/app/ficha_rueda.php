<?php
/**
 * ficha_rueda.php - Ficha de una rueda dentro del expediente.
 * Semáforo por campo (nivel de la API), corrección comparando con
 * la foto y CONFIRMACIÓN obligatoria del técnico.
 * Al confirmar, llama a guardar_lectura.php (backend) que verifica
 * server-side y guarda en MySQL (Informacion + Informe).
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

$exp = (int)($_GET['exp'] ?? 0);
$pos = strtoupper(trim($_GET['pos'] ?? ''));

if ($exp <= 0 || !in_array($pos, ['FL', 'FR', 'RL', 'RR'], true)) {
    header('Location: panel.php');
    exit;
}

// Datos del expediente + captura (id del expediente es la captura de la API)
$expDatos = null;
$conn = conectar();
if (!is_null($conn)) {
    $stmt = $conn->prepare('SELECT id, nombre_cliente, matricula_coche FROM expediente WHERE id = ?');
    $stmt->bind_param('i', $exp);
    $stmt->execute();
    $expDatos = $stmt->get_result()->fetch_assoc();
    $stmt->close();
    $conn->close();
}
if (!$expDatos) {
    header('Location: panel.php');
    exit;
}

$captura = 'EXP-' . sprintf('%04d', $expDatos['id']);
$etiquetaPos = ['FL' => 'Delantera izquierda', 'FR' => 'Delantera derecha', 'RL' => 'Trasera izquierda', 'RR' => 'Trasera derecha'][$pos];

// Correcciones manuales guardadas (prioridad sobre la lectura IA)
$overrides = [];
$conn = conectar();
if (!is_null($conn)) {
    $stmt = $conn->prepare('SELECT campo, valor FROM lectura_manual WHERE id_expediente = ? AND posicion = ?');
    $stmt->bind_param('is', $exp, $pos);
    $stmt->execute();
    $res = $stmt->get_result();
    while ($fila = $res->fetch_assoc()) {
        $overrides[$fila['campo']] = $fila['valor'];
    }
    $stmt->close();
    $conn->close();
}
?>
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="theme-color" content="#404140">
    <title>Rueda <?= $pos ?> | Rodi Motor Services</title>
    <link rel="icon" type="image/png" href="assets/img/logo_rodi.png">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Fira+Sans+Condensed:wght@400;600;700&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css">
    <link rel="stylesheet" href="assets/css/estilo.css?v=7">
    <style>
        .ficha-caja {
            background: var(--superficie);
            border: 1px solid var(--borde);
            border-radius: var(--radio);
            padding: 18px 16px;
        }
        .badge-revisar {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: rgba(246, 208, 0, 0.15);
            color: var(--amarillo);
            border: 1px solid rgba(246, 208, 0, 0.45);
            font-size: 0.75rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.1em;
            padding: 4px 12px;
            border-radius: 999px;
        }
        .badge-confirmada {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: rgba(48, 164, 108, 0.16);
            color: #6ccb9e;
            border: 1px solid rgba(48, 164, 108, 0.5);
            font-size: 0.75rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.1em;
            padding: 4px 12px;
            border-radius: 999px;
        }
        .campo-lectura {
            margin-bottom: 16px;
        }
        .campo-lectura .cl-cabecera {
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 6px;
        }
        .campo-lectura label {
            font-size: 0.8rem;
            font-weight: 600;
            color: var(--texto-apagado);
            text-transform: uppercase;
            letter-spacing: 0.1em;
        }
        .campo-lectura .cl-icono {
            font-size: 0.9rem;
        }
        .campo-lectura .cl-input {
            position: relative;
        }
        .campo-lectura input {
            width: 100%;
            height: 50px;
            background: var(--negro-elevado, #1f1f1f);
            border: 2px solid var(--borde);
            border-radius: 8px;
            color: var(--blanco);
            font-family: inherit;
            font-size: 1.05rem;
            font-weight: 600;
            padding: 0 42px 0 14px;
            outline: none;
        }
        .campo-lectura input:focus {
            border-color: var(--amarillo);
        }
        .campo-lectura .cl-ver-foto {
            position: absolute;
            right: 6px;
            top: 50%;
            transform: translateY(-50%);
            width: 38px;
            height: 38px;
            border: none;
            border-radius: 8px;
            background: rgba(255, 255, 255, 0.06);
            color: var(--texto-suave);
            cursor: pointer;
            font-size: 0.9rem;
        }
        .campo-lectura .cl-extra {
            font-size: 0.78rem;
            color: var(--texto-apagado);
            margin-top: 4px;
        }
        .campo-lectura .cl-motivo {
            font-size: 0.8rem;
            color: var(--texto-suave);
            margin-top: 4px;
            display: flex;
            align-items: flex-start;
            gap: 6px;
        }
        .cl-alerta-anios {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: rgba(255, 140, 0, 0.15);
            color: #ffb35c;
            border: 1px solid rgba(255, 140, 0, 0.5);
            border-radius: 6px;
            padding: 3px 8px;
            font-size: 0.75rem;
            font-weight: 600;
            margin-top: 4px;
        }
        .cl-alerta-medida {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: rgba(255, 140, 0, 0.15);
            color: #ffb35c;
            border: 1px solid rgba(255, 140, 0, 0.5);
            border-radius: 6px;
            padding: 3px 8px;
            font-size: 0.75rem;
            font-weight: 600;
            margin-top: 4px;
        }
        .overlay-foto {
            position: fixed;
            inset: 0;
            z-index: 50;
            background: rgba(0, 0, 0, 0.92);
            display: none;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            gap: 14px;
            padding: 16px;
        }
        .overlay-foto.activa {
            display: flex;
        }
        .overlay-foto img {
            max-width: 96%;
            max-height: 70vh;
            object-fit: contain;
            border-radius: 8px;
        }
        .overlay-foto p {
            color: var(--texto-suave);
            font-size: 0.95rem;
            text-align: center;
        }
        .estado-caja {
            background: var(--superficie);
            border: 1px solid var(--borde);
            border-radius: var(--radio);
            padding: 36px 20px;
            text-align: center;
            color: var(--texto-suave);
            font-size: 0.95rem;
            line-height: 1.6;
        }
    </style>
</head>
<body>

<header class="cabecera">
    <img src="assets/img/logo_rodi.png" alt="Rodi Motor Services" class="logo-img-mini">
    <div class="cabecera-datos">
        <span class="cabecera-usuario">
            <i class="fa-solid fa-user"></i> <?= htmlspecialchars($_SESSION['tecnico_usuario']) ?>
        </span>
        <a href="expediente.php?id=<?= $exp ?>" class="boton-salir">
            <i class="fa-solid fa-arrow-left"></i> Volver
        </a>
    </div>
</header>

<main class="panel-contenedor">
    <div class="exp-cabecera">
        <h1 class="exp-codigo"><i class="fa-solid fa-life-ring"></i> Rueda <?= $pos ?></h1>
        <span class="badge-estado abierto" id="badgeEstado"><?= $etiquetaPos ?></span>
    </div>
    <p class="panel-sub">Expediente <?= htmlspecialchars($captura) ?> · <?= htmlspecialchars($expDatos['nombre_cliente']) ?></p>

    <div id="estadoFicha">
        <div class="estado-caja">
            <div class="spinner" style="margin: 0 auto 14px;"></div>
            Leyendo neumático con IA…<br>
            <small> Puede tardar hasta 30 segundos.</small>
        </div>
    </div>

    <div class="ficha-caja" id="tarjetaLectura" hidden>
        <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:16px;">
            <span class="badge-revisar" id="badgeRevisar" hidden>
                <i class="fa-solid fa-triangle-exclamation"></i> Revisar
            </span>
            <span class="badge-confirmada" id="badgeConfirmada" hidden>
                <i class="fa-solid fa-check"></i> Confirmada
            </span>
        </div>

        <form id="formLectura" autocomplete="off" onsubmit="return false;">
            <?php foreach ([['marca', 'Marca'], ['modelo', 'Modelo'], ['medida', 'Medida'], ['indice_carga', 'Índice de carga'], ['velocidad', 'Velocidad'], ['dot', 'DOT']] as [$k, $label]): ?>
            <div class="campo-lectura" data-campo="<?= $k ?>">
                <div class="cl-cabecera">
                    <label for="f_<?= $k ?>"><?= $label ?></label>
                    <i class="cl-icono fa-solid fa-circle-question" id="icono_<?= $k ?>" title=""></i>
                </div>
                <div class="cl-input">
                    <input type="text" id="f_<?= $k ?>" name="<?= $k ?>" placeholder="—">
                    <button type="button" class="cl-ver-foto" data-foto="" id="foto_<?= $k ?>"
                            title="Comparar con la foto" hidden>
                        <i class="fa-solid fa-image"></i>
                    </button>
                </div>
                <div class="cl-extra" id="extra_<?= $k ?>"></div>
                <div class="cl-motivo" id="motivo_<?= $k ?>" hidden>
                    <i class="fa-solid fa-circle-info"></i><span></span>
                </div>
            </div>
            <?php endforeach; ?>

            <div id="avisosExtra"></div>

            <button type="button" class="boton-principal" id="btnConfirmar" style="margin-top:10px;">
                <i class="fa-solid fa-floppy-disk"></i>&nbsp; Guardar cambios
            </button>
            <p style="color:var(--texto-apagado); font-size:0.78rem; margin-top:10px; text-align:center;">
                Toca un campo para comparar su valor con la foto de origen.
            </p>
        </form>
    </div>
</main>

<!-- Overlay para comparar con la foto -->
<div class="overlay-foto" id="overlayFoto">
    <img id="imgFoto" alt="Foto de la rueda">
    <p id="overlayFotoTexto">Toca fuera de la imagen para cerrar. Pellizca para hacer zoom.</p>
    <button type="button" class="boton-secundario" id="btnCerrarFoto" style="min-width:180px;">
        <i class="fa-solid fa-xmark"></i> Cerrar
    </button>
</div>

<script>
    const EXP_ID   = <?= $exp ?>;
    const CAPTURA  = "<?= htmlspecialchars($captura) ?>";
    const POS      = "<?= $pos ?>";
    const OVERRIDES = <?= json_encode($overrides ?: new stdClass()) ?>;
    const CSRF     = "<?= htmlspecialchars($_SESSION['csrf']) ?>";
    const API      = "/api";
    const COLORES  = { alta: "#43a047", media: "#fbc02d", baja: "#e53935" };
    const ICONOS   = { alta: "fa-solid fa-circle-check", media: "fa-solid fa-triangle-exclamation", baja: "fa-solid fa-circle-xmark" };
    const CAMPOS   = ["marca", "modelo", "medida", "indice_carga", "velocidad", "dot"];
    const POSICIONES = ["FL", "FR", "RL", "RR"];
</script>
<script src="assets/js/ficha_rueda.js?v=7"></script>

</body>
</html>
