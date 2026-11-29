<?php
/**
 * eliminar_fotos_ruedas.php - Elimina TODAS las fotos de rueda de un
 * expediente para repetir la sesión desde cero:
 *   1. Ficheros de fotos y lecturas en el disco de la API
 *      (info/<captura>/<pos>/<rol>.jpg + processed/.../lectura.json)
 *   2. Filas en MySQL: foto_rueda (estado) e Informacion (rutas)
 */
session_start();

if (empty($_SESSION['tecnico_id'])) {
    header('Location: login.php');
    exit;
}
if ($_SERVER['REQUEST_METHOD'] !== 'POST' || !hash_equals($_SESSION['csrf'] ?? '', $_POST['csrf'] ?? '')) {
    header('Location: panel.php');
    exit;
}

$id = (int)($_POST['id'] ?? 0);

if ($id > 0) {
    require __DIR__ . '/conexion.php';
    $conn = conectar();
    if (!is_null($conn)) {
        // Captura = código del expediente (EXP-0001...)
        $captura = 'EXP-' . sprintf('%04d', $id);

        // 1. Borrar FICHEROS en el disco de la API
        $baseInfo = '/opt/lleida_rodi/data/wheels/info';
        $baseProc = '/opt/lleida_rodi/data/wheels/processed';
        foreach (['FL', 'FR', 'RL', 'RR'] as $pos) {
            foreach (['rueda', 'medida', 'dot', 'estado'] as $rol) {
                @unlink("$baseInfo/$captura/$pos/$rol.jpg");
            }
            @unlink("$baseProc/$captura/$pos/lectura.json");
        }
        // Directorios vacíos (silencioso)
        foreach (['FL', 'FR', 'RL', 'RR'] as $pos) {
            @rmdir("$baseInfo/$captura/$pos");
            @rmdir("$baseProc/$captura/$pos");
        }
        @rmdir("$baseInfo/$captura");
        @rmdir("$baseProc/$captura");

        // 2. DB: estado de UI + correcciones manuales de TODAS las ruedas
        $stmt = $conn->prepare('DELETE FROM foto_rueda WHERE id_expediente = ?');
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $stmt->close();

        $stmt = $conn->prepare('DELETE FROM lectura_manual WHERE id_expediente = ?');
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $stmt->close();

        // 3. DB: rutas de las fotos de ruedas (Informacion)
        $stmt = $conn->prepare(
            "DELETE FROM informacion
             WHERE id_expediente = ?
               AND (etiqueta LIKE 'FL\\_%' OR etiqueta LIKE 'FR\\_%' OR etiqueta LIKE 'RL\\_%' OR etiqueta LIKE 'RR\\_%')"
        );
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $stmt->close();

        // 4. DB: el informe se genera de nuevo con las nuevas fotos
        $stmt = $conn->prepare('DELETE FROM informe WHERE id_expediente = ?');
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $stmt->close();

        $conn->close();
    }
}

header('Location: expediente.php?id=' . $id . '&fotos_eliminadas=1');
exit;
