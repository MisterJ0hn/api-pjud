


el usuario se debe loguear con un metodo auth
luego de obtener el bearer token el usuario podra consumir el metodo de sincronizar_suprema Asincrono
Request: 
{
    "rol":23414,
    "anio":2026,
    "caratulado":"TESORERÍA GENERAL DE LA REPUBLICA DE CHILE/CONTRERAS", // recomendado, ver nota
}

Nota sobre `caratulado` (aplica a sincronizar_suprema y consultar_suprema, publico y privado):
el mismo rol/anio puede repetirse en la lista de resultados (Consulta Unificada y Mis Causas),
lo que generaba causas duplicadas. El caratulado es la columna "Caratulado" de esa lista; se compara
exacto (sin acentos, mayusculas ni espacios extra) para elegir la fila correcta antes de abrir el
detalle. Es parte de la identidad de la causa (corte + libro + rol + anio + caratulado): la misma
combinacion con otro caratulado es otra causa. Si no se informa, se mantiene el comportamiento anterior
(si hay varias filas, falla pidiendo `libro`/`caratulado`). Si se informa y ninguna fila lo coincide,
la sincronizacion termina como "no encontrado".

Causas privadas (con login en la Oficina Judicial Virtual): agregar al request de
sincronizar_penal los campos rut, clave y metodo_login (1 = Clave Poder Judicial,
2 = Clave Unica). Las credenciales
se guardan cifradas en la cola y se borran cuando el job termina.
Request:
{
    "rol":23414,
    "anio":2026,
    "caratulado":"TESORERÍA GENERAL DE LA REPUBLICA DE CHILE/CONTRERAS",
    "rut": "12345678-9",
    "clave": "****",
    "metodo_login": 1
}

// motivo=intervalo_minimo: la causa se sincronizó hace menos de SYNC_MIN_INTERVAL_MINUTES (30 por defecto).
// motivo=sincronizacion_en_curso: ya hay una sincronización con lock vigente (SYNC_LOCK_TIMEOUT_MINUTES, 15 por defecto).
Response 400
{
    "exito": false,
    "code": 409,
    "mensaje": "Error en campo [campo]"
    
}

Luego de sincronizar, el usuario podrá consultar causa con el método consultar_suprema:
Request:
{
    "rol":23414,
    "anio":2026,
    "caratulado":"TESORERÍA GENERAL DE LA REPUBLICA DE CHILE/CONTRERAS",
    "rut": "12345678-9",
    "clave": "****",
    "metodo_login": 1
}

