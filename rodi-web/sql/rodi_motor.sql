-- ============================================================
--  RODI MOTOR SERVICES - Base de datos del proyecto
--  Analizador de neumáticos y detección de daños del vehículo
--  Motor: MySQL / MariaDB  (utf8mb4 + InnoDB)
-- ============================================================

CREATE DATABASE IF NOT EXISTS rodi_motor
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE rodi_motor;

-- ------------------------------------------------------------
-- Tabla: tecnico
-- Empleados del taller que inician sesión en la aplicación.
-- La contraseña se guarda SIEMPRE con hash (password_hash en PHP).
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS tecnico (
    id          INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    usuario     VARCHAR(50)  NOT NULL UNIQUE,
    contrasena  VARCHAR(255) NOT NULL,               -- hash bcrypt
    rol         ENUM('admin','tecnico') NOT NULL DEFAULT 'tecnico',
    nombre      VARCHAR(100) NULL,                   -- para firmar informes
    creado_en   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- Tabla: clientes
-- Datos básicos del cliente y de su vehículo.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS clientes (
    id             INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    nombre         VARCHAR(100) NOT NULL,
    apellidos      VARCHAR(150) NOT NULL,
    correo         VARCHAR(150) NOT NULL,
    modelo_coche   VARCHAR(100) NOT NULL,
    matricula_coche VARCHAR(15)  NOT NULL,
    creado_en      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- Tabla: expediente
-- Un expediente por visita del cliente al taller.
-- nombre_cliente y matricula se guardan también como copia
-- (snapshot) para que el expediente no cambie si el cliente se edita.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS expediente (
    id              INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    id_cliente      INT UNSIGNED NOT NULL,
    nombre_cliente  VARCHAR(255) NOT NULL,
    matricula_coche VARCHAR(15)  NOT NULL,
    estado          ENUM('abierto','en_analisis','completado')
                    NOT NULL DEFAULT 'abierto',
    creado_en       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id_cliente) REFERENCES clientes(id)
        ON DELETE CASCADE
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- Tabla: informacion
-- Fotos subidas del vehículo (una fila por imagen).
-- La imagen se guarda en el DISCO (ej. uploads/EXP-0001/foto1.jpg)
-- y aquí solo se almacena la ruta. 'etiqueta' indica qué foto es
-- (ej. delantera_izq, delantera_der, lateral_360) - clave para
-- el análisis de zonas y la vuelta de 360 grados.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS informacion (
    id            INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    id_expediente INT UNSIGNED NOT NULL,
    ruta_imagen   VARCHAR(255) NOT NULL,
    etiqueta      VARCHAR(50)  NULL,
    subido_en     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id_expediente) REFERENCES expediente(id)
        ON DELETE CASCADE
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- Tabla: informe
-- JSON que devuelve el modelo IA al analizar cada imagen.
-- Este JSON alimentará el informe final del cliente (Nivel 4).
-- id_informacion es NULL si el informe es global del expediente.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS informe (
    id             INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    id_expediente  INT UNSIGNED NOT NULL,
    id_informacion INT UNSIGNED NULL,
    jsons          JSON NOT NULL,
    creado_en      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id_expediente) REFERENCES expediente(id)
        ON DELETE CASCADE,
    FOREIGN KEY (id_informacion) REFERENCES informacion(id)
        ON DELETE SET NULL
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- Tabla: foto_rueda
-- Registro de cada foto de rueda aceptada por la API de análisis.
-- captura = <matricula>_<AAAAMMDD>. Una fila por (expediente,
-- posición, rol): si se repite la foto, se actualiza.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS foto_rueda (
    id            INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    id_expediente INT UNSIGNED NOT NULL,
    captura       VARCHAR(64) NOT NULL,
    posicion      ENUM('FL','FR','RL','RR') NOT NULL,
    rol           ENUM('rueda','medida','dot','estado') NOT NULL,
    ok            TINYINT(1) NOT NULL DEFAULT 1,
    forzada       TINYINT(1) NOT NULL DEFAULT 0,
    fecha         TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_foto_rol (id_expediente, posicion, rol),
    FOREIGN KEY (id_expediente) REFERENCES expediente(id)
        ON DELETE CASCADE
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- Tabla: lectura_manual
-- Correcciones manuales del técnico sobre la lectura IA.
-- Si un campo está aquí, su valor override se muestra en VERDE
-- (validado a mano) y tiene prioridad sobre la lectura de la API.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS lectura_manual (
    id            INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    id_expediente INT UNSIGNED NOT NULL,
    posicion      ENUM('FL','FR','RL','RR') NOT NULL,
    campo         VARCHAR(30) NOT NULL,
    valor         VARCHAR(255) NULL,
    fecha         TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY u_corr (id_expediente, posicion, campo),
    FOREIGN KEY (id_expediente) REFERENCES expediente(id)
        ON DELETE CASCADE
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- Tabla: ruedas_validacion
-- % de validación por rueda (puntos del desglose en verde),
-- guardado cada vez que el técnico guarda una corrección manual.
-- Lo necesitará el informe.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ruedas_validacion (
    id             INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    id_expediente  INT UNSIGNED NOT NULL,
    posicion       ENUM('FL','FR','RL','RR') NOT NULL,
    puntos_verdes  TINYINT UNSIGNED NOT NULL DEFAULT 0,
    puntos_totales TINYINT UNSIGNED NOT NULL DEFAULT 10,
    porcentaje     TINYINT UNSIGNED NOT NULL DEFAULT 0,
    fecha          TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY u_rv (id_expediente, posicion),
    FOREIGN KEY (id_expediente) REFERENCES expediente(id)
        ON DELETE CASCADE
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- Tabla: danos_carroceria
-- Daños detectados en el vídeo 360° (módulo damage_360).
-- Sincronizada desde la API cuando el análisis está "done"
-- (borrado + reinserción por expediente, idempotente).
-- El informe PDF lee de aquí: clase, pieza, confianza y foto
-- (crops/dmg_XXX.jpg servida por /api/damage/results/...).
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS danos_carroceria (
  id             INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  id_expediente  INT UNSIGNED NOT NULL,
  num            INT UNSIGNED NOT NULL,
  clase          VARCHAR(120) NULL,
  pieza          VARCHAR(120) NULL,
  confianza      FLOAT NULL,
  foto           VARCHAR(255) NULL,
  fecha          TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY u_dano (id_expediente, num),
  INDEX idx_danos_exp (id_expediente),
  FOREIGN KEY (id_expediente) REFERENCES expediente(id)
    ON DELETE CASCADE
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- Tabla auxiliar: estado (healthcheck de la web)
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS estado (
    id      INT AUTO_INCREMENT PRIMARY KEY,
    mensaje VARCHAR(255) NOT NULL,
    fecha   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
INSERT IGNORE INTO estado (id, mensaje)
VALUES (1, 'La base de datos rodi_motor funciona correctamente');

-- ------------------------------------------------------------
-- Técnico de prueba para el panel de login
--   usuario: admin    contraseña: credencial demo (guardada como hash - cambiala tras la demo)
-- ------------------------------------------------------------
INSERT INTO tecnico (usuario, contrasena, nombre)
VALUES ('admin', '$2y$12$HfKfz0IqqB.rfx.q1SqQSOBc8Xb/9Fwb17MB8LMbpo7kYUObzuNru', 'Administrador')
ON DUPLICATE KEY UPDATE contrasena = VALUES(contrasena), nombre = VALUES(nombre);

-- ------------------------------------------------------------
-- Permisos para el usuario de la aplicación web (clave en config_local.php del servidor)
-- ------------------------------------------------------------
GRANT ALL PRIVILEGES ON rodi_motor.* TO 'user'@'localhost';
GRANT ALL PRIVILEGES ON rodi_motor.* TO 'user'@'%';
FLUSH PRIVILEGES;
