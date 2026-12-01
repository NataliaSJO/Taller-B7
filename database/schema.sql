CREATE TABLE IF NOT EXISTS fondos_kid (
    nombre_fichero TEXT PRIMARY KEY,
    markdown_origen TEXT NOT NULL,
    json_origen TEXT NOT NULL,
    pdf_origen TEXT NOT NULL,
    isin TEXT,
    nombre_producto TEXT,
    nombre_clase TEXT,
    gestora TEXT,
    fecha_documento DATE,
    fecha_procesamiento DATE,
    sri INTEGER CHECK (sri BETWEEN 1 AND 7),
    periodo_mantenimiento_anios DOUBLE PRECISION,
    gastos_corrientes_pct DOUBLE PRECISION,
    costes_entrada_pct DOUBLE PRECISION,
    costes_salida_pct DOUBLE PRECISION,
    modelo TEXT,
    json_original JSONB NOT NULL,
    cargado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS fondos_kid_isin_idx ON fondos_kid (isin);
CREATE INDEX IF NOT EXISTS fondos_kid_gestora_idx ON fondos_kid (gestora);
