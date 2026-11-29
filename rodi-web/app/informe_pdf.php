<?php
/**
 * informe_pdf.php - Informe PDF corporativo del expediente (Rodi Motor Services).
 * Depende de tfpdf.php (UTF-8 + TTF) y de las fuentes en assets/fonts/.
 *
 * Uso:
 *   require 'conexion.php'; require 'informe_pdf.php';
 *   $res = informe_generar(conectar(), $idExpediente, $nombreTecnico);
 *   // ['ok'=>true, 'archivo'=>'/var/www/html/informes/EXP-0003-informe.pdf', 'codigo'=>'EXP-0003']
 *
 * Contenido: datos del cliente, del vehiculo, resumen semaforo, analisis de los
 * neumaticos (lectura IA + correcciones manuales), estado de la banda por rueda
 * (conclusion, vision clasica, recorte ampliado, mapa de calor, grafica de la
 * silueta), danos de carroceria si los hay, y firma del tecnico.
 */

declare(strict_types=1);

define('_SYSTEM_TTFONTS', __DIR__ . '/assets/fonts/');
require_once __DIR__ . '/tfpdf.php';
if (!class_exists('TTFontFile', false)) {
    require_once __DIR__ . '/font/unifont/ttfonts.php';   // clase TTFontFile (no la incluye tfpdf.php)
}

// Paleta corporativa
const RODI_GRIS     = [64, 65, 64];      // #404140
const RODI_AMARILLO = [246, 208, 0];     // #F6D000
const RODI_TXT      = [45, 45, 45];
const RODI_GRISMED  = [105, 107, 105];
const RODI_CLARO    = [243, 243, 241];
const SEM_ROJO      = [229, 72, 77];     // #e5484d
const SEM_NARANJA   = [240, 140, 0];     // #f08c00
const SEM_AMARILLO  = [246, 208, 0];     // #F6D000
const SEM_VERDE     = [48, 164, 46];     // #30a46c
const SEM_FONDO     = ['verde' => [232, 245, 233], 'amarillo' => [255, 249, 196], 'naranja' => [255, 235, 220], 'rojo' => [253, 232, 233], 'gris' => [238, 238, 236]];

const API_BASE    = 'http://127.0.0.1:8000';
const DIR_WHEELS  = '/opt/lleida_rodi/data/wheels';
const DIR_INFORMES = __DIR__ . '/informes';

const ETIQUETAS_POS = ['FL' => 'Delantera izquierda', 'FR' => 'Delantera derecha',
                       'RL' => 'Trasera izquierda', 'RR' => 'Trasera derecha'];
const CAMPOS_LECTURA = ['medida' => 'Medida', 'marca' => 'Marca', 'modelo' => 'Modelo',
                        'indice_carga' => 'Índice de carga', 'velocidad' => 'Velocidad', 'dot' => 'DOT'];

/* ------------------------------------------------------------------ utils */

function api_get(string $url): ?array
{
    $ctx = stream_context_create(['http' => ['timeout' => 60, 'ignore_errors' => true]]);
    $res = @file_get_contents($url, false, $ctx);
    return $res === false ? null : (json_decode($res, true) ?: null);
}

/** Prepara una imagen para incrustar: aplana PNG, reduce y devuelve JPEG temporal. */
function img_prep(string $src, int $maxW = 1000, int $maxH = 700): ?string
{
    if (!is_file($src)) return null;
    $info = @getimagesize($src);
    if (!$info) return null;
    if ($info[2] === IMAGETYPE_JPEG)      $im = @imagecreatefromjpeg($src);
    elseif ($info[2] === IMAGETYPE_PNG)   $im = @imagecreatefrompng($src);
    else return null;
    if (!$im) return null;
    if ($info[2] === IMAGETYPE_PNG) {          // aplanar sobre blanco
        $w = imagesx($im); $h = imagesy($im);
        $bg = imagecreatetruecolor($w, $h);
        imagefill($bg, 0, 0, imagecolorallocate($bg, 255, 255, 255));
        imagecopy($bg, $im, 0, 0, 0, 0, $w, $h);
        imagedestroy($im);
        $im = $bg;
    }
    $w = imagesx($im); $h = imagesy($im);
    $esc = min($maxW / $w, $maxH / $h, 1.0);
    $dst = imagecreatetruecolor(max(1, (int)($w * $esc)), max(1, (int)($h * $esc)));
    imagecopyresampled($dst, $im, 0, 0, 0, 0, imagesx($dst), imagesy($dst), $w, $h);
    $tmp = tempnam(sys_get_temp_dir(), 'rodi_pdf_') . '.jpg';
    imagejpeg($dst, $tmp, 82);
    imagedestroy($im); imagedestroy($dst);
    return $tmp;
}

