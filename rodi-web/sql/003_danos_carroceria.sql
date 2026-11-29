-- Danos de carroceria detectados en el video 360 (modulo damage_360).
-- Sincronizada desde la API cuando el analisis esta "done":
-- borrado + reinsercion por expediente (idempotente).
USE rodi_motor;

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
