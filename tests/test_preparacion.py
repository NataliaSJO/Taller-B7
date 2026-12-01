"""El recorte solo afecta al anexo identificado después del cierre del KID."""

from structured_output.preparacion import texto_para_extraccion


def test_anexo_cobas_tras_otros_datos():
    cuerpo = "KID ISIN: ES0119184036\nCostes de salida: 4 %\nOtros datos de interés\nEnlace al folleto.\n\n"
    tabla = ("|PRODUCTO|Nombre:|Cobas Iberia|ISIN:|ES0119184036|\n"
             "|---|---|---|---|---|\n\nEscenarios de rentabilidad\n"
             "Fecha de actualización de cálculo: septiembre-26\n")
    assert texto_para_extraccion(cuerpo + tabla) == cuerpo.rstrip()
    assert texto_para_extraccion(tabla) == tabla
    incompleto = cuerpo + tabla.replace("Fecha de actualización de cálculo:", "Otra fecha:")
    assert texto_para_extraccion(incompleto) == incompleto


def test_no_recorta_escenarios_del_cuerpo():
    texto = "Producto\nEscenarios de rentabilidad\nCostes de salida: 4 %\nOtros datos de interés\n"
    assert texto_para_extraccion(texto) == texto