/** Color del semaforo de estado de la banda. Devuelve [texto, rgb_color, rgb_fondo]. */
function estado_semaforo(?string $status): array
{
    switch ($status) {
        case 'ilegal':     return ['ILEGAL', SEM_ROJO, SEM_FONDO['rojo']];
        case 'cambiar':    return ['CAMBIAR', SEM_NARANJA, SEM_FONDO['naranja']];
        case 'planificar': return ['PLANIFICAR', RODI_TXT, SEM_FONDO['amarillo']];
        case 'correcto':   return ['CORRECTO', SEM_VERDE, SEM_FONDO['verde']];
    }
    return ['SIN MEDIDA', RODI_GRISMED, SEM_FONDO['gris']];
}

function legal_texto(?string $legal): string
{
    switch ($legal) {
        case 'CUMPLE':    return 'Cumple el mínimo legal';
        case 'NO_CUMPLE': return 'NO cumple el mínimo legal';
        case 'DUDOSO':    return 'Dudoso respecto al mínimo legal';
    }
    return 'Sin valoración legal';
}

function nivel_color(string $nivel): array
{
    switch ($nivel) {
        case 'alta':  return [SEM_VERDE, SEM_FONDO['verde']];
        case 'media': return [SEM_NARANJA, SEM_FONDO['naranja']];
        default:      return [SEM_ROJO, SEM_FONDO['rojo']];
    }
}

function num_es($v, int $dec = 2): string
{
    if ($v === null || $v === '') return '—';
    return number_format((float)$v, $dec, ',', ' ');
}

/* ------------------------------------------------------------------ PDF */

class PDF_Informe extends tFPDF
{
    public string $codigo = '';
    public string $fechaGen = '';
    public string $familia = 'Fira';

    function Header(): void
    {
        $this->SetAutoPageBreak(true, 18);
        // el logo ya incluye el nombre comercial: no se repite texto al lado
        $this->Image(__DIR__ . '/assets/img/logo_rodi.png', 14, 10, 0, 14);
        $this->SetFont($this->familia, 'B', 12);
        $this->SetTextColor(...RODI_TXT);
        $this->Text(158, 15.5, $this->codigo);
        $this->SetFont($this->familia, '', 7.5);
        $this->SetTextColor(...RODI_GRISMED);
        $this->Text(158, 21, $this->fechaGen);
        $this->SetFillColor(...RODI_AMARILLO);
        $this->Rect(14, 26.5, 182, 1.3, 'F');
        $this->SetY(32);
    }

    function Footer(): void
    {
        $this->SetY(-15);
        $this->SetDrawColor(...RODI_AMARILLO);
        $this->SetLineWidth(0.8);
        $this->Line(14, $this->GetY(), 46, $this->GetY());
        $this->SetFont($this->familia, '', 7.5);
        $this->SetTextColor(...RODI_GRISMED);
        $this->Cell(0, 5, 'Rodi Motor Services · ' . $this->tituloInforme(), 0, 0, 'L');
        $this->Cell(0, 5, 'Página ' . $this->PageNo() . ' de {nb}', 0, 0, 'R');
    }

    function tituloInforme(): string
    {
        return 'Informe de estado de neumáticos';
    }

    /** Titulo de seccion: cuadrito amarillo + texto gris. */
    function seccion(string $texto): void
    {
        $y = $this->GetY();
        $this->SetFillColor(...RODI_AMARILLO);
        $this->Rect(14, $y, 2.6, 6.5, 'F');
        $this->SetFont($this->familia, 'B', 12.5);
        $this->SetTextColor(...RODI_GRIS);
        $this->Text(19.5, $y + 5, $texto);
        $this->SetY($y + 9);
    }

