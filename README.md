# Selva API

Gateway local de modelos para el equipo de SVG Visual. Una sola URL y una sola
clave para todos los agentes: OpenCode, KiloCode, ZCode, DeepSeek Harness y
cualquier cliente compatible con OpenAI.

- Endpoint: `http://127.0.0.1:8768/v1`
- Panel: `http://127.0.0.1:8768`
- Solo escucha en loopback.
- Las claves de proveedor viven en el Llavero de macOS.

## Cómo funciona

```
Agentes  ->  Selva API  ->  Proveedor gratuito
```

Los agentes hablan con Selva. Selva resuelve a qué proveedor y modelo enviar cada
petición. Añadir un proveedor nuevo no obliga a reconfigurar cada agente.

## Instalación

```sh
sh install.sh
```

Después abre `http://127.0.0.1:8768` y:

1. En **Proveedores**, pega cada API key. Se guarda en el Llavero de macOS.
2. En **Conexión**, copia la URL y la API key, y pulsa **Conectar todos**.
3. En **Modelos**, usa **Comprobar** para verificar cada modelo.

## Agentes

En cualquier agente compatible con OpenAI:

| Campo | Valor |
|---|---|
| URL base | `http://127.0.0.1:8768/v1` |
| API key | el token que muestra el panel en Conexión |

Los modelos del catálogo aparecen en el selector del agente.

## Comandos útiles

```sh
launchctl kickstart -k "gui/$(id -u)/com.svgvisual.selva-api"   # reiniciar
launchctl bootout "gui/$(id -u)/com.svgvisual.selva-api"        # detener
tail -f "$HOME/.config/svgvisual/selva/data/selva-api.log"      # registro
```

## Arquitectura

| Archivo | Función |
|---|---|
| `server.py` | Servidor HTTP local, API compatible con OpenAI y panel |
| `detect.py` | Detección de modelos gratuitos en el catálogo del proveedor |
| `health.py` | Comprobación de salud por modelo |
| `control.py` | Agentes, presets y validación de proveedores |
| `keychain.py` | Claves en el Llavero de macOS |
| `logos.py` | Marcas oficiales de proveedores y agentes |
| `connect_agents.py` | Conecta OpenCode, Kilo, ZCode y DeepSeek Harness |
| `panel.html`, `app.js`, `styles.css` | Interfaz |

## Seguridad

- Las claves nunca se escriben en JSON, logs ni argumentos de proceso.
- El panel valida sesión local y cabecera anti-CSRF en cada acción.
- El host y el origen se comprueban contra `127.0.0.1`.
- `catalog.json` y `health.json` son estado local y están en `.gitignore`.

## Pruebas

```sh
python3 -m unittest discover -s tests -v
```

## Licencia

Uso interno de SVG Visual. Las marcas de los proveedores pertenecen a sus dueños.
