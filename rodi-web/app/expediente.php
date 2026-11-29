<?php
/**
 * expediente.php - Página independiente de cada expediente
 * Apartados: fotos de las RUEDAS, fotos del COCHE ENTERO
 * y zona de INFORME (generar / visualizar / descargar).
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

// Llamada GET a la API (server-side, sin cookie de Apache)
function api_leer(string $url, ?int &$codigo = null) {
    $ctx = stream_context_create(['http' => ['timeout' => 60, 'ignore_errors' => true]]);
    $res = @file_get_contents($url, false, $ctx);
    $codigo = 0;
    foreach ($http_response_header ?? [] as $h) {
        if (preg_match('#^HTTP/\S+\s+(\d{3})#', $h, $m)) $codigo = (int)$m[1];
    }
    return $res === false ? null : json_decode($res, true);
}

// Fila del desglose estilo "código del neumático": [badge | etiqueta + explicación]
// El semáforo (nivel de la API) colorea el badge y el icono; nunca se recalcula.
// Cada fila lleva lápiz para EDITAR el valor a mano (guardar/cancelar).
function fila_lectura_html(?string $badgeVal, string $etiqueta, string $explicacion, string $nivel, bool $alerta = false, string $pos = '', string $campo = '', string $componente = ''): string {
    $n = in_array($nivel, ['alta', 'media', 'baja'], true) ? $nivel : 'baja';
    $bg = ['alta' => '#c8e6c9', 'media' => '#fff59d', 'baja' => '#ffcdd2'][$n];
    $fg = ['alta' => '#1b5e20', 'media' => '#7a6100', 'baja' => '#8b1a1a'][$n];
    $sem  = ['alta' => '#43a047', 'media' => '#fbc02d', 'baja' => '#e53935'][$n];
    $icono = ['alta' => 'fa-circle-check', 'media' => 'fa-triangle-exclamation', 'baja' => 'fa-circle-xmark'][$n];
    $sin = ($badgeVal === null || $badgeVal === '');
    $valor = $sin ? '—' : htmlspecialchars($badgeVal);
    $h = '<div class="lectura-fila' . ($alerta ? ' lectura-alerta' : '') . '" data-pos="' . htmlspecialchars($pos) . '" data-campo="' . htmlspecialchars($campo) . '"' . ($componente !== '' ? ' data-componente="' . htmlspecialchars($componente) . '"' : '') . '>';
    $h .= '<span class="lectura-badge" style="background:' . $bg . '; color:' . $fg . ';">' . $valor . '</span>';
    $h .= '<div class="lectura-dato">';
    $h .= '<p class="lectura-etiqueta"><i class="fa-solid ' . $icono . '" style="color:' . $sem . '"></i> ' . htmlspecialchars($etiqueta) . '</p>';
    if ($sin) {
        $h .= '<p class="lectura-exp" style="color:#e53935">No se ha podido leer: escríbelo a mano con el lápiz</p>';
    } elseif ($explicacion !== '') {
        $h .= '<p class="lectura-exp">' . htmlspecialchars($explicacion) . '</p>';
    }
    $h .= '</div>';
    $h .= '<span class="lectura-editar">';
    $h .= '<button type="button" class="btn-mini btn-lapiz" title="Editar a mano"><i class="fa-solid fa-pen"></i></button>';
    $h .= '<button type="button" class="btn-mini btn-guardar" hidden title="Guardar"><i class="fa-solid fa-check"></i></button>';
    $h .= '<button type="button" class="btn-mini btn-cancelar" hidden title="Cancelar"><i class="fa-solid fa-xmark"></i></button>';
    $h .= '</span>';
    $h .= '</div>';
    return $h;
}

$id = (int)($_GET['id'] ?? 0);
$nuevo = isset($_GET['nuevo']);
$fotosEliminadas = isset($_GET['fotos_eliminadas']);

$exp = null;
$numFotosRuedas = 0;
$numFotosCoche = 0;
$numInformes = 0;
$fotosRuedas = [];
$galeria = [];

$conn = conectar();
if (!is_null($conn) && $id > 0) {
    $stmt = $conn->prepare(
        'SELECT e.id, e.nombre_cliente, e.matricula_coche, e.estado, e.creado_en,
                c.nombre, c.apellidos, c.correo, c.modelo_coche
         FROM expediente e
         JOIN clientes c ON e.id_cliente = c.id
         WHERE e.id = ?'
    );
    $stmt->bind_param('i', $id);
    $stmt->execute();
    $exp = $stmt->get_result()->fetch_assoc();
    $stmt->close();

    if ($exp) {
        // Fotos de ruedas aceptadas (tabla foto_rueda): 1 por posición+rol
        $stmt = $conn->prepare('SELECT posicion, rol FROM foto_rueda WHERE id_expediente = ? AND ok = 1');
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $res = $stmt->get_result();
        while ($fila = $res->fetch_assoc()) {
            $fotosRuedas[$fila['posicion'] . '.' . $fila['rol']] = true;
        }
        $stmt->close();
        $numFotosRuedas = count($fotosRuedas);

        // Galería: todas las fotos registradas del expediente (Informacion)
        $stmt = $conn->prepare('SELECT ruta_imagen, etiqueta FROM informacion WHERE id_expediente = ? ORDER BY id');
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $res = $stmt->get_result();
        while ($fila = $res->fetch_assoc()) {
            $galeria[] = $fila;
        }
        $stmt->close();

        // Correcciones manuales del técnico (prioridad sobre la lectura IA)
        $manual = [];
        $stmt = $conn->prepare('SELECT posicion, campo, valor FROM lectura_manual WHERE id_expediente = ?');
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $res = $stmt->get_result();
        while ($fila = $res->fetch_assoc()) {
            $manual[$fila['posicion']][$fila['campo']] = $fila['valor'];
        }
        $stmt->close();

        // Lecturas IA por posición (server-side contra la API)
        $posicionesFotos = array_values(array_unique(array_map(
            function ($k) { return explode('.', $k)[0]; },
            array_keys($fotosRuedas)
        )));
        $etiquetasPos = ['FL' => 'Delantera izquierda', 'FR' => 'Delantera derecha', 'RL' => 'Trasera izquierda', 'RR' => 'Trasera derecha'];
        $capturaExp = 'EXP-' . sprintf('%04d', $id);
        $lecturas = [];
        foreach ($posicionesFotos as $p) {
            $l = api_leer("http://127.0.0.1:8000/capturas/" . rawurlencode($capturaExp) . "/ruedas/{$p}/lectura", $cod);
            if ($cod === 200 && is_array($l) && isset($l['campos'])) {
                $lecturas[$p] = $l;
            } elseif ($cod === 404) {
                // ¿Faltan fotos o es que la lectura aún no se ha lanzado?
                $check = api_leer("http://127.0.0.1:8000/capturas/" . rawurlencode($capturaExp) . "/ruedas/{$p}/check", $codC);
                $faltan = (is_array($check) && isset($check['faltan'])) ? $check['faltan'] : null;
                if (is_array($faltan) && count($faltan) > 0) {
                    $lecturas[$p] = ['estado' => 'incompleto', 'faltan' => $faltan];
                } else {
                    // Todas las fotos están: lanza la lectura en segundo plano
                    $ctxL = stream_context_create(['http' => ['method' => 'POST', 'timeout' => 2, 'ignore_errors' => true]]);
                    @file_get_contents("http://127.0.0.1:8000/capturas/" . rawurlencode($capturaExp) . "/ruedas/{$p}/lectura", false, $ctxL);
                    $lecturas[$p] = ['estado' => 'leyendo'];
                }
            } else {
                $lecturas[$p] = ['estado' => 'error'];
            }
        }

        // Fotos del coche entero (informacion con etiqueta coche%)
        $stmt = $conn->prepare("SELECT COUNT(*) AS total FROM informacion WHERE id_expediente = ? AND etiqueta LIKE 'coche%'");
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $numFotosCoche = (int)$stmt->get_result()->fetch_assoc()['total'];
        $stmt->close();

        // Estado de la carrocería: análisis del vídeo 360° en la API (sesión = código del expediente)
        $dmgStatus = api_leer("http://127.0.0.1:8000/damage/" . rawurlencode($capturaExp) . "/status", $codS);
        $dmgEstado = ($codS === 200 && is_array($dmgStatus)) ? ($dmgStatus['status'] ?? 'none') : 'sin_api';
        $danos = null;
        if ($dmgEstado === 'done') {
            $danos = api_leer("http://127.0.0.1:8000/damage/" . rawurlencode($capturaExp), $codD);
            if ($codD !== 200 || !is_array($danos)) { $danos = null; $dmgEstado = 'error'; }
        }

        $stmt = $conn->prepare('SELECT COUNT(*) AS total FROM informe WHERE id_expediente = ?');
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $numInformes = (int)$stmt->get_result()->fetch_assoc()['total'];
        $stmt->close();
    }
    $conn->close();
}

// Expediente no encontrado
if (!$exp) {
    http_response_code(404);
}

$codigo = $exp ? 'EXP-' . sprintf('%04d', $exp['id']) : '';
?>
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="theme-color" content="#404140">
    <title><?= $exp ? htmlspecialchars($codigo) : 'No encontrado' ?> | Rodi Motor Services</title>
    <link rel="icon" type="image/png" href="assets/img/logo_rodi.png">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Fira+Sans+Condensed:wght@400;600;700&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css">
    <link rel="stylesheet" href="assets/css/estilo.css?v=8">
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

<?php if (!$exp): ?>
<main class="panel-contenedor">
    <div class="vacio">
        <i class="fa-solid fa-triangle-exclamation vacio-icono"></i>
        El expediente solicitado no existe.<br>
        <a href="panel.php" style="color:var(--amarillo)">Volver al panel</a>
    </div>
</main>
</body>
</html>
<?php exit; endif; ?>

<main class="panel-contenedor">
    <?php if ($nuevo): ?>
        <div class="mensaje-ok"><i class="fa-solid fa-circle-check"></i> Expediente creado correctamente</div>
    <?php endif; ?>
    <?php if ($fotosEliminadas): ?>
        <div class="mensaje-ok"><i class="fa-solid fa-circle-check"></i> Fotos de las ruedas eliminadas. Puedes repetir la sesión.</div>
    <?php endif; ?>

    <div class="exp-cabecera">
        <h1 class="exp-codigo"><i class="fa-solid fa-folder-open"></i> <?= htmlspecialchars($codigo) ?></h1>
        <span class="badge-estado <?= htmlspecialchars($exp['estado']) ?>"><?= htmlspecialchars($exp['estado']) ?></span>
    </div>
    <p class="panel-sub">Dado de alta el <?= htmlspecialchars($exp['creado_en']) ?></p>

    <!-- Datos del cliente y vehículo -->
    <h2 class="seccion-titulo">Cliente y vehículo</h2>
    <div class="detalle-grid">
        <div class="tarjeta detalle-caja">
            <p class="detalle-titulo"><i class="fa-solid fa-user"></i> Cliente</p>
            <p class="fila-dato"><span>Nombre</span><?= htmlspecialchars($exp['nombre'] . ' ' . $exp['apellidos']) ?></p>
            <p class="fila-dato"><span>Correo</span><?= htmlspecialchars($exp['correo']) ?></p>
        </div>
        <div class="tarjeta detalle-caja">
            <p class="detalle-titulo"><i class="fa-solid fa-car"></i> Vehículo</p>
            <p class="fila-dato"><span>Modelo</span><?= htmlspecialchars($exp['modelo_coche']) ?></p>
            <p class="fila-dato"><span>Matrícula</span><span class="chip-matricula"><?= htmlspecialchars($exp['matricula_coche']) ?></span></p>
        </div>
    </div>

    <!-- ================== FOTOS: RUEDAS ================== -->
    <h2 class="seccion-titulo">Fotos de las ruedas (<?= $numFotosRuedas ?>)</h2>
    <?php if ($numFotosRuedas === 0): ?>
        <div class="vacio">
            <i class="fa-solid fa-life-ring vacio-icono"></i>
            Aún no hay fotos de las ruedas.<br>
            Abre la cámara y haz las fotos (mínimo 4 por rueda).
        </div>
    <?php else: ?>
        <?php
        // Agrupar fotos por posición: solo mostramos ruedas con fotos
        $porRueda = [];
        foreach ($fotosRuedas as $k => $v) {
            $partes = explode('.', $k);
            $porRueda[$partes[0]][$partes[1]] = true;
        }
        $posicionesConFotos = array_filter(['FL', 'FR', 'RL', 'RR'], function ($p) use ($porRueda) {
            return isset($porRueda[$p]);
        });
        ?>
        <div class="ruedas-grid">
            <?php foreach ($posicionesConFotos as $pos):
                $hechasPos = 0;
                foreach (['rueda', 'medida', 'dot', 'estado'] as $rol) {
                    if (isset($porRueda[$pos][$rol])) $hechasPos++;
                } ?>
                <div class="rueda-fila">
                    <p class="rueda-nombre"><?= $pos ?> <small><?= $hechasPos ?>/4</small></p>
                    <div class="rol-chips">
                        <?php foreach (['rueda', 'medida', 'dot', 'estado'] as $rol): ?>
                            <span class="rol-chip <?= isset($porRueda[$pos][$rol]) ? 'hecho' : 'pendiente' ?>">
                                <?php if (isset($porRueda[$pos][$rol])): ?><i class="fa-solid fa-check"></i><?php endif; ?>
                                <?= $rol ?>
                            </span>
                        <?php endforeach; ?>
                    </div>
                </div>
            <?php endforeach; ?>
        </div>
    <?php endif; ?>
    <div class="foto-acciones">
        <a href="camara_ruedas.php?exp=<?= (int)$exp['id'] ?>" class="boton-secundario enlace-secundario">
            <i class="fa-solid fa-camera"></i> Abrir cámara de ruedas
        </a>
        <?php if ($numFotosRuedas > 0): ?>
        <form method="post" action="eliminar_fotos_ruedas.php"
              onsubmit="return confirm('¿Eliminar TODAS las fotos de ruedas (<?= $numFotosRuedas ?>)? Tendrás que hacerlas de nuevo.');">
            <input type="hidden" name="csrf" value="<?= htmlspecialchars($_SESSION['csrf']) ?>">
            <input type="hidden" name="id" value="<?= (int)$exp['id'] ?>">
            <button type="submit" class="boton-eliminar">
                <i class="fa-solid fa-trash"></i> Eliminar todas
            </button>
        </form>
        <?php endif; ?>
    </div>

    <!-- ================== CARROCERÍA: VÍDEO 360° + MODELO 3D ================== -->
    <?php
    $dmgUrl = '/api/damage/results/' . rawurlencode($capturaExp) . '/';
    $nivelConf = function (float $c): string { return $c >= 0.75 ? 'alta' : ($c >= 0.5 ? 'media' : 'baja'); };
    $mmss = function ($t): string { $t = (int)$t; return intdiv($t, 60) . ':' . sprintf('%02d', $t % 60); };
    ?>
    <h2 class="seccion-titulo">Estado de la carrocería (vídeo 360°)</h2>
    <div class="tarjeta carroceria" id="carroceria" data-estado="<?= htmlspecialchars($dmgEstado) ?>">
        <?php if ($dmgEstado === 'done' && $danos): $lista = $danos['damages'] ?? []; ?>
            <p class="lectura-cabecera">
                <strong><i class="fa-solid fa-car-burst" style="color:var(--amarillo)"></i>
                    <?= count($lista) ?> <?= count($lista) === 1 ? 'daño detectado' : 'daños detectados' ?></strong>
                <span class="carroceria-meta">vídeo <?= htmlspecialchars($danos['video'] ?? '') ?></span>
            </p>
            <iframe class="carroceria-3d" id="visor3d" title="Modelo 3D del coche con los daños"
                    src="/api/damage/viewer/?session=<?= rawurlencode($capturaExp) ?>&embed=1&lang=es" loading="lazy"></iframe>
            <?php if (empty($lista)): ?>
                <p class="carroceria-vacio"><i class="fa-solid fa-circle-check" style="color:var(--verde-ok)"></i>
                    No se han detectado daños con suficiente confianza. Revisa el coche a simple vista antes de firmar.</p>
            <?php else: ?>
                <ol class="danos-lista">
                    <?php foreach ($lista as $d): $n = $nivelConf((float)$d['confidence']); ?>
                    <li class="dano-fila" data-id="<?= (int)$d['id'] ?>" tabindex="0">
                        <span class="dano-num" style="background:<?= htmlspecialchars($d['color'] ?? '#e5484d') ?>"><?= (int)$d['id'] ?></span>
                        <img class="dano-foto" src="<?= htmlspecialchars($dmgUrl . ($d['zoom_frame'] ?? $d['best_frame'])) ?>" alt="" loading="lazy">
                        <span class="dano-texto">
                            <strong><?= htmlspecialchars($d['label_es'] ?? $d['label_ca']) ?></strong>
                            · <?= htmlspecialchars($d['part_es'] ?? $d['part_ca']) ?>
                            <small>en el vídeo <?= $mmss($d['time_s'][0] ?? 0) ?> · <?= (int)$d['n_frames'] ?> fotogramas</small>
                        </span>
                        <span class="dano-conf <?= $n ?>"><?= round($d['confidence'] * 100) ?>%</span>
                    </li>
                    <?php endforeach; ?>
                </ol>
            <?php endif; ?>
            <?php foreach ($danos['warnings'] ?? [] as $w): ?>
                <p class="carroceria-aviso"><i class="fa-solid fa-triangle-exclamation"></i> <?= htmlspecialchars($w) ?></p>
            <?php endforeach; ?>
        <?php elseif ($dmgEstado === 'processing'): ?>
            <p class="carroceria-progreso"><span class="spinner-mini"></span>
                Analizando el vídeo… <strong id="dmgPct"><?= round(($dmgStatus['progress'] ?? 0) * 100) ?>%</strong></p>
            <div class="barra"><div id="dmgBarra" style="width:<?= round(($dmgStatus['progress'] ?? 0) * 100) ?>%"></div></div>
            <p class="carroceria-meta">Tarda 1-3 minutos. Esta página se actualizará sola.</p>
        <?php elseif ($dmgEstado === 'sin_api'): ?>
            <p class="carroceria-vacio"><i class="fa-solid fa-plug-circle-xmark" style="color:var(--rojo-error)"></i>
                Sin conexión con el servicio de análisis.</p>
        <?php else: ?>
            <?php if ($dmgEstado === 'error'): ?>
                <p class="carroceria-aviso"><i class="fa-solid fa-triangle-exclamation"></i>
                    No se pudo analizar el último vídeo<?= !empty($dmgStatus['error']) ? ': ' . htmlspecialchars($dmgStatus['error']) : '' ?>. Prueba con otro.</p>
            <?php endif; ?>
            <div class="carroceria-guia">
                <i class="fa-solid fa-person-walking-arrow-loop-left vacio-icono"></i>
                <p>Graba <strong>una vuelta completa</strong> al coche, sin cortes (30-60 s).<br>
                   A 1-2 m, a la altura de la cintura y despacio. La IA marca golpes, rayadas y grietas en el modelo 3D.</p>
            </div>
        <?php endif; ?>
        <p id="dmgMsg" class="carroceria-meta" hidden></p>
        <?php if ($dmgEstado !== 'processing' && $dmgEstado !== 'sin_api'): ?>
        <div class="foto-acciones">
            <label class="<?= $dmgEstado === 'done' ? 'boton-secundario' : 'boton-principal' ?> boton-video">
                <i class="fa-solid fa-video"></i> <?= $dmgEstado === 'done' ? 'Repetir vídeo 360°' : 'Grabar / subir vídeo 360°' ?>
                <input type="file" id="video360" accept="video/*" capture="environment" hidden>
            </label>
        </div>
        <?php endif; ?>
    </div>

    <script>
    // ---------- Vídeo 360°: subir, seguir el análisis y enlazar la lista con el visor 3D ----------
    (function () {
        const SES = <?= json_encode($capturaExp) ?>;
        const caja = document.getElementById("carroceria");
        const msg = document.getElementById("dmgMsg");
        const MAX_MB = 500;

        async function seguir() {   // consulta el estado hasta que acabe y recarga
            for (;;) {
                await new Promise(ok => setTimeout(ok, 3000));
                let st;
                try { st = await (await fetch("/api/damage/" + encodeURIComponent(SES) + "/status")).json(); }
                catch (e) { continue; }
                const pct = Math.round((st.progress || 0) * 100);
                const p = document.getElementById("dmgPct"), b = document.getElementById("dmgBarra");
                if (p) p.textContent = pct + "%";
                if (b) b.style.width = pct + "%";
                if (msg && !p) { msg.hidden = false; msg.textContent = "Analizando el vídeo… " + pct + "%"; }
                if (st.status !== "processing") { location.reload(); return; }
            }
        }

        const input = document.getElementById("video360");
        if (input) input.addEventListener("change", async function () {
            const f = input.files[0];
            if (!f) return;
            if (f.size > MAX_MB * 1024 * 1024) { alert("El vídeo pesa más de " + MAX_MB + " MB. Grábalo más corto (30-60 s)."); return; }
            const etiqueta = input.closest("label");
            etiqueta.classList.add("cargando");
            msg.hidden = false;
            msg.textContent = "Subiendo vídeo (" + Math.round(f.size / 1048576) + " MB)…";
            const fd = new FormData();
            fd.append("video", f);
            fd.append("session", SES);
            try {
                const r = await fetch("/api/damage/analyze", { method: "POST", body: fd });
                if (!r.ok) {
                    const b = await r.json().catch(() => ({}));
                    throw new Error(b.detail || (r.status === 413 ? "vídeo demasiado grande" : "HTTP " + r.status));
                }
                msg.textContent = "Vídeo subido. Analizando…";
                seguir();
            } catch (e) {
                msg.textContent = "Error: " + e.message;
                etiqueta.classList.remove("cargando");
                input.value = "";
            }
        });

        if (caja.dataset.estado === "processing") seguir();

        // Lista <-> visor 3D
        const visor = document.getElementById("visor3d");
        document.querySelectorAll(".dano-fila").forEach(function (li) {
            function elegir() {
                visor.contentWindow.postMessage({ type: "rodi-damage-select", id: Number(li.dataset.id) }, location.origin);
                visor.scrollIntoView({ behavior: "smooth", block: "center" });
            }
            li.addEventListener("click", elegir);
            li.addEventListener("keydown", function (e) { if (e.key === "Enter") elegir(); });
        });
        window.addEventListener("message", function (e) {
            if (e.origin !== location.origin || !e.data || e.data.type !== "rodi-damage-select") return;
            document.querySelectorAll(".dano-fila").forEach(function (li) {
                li.classList.toggle("sel", Number(li.dataset.id) === e.data.id);
            });
        });
    })();
    </script>

    <?php if (!empty($galeria)): ?>
    <!-- ================== FOTOS REGISTRADAS ================== -->
    <h2 class="seccion-titulo">Fotos del expediente (<?= count($galeria) ?>)</h2>
        <div class="galeria-fotos">
            <?php foreach ($galeria as $g):
                $urlFoto = '/fotos-api/' . preg_replace('#^data/wheels/info/#', '', $g['ruta_imagen']);
                $partes = explode('_', $g['etiqueta']); ?>
                <a class="galeria-item" href="<?= htmlspecialchars($urlFoto) ?>" target="_blank" rel="noopener">
                    <img src="<?= htmlspecialchars($urlFoto) ?>" alt="<?= htmlspecialchars($g['etiqueta']) ?>" loading="lazy">
                    <span><?= htmlspecialchars($partes[0] ?? '') ?> · <?= htmlspecialchars($partes[1] ?? '') ?></span>
                </a>
            <?php endforeach; ?>
        </div>
    <?php endif; ?>

    <!-- ================== ANÁLISIS DE LOS NEUMÁTICOS ================== -->
    <h2 class="seccion-titulo">Análisis de los neumáticos</h2>
    <?php if (empty($posicionesFotos)): ?>
        <div class="vacio">
            <i class="fa-solid fa-robot vacio-icono"></i>
            Las lecturas con IA aparecerán aquí cuando subas las fotos de las ruedas.
        </div>
    <?php else: ?>
        <?php foreach ($posicionesFotos as $p): $l = $lecturas[$p] ?? null; ?>
        <div class="tarjeta ficha-lectura" data-pos="<?= $p ?>" data-estado="<?= htmlspecialchars($l['estado'] ?? '') ?>">
            <p class="lectura-cabecera">
                <strong><i class="fa-solid fa-life-ring" style="color:var(--amarillo)"></i> Rueda <?= $p ?>
                    <small style="color:var(--texto-apagado); font-weight:400"><?= $etiquetasPos[$p] ?></small></strong>
                <?php if (($l['estado'] ?? '') === 'leyendo'): ?>
                    <span class="badge-estado abierto"><span class="spinner-mini"></span> Leyendo…</span>
                <?php elseif (($l['estado'] ?? '') === 'incompleto'): ?>
                    <span class="badge-estado abierto">Faltan fotos</span>
                <?php elseif (($l['estado'] ?? '') === 'error'): ?>
                    <span class="badge-estado abierto">Sin lectura</span>
                <?php elseif (($l['confirmado'] ?? false) === true): ?>
                    <span class="badge-estado completado">Confirmada</span>
                <?php elseif (($l['needs_review'] ?? false) === true): ?>
                    <span class="badge-revisar"><i class="fa-solid fa-triangle-exclamation"></i> Revisar</span>
                <?php else: ?>
                    <span class="badge-estado completado">Leída OK</span>
                <?php endif; ?>
            </p>

            <?php if (($l['estado'] ?? '') === 'leyendo'): ?>
                <p style="color:var(--texto-apagado); font-size:.85rem;">
                    <span class="spinner-mini"></span> La IA está leyendo el flanco del neumático.
                    Esta página se actualizará sola en cuanto esté lista.
                </p>
            <?php elseif (($l['estado'] ?? '') === 'incompleto'): ?>
                <p style="color:var(--texto-apagado); font-size:.85rem;">
                    Faltan fotos de esta rueda: <strong style="color:#fff"><?= htmlspecialchars(implode(', ', $l['faltan'] ?? [])) ?></strong>.
                    <a href="camara_ruedas.php?exp=<?= (int)$exp['id'] ?>&pos=<?= $p ?>" style="color:var(--amarillo)">Abrir cámara</a> para completarlas.
                </p>
            <?php elseif (($l['estado'] ?? '') === 'error'): ?>
                <p style="color:var(--texto-apagado); font-size:.85rem;">
                    No se pudo leer: falta alguna foto o el servicio de análisis no respondió.
                    Abre <a href="ficha_rueda.php?exp=<?= (int)$exp['id'] ?>&pos=<?= $p ?>" style="color:var(--amarillo)">la ficha de la rueda</a> para reintentarlo.
                </p>
            <?php else:
                $campos = $l['campos'] ?? [];
                $confG = $l['confianza_global'] ?? null;
                $ov = $manual[$p] ?? [];                      // correcciones manuales (MySQL)
                $med = $campos['medida'] ?? [];  $meX = $med['extra'] ?? [];
                $ic  = $campos['indice_carga'] ?? []; $icX = $ic['extra'] ?? [];
                $vel = $campos['velocidad'] ?? []; $veX = $vel['extra'] ?? [];
                $dot = $campos['dot'] ?? [];  $doX = $dot['extra'] ?? [];

                // valor/nivel con override manual: lo corregido a mano va en VERDE (alta)
                $conOv = function (string $campo, ?string $apiVal, string $nivelApi) use ($ov) {
                    if (array_key_exists($campo, $ov)) {
                        return [$ov[$campo], 'alta'];
                    }
                    return [$apiVal, ($nivelApi !== '' ? $nivelApi : 'baja')];
                };

                [$nMarca, $vMarca]   = array_reverse($conOv('marca', $campos['marca']['valor'] ?? null, $campos['marca']['nivel'] ?? 'baja'));
                [$nModelo, $vModelo] = array_reverse($conOv('modelo', $campos['modelo']['valor'] ?? null, $campos['modelo']['nivel'] ?? 'baja'));
                [$nMed, $vMed]       = array_reverse($conOv('medida', $med['valor'] ?? null, $med['nivel'] ?? 'baja'));

                // Si la medida fue corregida a mano, derivar sus componentes del nuevo texto
                if (isset($ov['medida']) && preg_match('/^(\d+)\/(\d+)([A-Za-z]+)(\d+)$/', $vMed, $mm)) {
                    $meX = ['ancho_mm' => $mm[1], 'perfil' => $mm[2], 'construccion' => $mm[3], 'llanta_pulgadas' => $mm[4]];
                }
                [$nIc, $vIc]     = array_reverse($conOv('indice_carga', $ic['valor'] ?? null, $ic['nivel'] ?? 'baja'));
                [$nVel, $vVel]   = array_reverse($conOv('velocidad', $vel['valor'] ?? null, $vel['nivel'] ?? 'baja'));
                [$nDot, $vDot]   = array_reverse($conOv('dot', $dot['valor'] ?? null, $dot['nivel'] ?? 'baja'));
                $dotOverriden = isset($ov['dot']);
            ?>
            <?php
            // % de validación: puntos del desglose en verde (nivel alta)
            $puntosNiveles = [$nMarca, $nModelo, $nMed, $nMed, $nMed, $nMed, $nMed, $nIc, $nVel, $nDot];
            $puntosVerdes = count(array_filter($puntosNiveles, function ($n) { return $n === 'alta'; }));
            $pctValidacion = (int)round($puntosVerdes / count($puntosNiveles) * 100);
            ?>
            <p class="lectura-conf">
                <i class="fa-solid fa-heart-pulse" style="color:var(--amarillo)"></i>
                Validación: <strong style="color:var(--blanco)"><?= $pctValidacion ?>%</strong>
                <span style="color:var(--texto-apagado)">(<?= $puntosVerdes ?>/10 puntos en verde)</span>
            </p>            <div class="lectura-filas">
                <?= fila_lectura_html($vMarca, 'Marca', '', $nMarca, false, $p, 'marca') ?>
                <?= fila_lectura_html($vModelo, 'Modelo', '', $nModelo, false, $p, 'modelo') ?>
                <?= fila_lectura_html($vMed, 'Medida', '', $nMed, false, $p, 'medida') ?>
                <?= fila_lectura_html(isset($meX['ancho_mm']) ? (string)$meX['ancho_mm'] : null, 'Ancho', ($meX['ancho_mm'] ?? '—') . ' mm', $nMed, false, $p, 'medida', 'ancho_mm') ?>
                <?= fila_lectura_html(isset($meX['perfil']) ? (string)$meX['perfil'] : null, 'Perfil', 'altura del flanco, ' . ($meX['perfil'] ?? '—') . ' % del ancho', $nMed, false, $p, 'medida', 'perfil') ?>
                <?= fila_lectura_html($meX['construccion'] ?? null, 'Construcción', 'radial', $nMed, false, $p, 'medida', 'construccion') ?>
                <?= fila_lectura_html(isset($meX['llanta_pulgadas']) ? (string)$meX['llanta_pulgadas'] : null, 'Llanta', ($meX['llanta_pulgadas'] ?? '—') . ' pulgadas de diámetro', $nMed, false, $p, 'medida', 'llanta_pulgadas') ?>
                <?= fila_lectura_html($vIc, 'Índice de carga', ($icX['kg'] ?? '—') . ' kg por neumático', $nIc, false, $p, 'indice_carga') ?>
                <?= fila_lectura_html($vVel, 'Velocidad máxima', ($veX['kmh'] ?? '—') . ' km/h', $nVel, false, $p, 'velocidad') ?>
                <?php
                $semD = $doX['semana'] ?? null; $aniD = $doX['anio'] ?? null;
                $dotAlerta = ($doX['antiguedad_anios'] ?? 0) > 6 && !$dotOverriden;
                if ($dotOverriden) {
                    $dotBadge = $vDot;            // escrito a mano por el técnico
                    $dotExp = '';
                } elseif ($semD !== null && $aniD !== null) {
                    $dotBadge = sprintf('%02d%02d', $semD, $aniD % 100);
                    $dotExp = 'semana ' . $semD . ' de ' . $aniD . (isset($doX['antiguedad_anios']) ? ': ' . str_replace('.', ',', (string)$doX['antiguedad_anios']) . ' años' : '');
                } else {
                    $dotBadge = $vDot;
                    $dotExp = '';
                }
                ?>
                <?= fila_lectura_html($dotBadge, 'Fecha (DOT)', $dotExp, $nDot, $dotAlerta, $p, 'dot') ?>
            </div>
            <?php if ($dotAlerta): ?>
                <div class="cl-alerta-anios"><i class="fa-solid fa-triangle-exclamation"></i> Neumático de más de 6 años</div>
            <?php endif; ?>
            <?php endif; ?>
        </div>
        <?php endforeach; ?>

        <?php $hayLeyendo = in_array('leyendo', array_map(function ($l) { return $l['estado'] ?? ''; }, $lecturas), true); ?>
        <?php if ($hayLeyendo): ?>
        <script>
            // Auto-refresco: en cuanto las lecturas en segundo plano terminen,
            // la página se recarga sola (el usuario no tiene que hacer nada)
            (function () {
                let intentos = 0;
                const iv = setInterval(async function () {
                    intentos++;
                    try {
                        const r = await fetch("estado_lecturas.php?exp=<?= (int)$exp['id'] ?>");
                        const d = await r.json();
                        const estados = Object.values(d.lecturas || {}).map(function (l) { return l.estado; });
                        if (estados.length && !estados.includes("pendiente")) {
                            clearInterval(iv);
                            location.reload();
                            return;
                        }
                    } catch (e) { /* sigue esperando */ }
                    if (intentos >= 20) clearInterval(iv);   // ~60 s máximo y se detiene
                }, 3000);
            })();
        </script>
        <?php endif; ?>
    <?php endif; ?>

    <script>
        // ---------- Edición manual de la lectura (lápiz) ----------
        const EXP_CODE = "<?= htmlspecialchars($capturaExp) ?>";
        const EXP_ID   = <?= (int)$exp['id'] ?>;
        const CSRF     = "<?= htmlspecialchars($_SESSION['csrf']) ?>";
        const LECTURAS = <?= json_encode(array_filter($lecturas, function ($l) { return isset($l['campos']); }), JSON_UNESCAPED_UNICODE) ?>;

        function editarFila() {
            const fila = this.closest(".lectura-fila");
            if (fila.classList.contains("editando")) return;
            fila.classList.add("editando");
            const pos = fila.dataset.pos, campo = fila.dataset.campo, comp = fila.dataset.componente;
            const L = ((LECTURAS[pos] || {}).campos || {});
            let actual = "";
            if (comp) {
                actual = String((((L[campo] || {}).extra || {})[comp]) ?? "");
            } else {
                actual = (L[campo] || {}).valor ?? "";
            }
            const badge = fila.querySelector(".lectura-badge");
            badge.dataset.valorOriginal = badge.textContent;
            const input = document.createElement("input");
            input.type = "text";
            input.className = "lectura-input";
            input.value = actual;
            badge.textContent = "";
            badge.appendChild(input);
            input.focus();
            fila.querySelector(".btn-lapiz").hidden = true;
            fila.querySelector(".btn-guardar").hidden = false;
            fila.querySelector(".btn-cancelar").hidden = false;
            input.addEventListener("keydown", function (e) {
                if (e.key === "Enter") { e.preventDefault(); fila.querySelector(".btn-guardar").click(); }
                if (e.key === "Escape") { e.preventDefault(); fila.querySelector(".btn-cancelar").click(); }
            });
        }

        function cancelarFila() {
            const fila = this.closest(".lectura-fila");
            fila.classList.remove("editando");
            const badge = fila.querySelector(".lectura-badge");
            badge.textContent = badge.dataset.valorOriginal;
            fila.querySelector(".btn-lapiz").hidden = false;
            fila.querySelector(".btn-guardar").hidden = true;
            fila.querySelector(".btn-cancelar").hidden = true;
        }

        async function guardarFila(fila) {
            const input = fila.querySelector(".lectura-input");
            if (!input) return;
            const nuevo = input.value.trim();
            const pos = fila.dataset.pos, campo = fila.dataset.campo, comp = fila.dataset.componente || null;
            const valores = {};
            if (comp) {
                // Componente de la medida: se reconstruye la medida completa
                const extras = ((LECTURAS[pos] || {}).campos || {}).medida?.extra || {};
                const p = {
                    ancho_mm: extras.ancho_mm ?? null,
                    perfil: extras.perfil ?? null,
                    construccion: extras.construccion ?? null,
                    llanta_pulgadas: extras.llanta_pulgadas ?? null
                };
                p[comp] = nuevo === "" ? null : (comp === "construccion" ? nuevo : Number(nuevo));
                valores[campo] = (p.ancho_mm ?? "?") + "/" + (p.perfil ?? "?") + (p.construccion ?? "") + (p.llanta_pulgadas ?? "?");
            } else {
                valores[campo] = nuevo === "" ? null : nuevo;   // se acepta vacío
            }

            fila.querySelectorAll("button").forEach(b => b.disabled = true);
            try {
                // Corrección manual a MySQL (la confirmación final se hará al generar el informe)
                const r = await fetch("guardar_correccion.php", {
                    method: "POST",
                    headers: { "Content-Type": "application/json", "X-CSRF": CSRF },
                    body: JSON.stringify({ id_expediente: EXP_ID, posicion: pos, valores })
                });
                if (!r.ok) {
                    const b = await r.json().catch(() => ({}));
                    throw new Error((b.error || "HTTP " + r.status) + (b.detalle ? " — " + b.detalle : ""));
                }
                location.reload();   // re-render: solo la fila editada queda en verde
            } catch (e) {
                alert("Error al guardar: " + e.message);
                fila.querySelectorAll("button").forEach(b => b.disabled = false);
            }
        }

        document.querySelectorAll(".btn-lapiz").forEach(b => b.addEventListener("click", editarFila));
        document.querySelectorAll(".btn-cancelar").forEach(b => b.addEventListener("click", cancelarFila));
        document.querySelectorAll(".btn-guardar").forEach(b => b.addEventListener("click", function () {
            guardarFila(this.closest(".lectura-fila"));
        }));
    </script>

    <!-- ================== ESTADO DE LA BANDA (profundidad del dibujo) ================== -->
    <!-- Página de la API (/api/estado/): silueta de la foto «estado» + sombra con linterna (opcional).
         No toca MySQL; el iframe ajusta su altura con postMessage({type:"rodi-estado-height"}). -->
    <?php if (!empty($posicionesFotos)): ?>
    <h2 class="seccion-titulo">Estado de la banda (profundidad del dibujo)</h2>
    <div class="tarjeta">
        <iframe id="visorEstado" title="Estado de la banda de rodadura" loading="lazy"
                style="width:100%; height:900px; border:0; display:block; background:transparent"
                src="/api/estado/?captura=<?= rawurlencode($capturaExp) ?>&embed=1"></iframe>
    </div>
    <script>
    addEventListener("message", function (e) {
        if (e.origin !== location.origin || !e.data || e.data.type !== "rodi-estado-height") return;
        document.getElementById("visorEstado").style.height = Math.max(300, Math.min(4000, e.data.h + 8)) + "px";
    });
    </script>
    <?php endif; ?>

    <!-- ================== INFORME ================== -->
    <h2 class="seccion-titulo">Informe (<?= $numInformes ?>)</h2>
    <div class="tarjeta informe-caja">
        <p class="informe-texto">
            <i class="fa-solid fa-robot informe-icono"></i>
            Genera el informe final con el estado de las ruedas y
            los daños detectados, listo para compartir con el cliente.
        </p>
        <div class="botones-fila">
            <button type="button" class="boton-principal boton-informe" disabled
                    title="Disponible próximamente">
                <i class="fa-solid fa-wand-magic-sparkles"></i> Generar informe
            </button>
            <button type="button" class="boton-secundario" disabled
                    title="Disponible próximamente">
                <i class="fa-solid fa-eye"></i> Visualizar
            </button>
            <button type="button" class="boton-secundario" disabled
                    title="Disponible próximamente">
                <i class="fa-solid fa-download"></i> Descargar
            </button>
        </div>
    </div>

    <!-- Eliminar expediente -->
    <h2 class="seccion-titulo">Zona de riesgo</h2>
    <form method="post" action="eliminar_expediente.php"
          onsubmit="return confirm('¿Seguro que quieres eliminar el expediente <?= htmlspecialchars($codigo) ?>? Se borrarán también sus fotos e informes.');">
        <input type="hidden" name="csrf" value="<?= htmlspecialchars($_SESSION['csrf']) ?>">
        <input type="hidden" name="id" value="<?= (int)$exp['id'] ?>">
        <button type="submit" class="boton-eliminar">
            <i class="fa-solid fa-trash"></i> Eliminar expediente
        </button>
    </form>
</main>

</body>
</html>