    /** Barra de subtitulo (una rueda). */
    function barra(string $texto): void
    {
        $this->SetFillColor(...RODI_GRIS);
        $y = $this->GetY();
        $this->Rect(14, $y, 182, 7, 'F');
        $this->SetFont($this->familia, 'B', 10);
        $this->SetTextColor(255, 255, 255);
        $this->Text(17, $y + 4.9, $texto);
        $this->SetY($y + 9.5);
    }

    /** Ficha clave-valor en tres columnas; $pares = [[etiqueta, valor], ...] */
    function ficha(array $pares, float $wCol = 60): void
    {
        $x0 = 14;
        $y = $this->GetY();
        $col = 0;
        $fila = 0;
        foreach ($pares as [$k, $v]) {
            if ($col === 3) { $col = 0; $fila++; }
            $x = $x0 + $col * ($wCol + 1);
            $yy = $y + $fila * 12.5;
            $this->SetFont($this->familia, 'B', 8.5);
            $this->SetTextColor(...RODI_GRISMED);
            $this->Text($x, $yy + 3.4, mb_strtoupper($k));
            $this->SetFont($this->familia, '', 9.5);
            $this->SetTextColor(...RODI_TXT);
            $this->Text($x, $yy + 9, $v !== '' ? $v : '—');
            $col++;
        }
        $nFilas = max(1, (int)ceil(count($pares) / 3));
        $this->SetY($y + $nFilas * 12.5 + 1);
    }

    /** Chip de semaforo. */
    function chip(string $texto, array $color, array $fondo, float $x, float $y): void
    {
        $this->SetFont($this->familia, 'B', 8.5);
        $w = max(16, $this->GetStringWidth($texto) + 6);
        $this->SetFillColor(...$fondo);
        $this->SetDrawColor(...$color);
        $this->SetTextColor(...$color);
        $this->Rect($x, $y, $w, 6, 'DF');
        $this->Text($x + 3, $y + 4.2, $texto);
    }

    /** Imagen ajustada a una caja; devuelve alto usado en mm (0 si no hay imagen). */
    function imagen_caja(string $src, float $x, float $y, float $wMax, float $hMax): float
    {
        $tmp = img_prep($src);
        if ($tmp === null) return 0;
        $dims = @getimagesize($tmp);
        if (!$dims) return 0;
        $esc = min($wMax / ($dims[0] / 72 * 25.4), $hMax / ($dims[1] / 72 * 25.4), 1);
        $wmm = ($dims[0] / 72 * 25.4) * $esc;
        $hmm = ($dims[1] / 72 * 25.4) * $esc;
        $this->Image($tmp, $x, $y, $wmm, $hmm);
        @unlink($tmp);
        return $hmm;
    }
}

/* --------------------------------------------------------------- generador */

/**
 * Genera el PDF del expediente y lo guarda en informes/.
 * Devuelve ['ok'=>bool, 'archivo'=>..., 'codigo'=>..., 'error'=>...].
 */
