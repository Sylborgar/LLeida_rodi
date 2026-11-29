-- Análisis de la banda (Rodi Vision · stade). Requiere la tabla `photos` del módulo de captura.
CREATE TABLE IF NOT EXISTS tread_analysis (
  photo_id CHAR(36) PRIMARY KEY,
  depth_zone_a FLOAT, depth_center FLOAT, depth_zone_b FLOAT,
  status ENUM('ilegal','cambiar','planificar','correcto'),
  uncertainty_mm FLOAT, confidence FLOAT, method VARCHAR(32),
  twi_detected TINYINT, scale_cv FLOAT,
  rf_state JSON, wear_pattern JSON, recommendations JSON,
  needs_review BOOLEAN, homography JSON, grid_path VARCHAR(255),
  overlay_path VARCHAR(255), heatmap_path VARCHAR(255),
  model_version VARCHAR(32), created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (photo_id) REFERENCES photos(id)
);
CREATE TABLE IF NOT EXISTS gauge_measurements (
  id INT AUTO_INCREMENT PRIMARY KEY,
  photo_id CHAR(36) NOT NULL, tire_id VARCHAR(32) NOT NULL,
  groove_idx TINYINT, zone ENUM('zone_a','center','zone_b'),
  px_x INT, px_y INT, depth_gauge_mm FLOAT NOT NULL,
  measured_by VARCHAR(32), created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (photo_id) REFERENCES photos(id)
);
