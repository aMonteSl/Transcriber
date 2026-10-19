# Perfiles de asignatura

Un perfil agrupa el vocabulario técnico y los ajustes de una asignatura. No hay
base de datos: **el sistema de archivos es la fuente de verdad**.

## Estructura

```
subjects/
├── machine_learning/
│   ├── config.yaml
│   └── vocabulary.txt
└── redes/
    ├── config.yaml
    └── vocabulary.txt
```

El **nombre de la carpeta es el identificador** (`id`) que se envía en el campo
`subject` al crear una transcripción. Lo genera el servidor a partir del nombre
(solo letras, números, `_` y `-`; sin acentos): «Sistemas de Comunicación» →
`sistemas_de_comunicacion`.

## `config.yaml`

```yaml
name: Machine Learning
description: >
  Aprendizaje automático: fundamentos, modelos supervisados y no supervisados.

# Idiomas que se pueden hablar en las clases. La transcripción NUNCA se traduce.
# Al transcribir en modo automático, el idioma se detecta en cada tramo de voz
# y SOLO entre estos (una clase de ES/EN nunca "se convierte" en gallego o
# gales por un tramo con ruido). Vacío = cualquier idioma de Whisper.
languages:
  - es
  - en

# Opcional: sobrescribe WHISPER_MODEL solo para esta asignatura. Al transcribir
# una clase se usa, por este orden: el modelo elegido en la interfaz, este campo
# y WHISPER_MODEL. Debe estar en WHISPER_AVAILABLE_MODELS.
# whisper_model: large-v3
```

Todos los campos son opcionales: si falta `config.yaml`, el perfil se construye
a partir del nombre de la carpeta.

## `vocabulary.txt`

Un término por línea. Las líneas vacías y las que empiezan por `#` se ignoran, y
los duplicados (sin distinguir mayúsculas) se descartan.

```text
# Machine Learning
gradient descent
backpropagation
learning rate
PyTorch
scikit-learn
```

Escribe cada término **con la grafía exacta** que quieres ver en la
transcripción: el vocabulario se envía a Whisper como `initial_prompt`, es decir
como contexto léxico previo. Eso sesga el modelo hacia esa terminología, pero no
es una garantía: la corrección determinista de términos llegará en la V2 dentro
de `app/services/postprocessing/`.

Recomendaciones prácticas:

- Entre 30 y 150 términos por asignatura. Un prompt demasiado largo se trunca y
  pierde eficacia (Whisper solo admite unos 224 tokens de contexto).
- Incluye siglas (`BGP`, `QoS`, `PCA`) y nombres de librerías (`PyTorch`), que
  son los que peor transcribe el modelo.
- No incluyas frases largas ni explicaciones: solo términos.

## Crear, editar y eliminar asignaturas

Desde la aplicación: **Asignaturas** en la barra lateral. Al crear una, el
servidor deriva el identificador del nombre, crea la carpeta y escribe
`config.yaml` y `vocabulary.txt`. Dos nombres equivalentes (acentos,
mayúsculas) son la misma asignatura y el segundo se rechaza. El vocabulario se
edita en un área de texto, un término por línea.

Eliminar una asignatura envía a la papelera su carpeta **y todas sus clases**
como un lote; se restauran juntas desde *Ajustes › Papelera*. Si una clase de
esa asignatura se está procesando, hay que esperar a que termine.

También se puede crear a mano:

```powershell
Copy-Item -Recurse subjects\example subjects\sistemas_operativos
```

Edita `config.yaml` y `vocabulary.txt`. No hace falta reiniciar el backend: los
perfiles se leen del disco en cada petición. Al guardar desde la interfaz,
`config.yaml` se reescribe: se conservan sus claves (por ejemplo
`whisper_model`), no sus comentarios.