function informe_generar(mysqli $conn, int $idExp, string $tecnico = ''): array
{
    $codigo = 'EXP-' . sprintf('%04d', $idExp);

    // ---- expediente + cliente
    $stmt = $conn->prepare('SELECT id, id_cliente, nombre_cliente, matricula_coche, estado, creado_en
                            FROM expediente WHERE id = ?');
    $stmt->bind_param('i', $idExp);
    $stmt->execute();
    $exp = $stmt->get_result()->fetch_assoc();
    $stmt->close();
    if (!$exp) return ['ok' => false, 'error' => 'expediente no encontrado'];

    $cli = null;
    if (!empty($exp['id_cliente'])) {
        $stmt = $conn->prepare('SELECT nombre, apellidos, correo, modelo_coche, matricula_coche
                                FROM clientes WHERE id = ?');
        $stmt->bind_param('i', $exp['id_cliente']);
        $stmt->execute();
        $cli = $stmt->get_result()->fetch_assoc();
        $stmt->close();
    }

    // ---- correcciones manuales + validacion + danos
    $manual = [];
    $stmt = $conn->prepare('SELECT posicion, campo, valor FROM lectura_manual WHERE id_expediente = ?');
    $stmt->bind_param('i', $idExp);
    $stmt->execute();
    foreach ($stmt->get_result()->fetch_all(MYSQLI_ASSOC) as $f) {
        $manual[$f['posicion']][$f['campo']] = $f['valor'];
    }
    $stmt->close();

    $valid = [];
    $stmt = $conn->prepare('SELECT posicion, porcentaje FROM ruedas_validacion WHERE id_expediente = ?');
    $stmt->bind_param('i', $idExp);
    $stmt->execute();
    foreach ($stmt->get_result()->fetch_all(MYSQLI_ASSOC) as $f) {
        $valid[$f['posicion']] = (int)$f['porcentaje'];
    }
    $stmt->close();

    $danos = [];
    $stmt = $conn->prepare('SELECT clase, pieza, confianza, fecha FROM danos_carroceria WHERE id_expediente = ? ORDER BY num');
    $stmt->bind_param('i', $idExp);
    $stmt->execute();
    $danos = $stmt->get_result()->fetch_all(MYSQLI_ASSOC);
    $stmt->close();

    // ---- APIs
    $resumen = api_get(API_BASE . '/estado/' . rawurlencode($codigo));
    $lecturas = [];
    $estados = [];
    foreach (array_keys(ETIQUETAS_POS) as $p) {
        $l = api_get(API_BASE . '/capturas/' . rawurlencode($codigo) . '/ruedas/' . $p . '/lectura');
        if (is_array($l) && isset($l['campos'])) $lecturas[$p] = $l;
        $e = api_get(API_BASE . '/estado/' . rawurlencode($codigo) . '/' . $p);
        if (is_array($e)) $estados[$p] = $e;
    }

    // ---- PDF
    $pdf = new PDF_Informe('P', 'mm', 'A4');
    $pdf->codigo = $codigo;
    $pdf->fechaGen = date('d/m/Y H:i');
    $pdf->SetMargins(14, 10, 14);
    // fuentes: Fira si esta disponible; si no, DejaVu
    $reg = 'FiraSansCondensed-Regular.ttf';
    $bol = 'FiraSansCondensed-Bold.ttf';
    if (is_file(_SYSTEM_TTFONTS . $reg)) {
        $pdf->AddFont('Fira', '', $reg, true);
        $pdf->AddFont('Fira', 'B', is_file(_SYSTEM_TTFONTS . $bol) ? $bol : $reg, true);
        $pdf->familia = 'Fira';
    } else {
        $pdf->AddFont('DejaVu', '', 'DejaVuSans.ttf', true);
        $pdf->AddFont('DejaVu', 'B', 'DejaVuSans-Bold.ttf', true);
        $pdf->familia = 'DejaVu';
    }
    $pdf->AliasNbPages();
    $pdf->AddPage();
    $F = $pdf->familia;

    $nombreCli = trim(($cli['nombre'] ?? '') . ' ' . ($cli['apellidos'] ?? ''));
    if ($nombreCli === '') $nombreCli = (string)($exp['nombre_cliente'] ?? '');

    // ---------- portada de datos
    $pdf->SetFont($F, 'B', 21);
    $pdf->SetTextColor(...RODI_GRIS);
    $pdf->Text(14, 46, 'Informe de estado de neumáticos');
    $pdf->SetFont($F, '', 11);
    $pdf->SetTextColor(...RODI_GRISMED);
    $pdf->Text(14, 53.5, 'Expediente ' . $codigo . ' · ' . $nombreCli
        . ' · ' . date('d/m/Y', strtotime((string)$exp['creado_en'])));
    $pdf->SetY(60);

    $pdf->seccion('1. Datos del cliente');
    $pdf->ficha([
        ['Nombre', $nombreCli],
        ['Correo', (string)($cli['correo'] ?? '')],
        ['Estado del expediente', (string)($exp['estado'] ?? '')],
        ['Fecha de alta', date('d/m/Y', strtotime((string)$exp['creado_en']))],
    ]);

    $pdf->seccion('2. Datos del vehículo');
    $modelo = (string)($cli['modelo_coche'] ?? '');
    $matricula = (string)($cli['matricula_coche'] ?? $exp['matricula_coche'] ?? '');
    $pdf->ficha([
        ['Modelo', $modelo],
        ['Matrícula', $matricula],
    ]);

    // ---------- resumen semaforo
    $pdf->seccion('3. Resumen del análisis de los neumáticos');
    $ruedasRes = (is_array($resumen) ? ($resumen['ruedas'] ?? []) : []);
    $x = 14;
    $y = $pdf->GetY();
    $anchos = [16, 30, 26, 30, 34, 26];
    $cab = ['Pos', 'Medida', 'Prof. mín.', 'Legal', 'Estado', 'Validación'];
    $pdf->SetFillColor(...RODI_GRIS);
    $pdf->Rect($x, $y, array_sum($anchos), 6.5, 'F');
    $pdf->SetFont($F, 'B', 8.5);
    $pdf->SetTextColor(255, 255, 255);
    $xx = $x;
    foreach ($cab as $i => $t) {
        $pdf->Text($xx + 2.5, $y + 4.4, $t);
        $xx += $anchos[$i];
    }
    $y += 6.5;
    $hayFilas = false;
    foreach (array_keys(ETIQUETAS_POS) as $p) {
        $r = $ruedasRes[$p] ?? null;
        $lect = $lecturas[$p] ?? null;
        $medida = $manual[$p]['medida'] ?? ($r['medida'] ?? ($lect['campos']['medida']['valor'] ?? null));
        if (!$r && !$lect && empty($manual[$p])) continue;
        $hayFilas = true;
        // fondo alterno
        $altoFila = 7.5;
        $pdf->SetFillColor(...RODI_CLARO);
        $pdf->Rect($x, $y, array_sum($anchos), $altoFila, 'F');
        $pdf->SetFont($F, '', 8.5);
        $pdf->SetTextColor(...RODI_TXT);
        $pdf->Text($x + 2.5, $y + 5, $p);
        $pdf->Text($x + $anchos[0] + 2.5, $y + 5, (string)($medida ?? '—'));
        $prof = $r['min_mm'] ?? null;
        $txtProf = $prof !== null ? num_es($prof) . ' ±' . num_es($r['unc'] ?? null, 1) : '—';
        $pdf->Text($x + $anchos[0] + $anchos[1] + 2.5, $y + 5, $txtProf);
        // legal chip
        $legalTxt = ($r['legal'] ?? null) === 'CUMPLE' ? 'CUMPLE'
            : (($r['legal'] ?? null) === 'NO_CUMPLE' ? 'NO CUMPLE' : (($r['legal'] ?? null) === 'DUDOSO' ? 'DUDOSO' : '—'));
        [$stTxt, $stCol, $stFondo] = estado_semaforo($r['status'] ?? null);
        $pdf->chip($legalTxt === '—' ? $stTxt : $legalTxt, $stCol, $stFondo, $x + $anchos[0] + $anchos[1] + $anchos[2] + 1.5, $y + 0.8);
        $pdf->SetFont($F, '', 8.5);
        $pdf->SetTextColor(...RODI_TXT);
        $pdf->Text($x + $anchos[0] + $anchos[1] + $anchos[2] + $anchos[3] + 2.5, $y + 5, $stTxt);
        $val = $valid[$p] ?? null;
        $pdf->Text($x + $anchos[0] + $anchos[1] + $anchos[2] + $anchos[3] + $anchos[4] + 2.5, $y + 5,
            $val !== null ? $val . ' %' : '—');
        $y += $altoFila;
    }
    if (!$hayFilas) {
        $pdf->SetFont($F, '', 9);
        $pdf->SetTextColor(...RODI_GRISMED);
        $pdf->Text($x + 2.5, $y + 5, 'Aún no hay fotos ni análisis de ruedas en este expediente.');
        $y += 8;
    }
    $pdf->SetY($y + 4);

    // ---------- 4. analisis de los neumaticos (lectura)
    $pdf->seccion('4. Análisis de los neumáticos (lectura del lateral)');
    foreach (array_keys(ETIQUETAS_POS) as $p) {
        $lect = $lecturas[$p] ?? null;
        $fotos = false;
        foreach (['rueda', 'medida', 'dot', 'estado'] as $rol) {
            foreach (['jpg', 'jpeg', 'png'] as $ext) {
                if (is_file(DIR_WHEELS . '/info/' . $codigo . '/' . $p . '/' . $rol . '.' . $ext)) { $fotos = true; break 2; }
            }
        }
        if (!$lect && !$fotos && empty($manual[$p])) continue;

        if ($pdf->GetY() > 240) $pdf->AddPage();
        $pdf->barra('RUEDA ' . $p . ' · ' . ETIQUETAS_POS[$p]);
        // foto de la rueda
        $foto = null;
        foreach (['rueda', 'medida', 'estado', 'dot'] as $rol) {
            foreach (['jpg', 'jpeg', 'png'] as $ext) {
                $cand = DIR_WHEELS . '/info/' . $codigo . '/' . $p . '/' . $rol . '.' . $ext;
                if (is_file($cand)) { $foto = $cand; break 2; }
            }
        }
        $yImg = $pdf->GetY();
        $hFoto = $foto ? $pdf->imagen_caja($foto, 14, $yImg, 42, 34) : 0;
        if ($hFoto === 0.0 && $foto === null) {
            $pdf->SetFont($F, '', 8);
            $pdf->SetTextColor(...RODI_GRISMED);
            $pdf->Text(14, $yImg + 5, 'Sin foto de la rueda');
        }
        // campos con semaforo, a la derecha de la foto
        $xc = 60;
        $yc = $yImg;
        foreach (CAMPOS_LECTURA as $campo => $etiq) {
            $manualVal = $manual[$p][$campo] ?? null;
            $info = $lect['campos'][$campo] ?? null;
            $valor = $manualVal ?? ($info['valor'] ?? null);
            $nivel = $manualVal !== null ? 'alta' : (string)($info['nivel'] ?? 'baja');
            [$col, $fondo] = nivel_color($valor === null || $valor === '' ? 'baja' : $nivel);
            $pdf->SetFont($F, 'B', 8);
            $pdf->SetTextColor(...RODI_GRISMED);
            $pdf->Text($xc, $yc + 3.2, $etiq);
            $vTxt = ($valor === null || $valor === '') ? 'No leído (a mano)' : (string)$valor;
            $pdf->SetFont($F, 'B', 9.5);
            $pdf->SetTextColor(...($valor === null || $valor === '' ? SEM_ROJO : RODI_TXT));
            $pdf->Text($xc + 30, $yc + 3.2, $vTxt);
            $pdf->SetFillColor(...$fondo);
            $pdf->SetDrawColor(...$col);
            $pdf->Rect($xc + 62, $yc - 0.4, 10, 4.4, 'DF');
            $sufijo = $manualVal !== null ? ' (a mano)' : '';
            $pdf->SetFont($F, '', 7);
            $pdf->SetTextColor(...RODI_GRISMED);
            $pdf->Text($xc + 74, $yc + 3.2, ($valor !== null ? 'conf. ' . num_es(($info['confianza'] ?? 0) * 100, 0) . ' %' . $sufijo : ''));
            $yc += 6.4;
        }
        $valPct = $valid[$p] ?? null;
        if ($valPct !== null) {
            $pdf->SetFont($F, '', 8);
            $pdf->SetTextColor(...RODI_GRISMED);
            $pdf->Text($xc, $yc + 3.2, 'Validación de campos: ' . $valPct . ' %');
            $yc += 6;
        }
        $pdf->SetY(max($yImg + $hFoto, $yc) + 3);
    }

    // ---------- 5. estado de la banda (por rueda)
    $primeraRueda = true;
    foreach (array_keys(ETIQUETAS_POS) as $p) {
        $e = $estados[$p] ?? null;
        $fusion = (is_array($e) ? ($e['fusion'] ?? null) : null);
        $sil = (is_array($e) ? ($e['silueta'] ?? null) : null);
        // solo ruedas con foto de banda: las demas salen en el resumen
        if (!is_array($e) || !is_array($fusion) || empty($e['fotos']['estado'])) continue;
        if ($primeraRueda) { $pdf->AddPage(); $pdf->seccion('5. Estado de la banda'); $primeraRueda = false; }
        if ($pdf->GetY() > 205) $pdf->AddPage();

        $pdf->barra('RUEDA ' . $p . ' · ' . ETIQUETAS_POS[$p]);
        $concl = $fusion['conclusion'] ?? [];

        // caja de conclusion
        [$stTxt, $stCol, $stFondo] = estado_semaforo($fusion['min_mm'] !== null ? ($fusion['status'] ?? null) : null);
        $y0 = $pdf->GetY();
        $pdf->SetFillColor(...$stFondo);
        $pdf->SetDrawColor(...$stCol);
        $pdf->SetLineWidth(0.4);
        $pdf->Rect(14, $y0, 182, 32, 'DF');
        $pdf->SetXY(17.5, $y0 + 3);
        $pdf->SetFont($F, 'B', 11);
        $pdf->SetTextColor(...$stCol);
        $pdf->Cell(172, 6, (string)($concl['titulo'] ?? $stTxt), 0, 1, 'L');
        $pdf->SetFont($F, '', 9);
        $pdf->SetTextColor(...RODI_TXT);
        $pdf->MultiCell(172, 5, (string)($concl['prediccion'] ?? 'Sin medida de la profundidad del dibujo.'), 0, 'L');
        $pdf->SetX(17.5);
        $pdf->SetFont($F, 'B', 9);
        $pdf->MultiCell(172, 5, 'Recomendación: ' . (string)($concl['recomendacion'] ?? '—'), 0, 'L');
        $pdf->SetY(max($y0 + 32, $pdf->GetY() + 2.5) + 2);

        // vision clasica
        $sMin = $sil['min_mm'] ?? ($fusion['min_mm'] ?? null);
        $txtVC = $sMin !== null
            ? 'mínimo ' . num_es($sMin) . ' ±' . num_es($sil['unc'] ?? $fusion['unc'] ?? null, 1)
              . ' mm · ' . legal_texto($sil['legal_status'] ?? $fusion['legal'] ?? null)
              . ' · confianza ' . num_es(($sil['confidence'] ?? 0) * 100, 0) . ' %'
              . (!empty($sil['estimado_por_perfil']) ? ' · estimado por perfil' : '')
            : 'sin medida';
        $pdf->SetX(14);
        $pdf->SetFont($F, 'B', 9.5);
        $pdf->SetTextColor(...RODI_GRIS);
        $pdf->Cell(48, 5.5, 'Visión clásica (silueta superior):', 0, 0);
        $pdf->SetFont($F, '', 9);
        $pdf->SetTextColor(...RODI_TXT);
        $pdf->Cell(0, 5.5, $txtVC, 0, 1);
        $pdf->Ln(1.5);

        $grooves = $sil['grooves_mm'] ?? [];
        $fuente = $fusion['fuente'] ?? [];
        $linea2 = [];
        if ($grooves) $linea2[] = 'Ranuras medidas: ' . implode(' · ', array_map(fn($g) => num_es($g, 1) . ' mm', $grooves));
        if ($fuente) $linea2[] = 'Fuente: ' . implode(' + ', array_map('strval', $fuente));
        if (!empty($e['profundimetro']['mm'])) $linea2[] = 'Profundímetro: ' . num_es($e['profundimetro']['mm'], 1) . ' mm';
        if ($linea2) {
            $pdf->SetFont($F, '', 8.5);
            $pdf->SetTextColor(...RODI_GRISMED);
            $pdf->Text(14, $pdf->GetY() + 3.5, implode('   |   ', $linea2));
            $pdf->SetY($pdf->GetY() + 7);
        }

        // imagenes: recorte ampliado + mapa de calor
        $baseProc = DIR_WHEELS . '/processed/' . $codigo . '/' . $p;
        $yImg = $pdf->GetY() + 1;
        $h1 = $pdf->imagen_caja($baseProc . '/estado_recorte.png', 14, $yImg, 89, 52);
        $h2 = $pdf->imagen_caja($baseProc . '/estado_heatmap.png', 107, $yImg, 89, 52);
        $pdf->SetFont($F, '', 7.5);
        $pdf->SetTextColor(...RODI_GRISMED);
        $pdf->Text(14, $yImg + max($h1, $h2) + 4, 'Recorte ampliado de la silueta superior');
        $pdf->Text(107, $yImg + max($h1, $h2) + 4, 'Mapa orientativo del desgaste');
        $pdf->SetY($yImg + max($h1, $h2) + 8);

        // grafica de la silueta (vision clasica) a todo el ancho
        if (is_file($baseProc . '/estado_silueta.png')) {
            if ($pdf->GetY() > 215) $pdf->AddPage();
            $yG = $pdf->GetY() + 1;
            $hG = $pdf->imagen_caja($baseProc . '/estado_silueta.png', 14, $yG, 182, 62);
            $pdf->SetFont($F, '', 7.5);
            $pdf->SetTextColor(...RODI_GRISMED);
            $pdf->Text(14, $yG + $hG + 4, 'Detección de muescas sobre la línea base de la corona (visión clásica)');
            $pdf->SetY($yG + $hG + 8);
        }

        // avisos
        $avisos = array_slice((array)($sil['warnings'] ?? []), 0, 2);
        if ($avisos) {
            $pdf->SetFont($F, '', 7.5);
            $pdf->SetTextColor(...RODI_GRISMED);
            foreach ($avisos as $av) {
                $pdf->SetX(14);
                $pdf->MultiCell(182, 4, '· ' . $av, 0, 'L');
            }
        }
        if ($pdf->GetY() > 250) $pdf->AddPage();
    }

    // ---------- 6. danos de carroceria (si los hay)
    if ($danos) {
        $pdf->AddPage();
        $pdf->seccion('6. Daños de carrocería detectados');
        $y = $pdf->GetY();
        $pdf->SetFillColor(...RODI_GRIS);
        $pdf->Rect(14, $y, 182, 6.5, 'F');
        $pdf->SetFont($F, 'B', 8.5);
        $pdf->SetTextColor(255, 255, 255);
        $pdf->Text(16.5, $y + 4.4, 'Nº');
        $pdf->Text(26.5, $y + 4.4, 'Clase');
        $pdf->Text(96.5, $y + 4.4, 'Pieza');
        $pdf->Text(150.5, $y + 4.4, 'Confianza');
        $pdf->Text(170.5, $y + 4.4, 'Fecha');
        $y += 6.5;
        $i = 1;
        foreach ($danos as $d) {
            $pdf->SetFillColor(...RODI_CLARO);
            $pdf->Rect(14, $y, 182, 7, 'F');
            $pdf->SetFont($F, '', 9);
            $pdf->SetTextColor(...RODI_TXT);
            $pdf->Text(16.5, $y + 5, (string)$i++);
            $pdf->Text(26.5, $y + 5, (string)($d['clase'] ?? '—'));
            $pdf->Text(96.5, $y + 5, (string)($d['pieza'] ?? '—'));
            $pdf->Text(150.5, $y + 5, num_es(($d['confianza'] ?? 0) * 100, 0) . ' %');
            $pdf->Text(170.5, $y + 5, !empty($d['fecha']) ? date('d/m/Y', strtotime((string)$d['fecha'])) : '—');
            $y += 7;
        }
        $pdf->SetY($y + 4);
    }

    // ---------- 7. conclusion + firma
    if ($pdf->GetY() > 230) $pdf->AddPage();
    $pdf->seccion($danos ? '7. Conclusión y firma' : '6. Conclusión y firma');
    $pdf->SetFont($F, '', 9.5);
    $pdf->SetTextColor(...RODI_TXT);
    $pdf->SetX(14);
    $pdf->MultiCell(182, 5.5,
        'El presente informe refleja el análisis visual automatizado de las ruedas y la banda de rodadura '
        . 'en la fecha indicada. Las medidas de profundidad son estimaciones ópticas con una incertidumbre típica '
        . 'de ±0,3-0,5 mm; para una medida contractual se recomienda confirmar con profundímetro. '
        . 'Las correcciones escritas a mano por el técnico prevalecen sobre la lectura automática.', 0, 'L');
    $pdf->Ln(14);
    $pdf->SetDrawColor(...RODI_GRISMED);
    $pdf->SetLineWidth(0.3);
    $pdf->Line(20, $pdf->GetY(), 90, $pdf->GetY());
    $pdf->Ln(3);
    $pdf->SetFont($F, '', 8.5);
    $pdf->SetTextColor(...RODI_GRISMED);
    $pdf->Text(20, $pdf->GetY() + 3, 'Técnico responsable: ' . ($tecnico !== '' ? $tecnico : '—') . '   ·   Fecha: ' . date('d/m/Y'));

    // ---- guardar
    if (!is_dir(DIR_INFORMES)) @mkdir(DIR_INFORMES, 0775, true);
    $archivo = DIR_INFORMES . '/' . $codigo . '-informe.pdf';
    $pdf->Output('F', $archivo);
    if (!is_file($archivo)) return ['ok' => false, 'error' => 'no se pudo escribir el PDF'];

    foreach (glob(sys_get_temp_dir() . '/rodi_pdf_*.jpg') ?: [] as $tmp) @unlink($tmp);
    return ['ok' => true, 'archivo' => $archivo, 'codigo' => $codigo];
}