Response:
{
    "exito": true,
    "code": 200,
    {
        "identificador": [GUID],
        "estado": "Sincronizando"|"Completo",
        "detalle_estado": "Obteniendo historia de cuaderno Principal", // paso actual mientras estado=Sincronizando; null cuando estado=Completo
        "fecha_ultima_sincronizacion": "2026-08-10",
        "libro": "Civil / 23414 - 2026",       
        "fecha": "13/10/2026",
        "caratulado": "TESORERÍA GENERAL DE LA REPUBLICA DE CHILE/CONTRERAS", // el informado en la request
       
        "estado_procesal":"Ingresada",
        "ubicacion":"Corte suprema",
        "tipo":"(civil) quela",
        "corte": "C.A. de Santiago",
        
        
        "texto_recurso":[
            {
                "id": 1 , #obtener del target= en frmTxt                
                "doc":{
                    "doc":"https://api-pjud.temposoft.cl/public/suprema_doc_texto_.pdf", 
                    "color":"#ffddee"
                },
                "fecha": "13/10/2026",
                "referencia":"Recurso",
                "reservado":"No",
                "doc_principal":{"fa fa-check-square-o fa-lg","#2AB343"}
            },
            {
                "id": 2 , #obtener del target= en frmTxt                
                "doc":{
                    "doc":"https://api-pjud.temposoft.cl/public/suprema_doc_texto_.pdf", 
                    "color":"#ffddee"
                },
                "fecha": "13/10/2026",
                "referencia":"1) Certificado",
                "reservado":"No",
                "doc_principal":{"fa fa-times fa-lg","#AD5454"}
            }
        ],
        "tomo":[
            {
                "tomo":"0001",
                "foja_inicio":"0",
                "foja_fin":"0",
                "principal":{ "fa fa-check-square-o fa-lg","#2AB343"}
            }
        ],
        "documentos":[
            {
                "id": 1,  #obtener del target= en formAnexRecurso
                "doc":{
                    "doc":"https://api-pjud.temposoft.cl/public/suprema_doc_anexo_.pdf", 
                    "color":"#ffddee"
                },
                "doc_fisico": "",
                "tipo_documento": "",
                "cantidad":"1",
                "observacion_documento":"",
                "docto_fisico":""
            }
        ],
        "certificado_envio": {
            "doc":"https://api-pjud.temposoft.cl/public/suprema_cert_envio_.pdf", 
            "color":"#ffddee"
        },
        "ebook": {
            "doc":"https://api-pjud.temposoft.cl/public/suprema_ebook_.pdf", 
            "color":"#ffddee"
        },
        "expediente_apelaciones":{ #al obtener estos datos, necesitamos relacionar esta causa con la causa apelaciones en nuestro sistema. 
            "corte":"C.A. DE CHILLÁN",
            "libro":"Civil",
            "rol_ingreso":"362-2024",
            "recurso":"(Civil) Queja"
        },
        "expediente_primera":{ #al obtener estos datos, necesitamos relacionar esta causa con la causa origen en nuestro sistema. 
            "Rol-rit": "C - 711 - 2026",
            "ruc":"0000000000-0",
            "fecha_ingreso": "29/10/2015",
            "caratulado": "TESORERÍA GENERAL DE LA REPUBLICA DE CHILE/CONTRERAS",
            "materia":"Pagaré, Cobro De",
            "tribunal": "3º JUZGADO CIVIL DE SANTIAGO",
            "pais_origen":""
        }
    }

}
Response 401
{
    "exito": false,
    "code": 401,
    "mensaje": "No Autorizado"
    
}
Response 409
{
    "exito": false,
    "code": 409,
    "mensaje": "Conflicto"
    
}
Response 400
{
    "exito": false,
    "code": 409,
    "mensaje": "Error en campo [campo]"
    
}
Luego de sincronizar, el usuario podrá consultar causa con el método consultar_movimientos_suprema:
Request:
{
    "identificador": [GUID]
}
Response 200:
{
    "exito": true,
    "code": 200,
    "movimientos":[
        {
            "folio": 26,
            "doc":[                
                {"doc":"https://api-pjud.temposoft.cl/public/historiamovimiento_folio2_.pdf", "color":"#ffddee"},
                {"doc":"https://api-pjud.temposoft.cl/public/movimiento_folio2_doc2_.pdf", "color":"#ffdd44"}               
            ],
            "anexo": [],
            "anio":2025,
            "fecha_tramite":"26/06/2025",

            "tramite": "Otro Tramite",
            "descripcion_tramite": "CONSTANCIA COMUNICA FALLO",
            "correlativo": "143694-2025",
            "salas":"Cuenta (Secretaria)",
            "estado":"Bloqueado"
        },
        {
            "folio": 25,
            "doc":[                
                {"doc":"https://api-pjud.temposoft.cl/public/historiamovimiento_folio25_.pdf", "color":"#ffddee"},
                         
            ],
            "anexo": [],
            "anio":2025,
            "fecha_tramite":"24/06/2025",

            "tramite": "Sentencia",
            "descripcion_tramite": "INVALIDADA DE OFICIO (M)",
            "correlativo": "141000-2025",
            "salas":"Primera, CIVIL",
            "estado":"Bloqueado"
        }
    ],
    "liquidantes":[
        {
            "sujeto": "recurrente",
            "rut":"76671201-0",
            "persona":"Juridica",
            "razon_social": "CARLOS RIFO GUZMÁN CONTRATISTA EN OBRAS CIVILES E.I.R.L."
        },
        {
            "sujeto": "Ab.Recurrente",
            "rut":"17314741-4",
            "persona":"Natural",
            "razon_social": "EDUARDO MAURICIO LARA QUIROZ"
        }
    ],
    "agregados":[
        {

        }
    ],
    "observacion":{
            "tomo_principal":"Nº: 0001 - Foja Inicial : 0 - Foja Final : 0",
            "naturaleza_recurso":"NATURALEZA: Sin Naturaleza asignada
SALA : Tercera, CONSTITUCIONAL
MATERIA : Sin Materia Asignada",
            "tramites":4,
            "escritos":0,
            "abogado_suspendido":"",
            "tabla":"-",
            "numero_oficio":"0-0",
            "relator":" Relator De Protecciones",
            "distribucion_materia":"Departamento de Extranjería"
        }
}
    


