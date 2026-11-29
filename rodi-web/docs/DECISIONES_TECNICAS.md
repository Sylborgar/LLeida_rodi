# Decisiones técnicas

Registro de las decisiones tomadas durante el desarrollo, para que el equipo
entienda el porqué de cada cosa.

## 1. Correcciones manuales en MySQL sin PUT (`lectura_manual`)

**Decisión**: el ✏️ de la ficha/expediente guarda en la tabla `lectura_manual`
(una fila por expediente·posición·campo) **sin llamar a la API**.

**Por qué**: cualquier `PUT` a la API marca la rueda entera como `confirmado:true`
con todos los campos en verde. Al guardar una corrección suelta (p. ej. velocidad),
el resto de campos debía mantener su semáforo original. El override manual vive en
MySQL y **solo se aplica (PUT + confirmado) cuando se genera el informe**.

## 2. Fotos en `Informacion`: una fila por foto

**Decisión**: una fila por foto con `ruta_imagen` y `etiqueta` = `POS_rol`
(p. ej. `FL_rueda`, `FL_dot`).

**Por qué**: encaja con el esquema existente sin ALTER TABLE, permite
borrar/repetir fotos individuales sin afectar al resto, y la galería puede
filtrar por rueda/rol. La alternativa (una fila con JSON de todas las rutas)
se descartó por menos flexible.

## 3. `Informe.id_informacion` = NULL

**Decisión**: la fila de `Informe` guarda `id_informacion = NULL`.

**Por qué**: el informe agrega **todas** las fotos y lecturas del expediente;
enlazarlo a una sola fila de `Informacion` sería arbitrario. El esquema permite
NULL (`ON DELETE SET NULL`). Si el equipo prefiere enlazarlo a algo concreto,
se cambia en un minuto.

## 4. Borrado de fotos: ficheros + MySQL

**Decisión**: «Eliminar todas las fotos» borra **ficheros** (fotos y
`lectura.json` de cada posición en el disco de la API), filas de `foto_rueda`,
rutas de `Informacion` de las ruedas y filas de `Informe`. Así la repetición
empieza de cero sin datos ni lecturas viejas.

## 5. Parche del cliente Gemini (`patches/api/gemini.py`)

**Problema**: el cliente HTTP del SDK se compartía entre llamadas paralelas y
el `http_options` por petición lo reconstruía/cerraba → error
*"client has been closed"* con 2 workers.

**Parche** (no cambia endpoints ni esquemas):
1. Cliente **nuevo por llamada** con su timeout propio.
2. `api_version="v1beta"`: el modo JSON (`response_schema`) solo existe en v1beta.
3. Variables de entorno con modelos estables (`gemini-3.5-flash` /
   `gemini-3.5-flash-lite`): los alias `-latest` no están disponibles en v1
   para claves de API de Google Cloud nuevas.

## 6. Lápiz: verde solo en el campo editado

Al guardar una corrección **no se recarga la lectura completa**: solo esa fila
pasa a verde (validada a mano). El resto mantiene su semáforo original hasta
que se generen las lecturas definitivas del informe.

## 7. Seguridad de `/api`

La API no autentica por sí misma. Apache la protege con la cookie de sesión
de la web (`rodi_api`, HttpOnly, se crea en el login): sin cookie → 403.
Además `no-store` en todas las páginas `.php` para evitar JS/HTML viejos en
los móviles. Para producción: autenticación real en la API o red interna/mTLS.

## 8. Contraseñas y credenciales de demo

Las credenciales demo de la web (bcrypt en BD) y las de MySQL (en `config_local.php`, fuera del repo) son credenciales de
laboratorio documentadas en el README para que cualquiera reproduzca el sistema.
En producción: cambiarlas y usar HTTPS con certificado real.
