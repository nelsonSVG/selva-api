# Selva API Gateway

Gateway local de modelos para el equipo **SELVA**. Una sola URL (`http://127.0.0.1:8768/v1` para OpenAI y `http://127.0.0.1:8768` para Anthropic/Claude Code) y una sola clave para conectar OpenCode, KiloCode, ZCode, DeepSeek Harness, Codex CLI, Claude Code y Antigravity con rotación de claves gratuitas y failover automático.

- **Endpoint OpenAI**: `http://127.0.0.1:8768/v1`
- **Endpoint Anthropic (Claude Code)**: `http://127.0.0.1:8768/v1/messages`
- **Panel de control**: `http://127.0.0.1:8768`
- **Solo loopback**: escucha únicamente en `127.0.0.1`.
- **Almacenamiento seguro**: Llavero de macOS (`security`) o almacén local `0600` en Linux y Windows, con soporte para múltiples claves de respaldo por proveedor.

## Proveedores incluidos

- **Catálogos dinámicos**: Selva consulta los proveedores compatibles al arrancar, al registrar claves y cada hora. La disponibilidad y el precio dependen de cada cuenta. Los conectores locales se revisan cada 10 minutos y tras cambios del catálogo.
- **APINEX [PROMO]**: selección explícita, fuera de Auto. Se cruzan catálogo público, permisos de cuenta y pruebas sintéticas de chat y herramientas. Las comprobaciones consumen cuota.
- **En catálogo para verificar o con trial**: **Mistral** `[VERIFICAR]`, **Requesty** `[VERIFICAR]`, **SenseNova** `[VERIFICAR]`, **SEA-LION** `[PROMO]` trial y **Cohere** `[PROMO]` trial (sin uso comercial).
- **Descubribles en 1 clic**: **Cerebras Inference** y **GitHub Models**.
- **Opcionales de pago y personalizados**: **OpenAI**, **Anthropic**, **DeepSeek Direct**, **Moonshot / Kimi**, **Z.ai / GLM**, **Together AI** o cualquier endpoint HTTPS compatible con OpenAI.

## Rutas inteligentes y failover (`selva/auto-*`)

- `selva/auto-agentic`: Programación agéntica y tool-calling (OpenCode, KiloCode, Claude Code, Codex).
- `selva/auto-vibecoding`: Vibecoding e iteración UI rápida.
- `selva/auto-reasoning`: Planificación y debugging (DeepSeek R1, Qwen3, Nemotron, Fortytwo).
- `selva/auto-fast`: Mínima latencia para autocompletado y diffs pequeños.
- `selva/auto-long`: Contexto largo de 1M–4M tokens.
- `selva/auto`: Respaldo general entre todos los proveedores con clave activa.

Por defecto, las rutas `selva/auto-*` se mantienen estrictamente en modelos **Gratis ($0)**. Si añades un proveedor de pago, puedes activar el fallback opcional desde **Guía y rutas** y aun así los modelos gratuitos siempre tendrán prioridad. Si un proveedor responde `429` o `503`, Selva rota a la siguiente clave de respaldo o al siguiente proveedor sano automáticamente. Con varias claves por proveedor (botón **+ Respaldo** en el panel, por ejemplo claves de proyectos distintos de Google AI Studio), la clave que agota su quota queda en pausa por clave (sin castigar al modelo ni a las demás claves), se honra `Retry-After` si el proveedor lo envía, y el panel muestra `en pausa ~N min (quota)` junto a la clave afectada. La respuesta incluye el encabezado `X-Selva-Key-Index` con el índice de la clave que atendió.

## Instalación en tu laptop o computador

### macOS sin Terminal (instalador)

1. Descarga el DMG desde [GitHub Releases](https://github.com/nelsonSVG/selva-api/releases/latest).
2. Arrastra **Selva API** a **Applications**.
3. Abre la app desde Applications. Ella sola instala el servidor, lo
   deja levantado en `http://127.0.0.1:8768` y abre el panel.

El instalador ya incluye Python para Apple Silicon e Intel. En el menú
**Selva API** está la opción **Iniciar Selva API al iniciar sesión**:
si está activada arranca al iniciar sesión; si se desactiva, arranca
cuando abres la app. En ambos casos el servicio queda con KeepAlive.

### macOS y Linux (desde GitHub, con Terminal)

```sh
git clone https://github.com/svgvisual/selva-api.git
cd selva-api
sh install.sh
```

También puedes iniciarlo manualmente sin instalar servicio en segundo plano:

```sh
python3 server.py
```

### Windows (PowerShell)

```powershell
git clone https://github.com/svgvisual/selva-api.git
cd selva-api
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

### Desinstalar (macOS / Linux)

```sh
sh uninstall.sh
```

## Uso en 4 pasos

Abre `http://127.0.0.1:8768`:

1. **Proveedores**: pega la API key de cada proveedor gratuito (y claves de respaldo `+ Respaldo` para rotación automática), o añade proveedores opcionales de pago.
2. **Descubrir y Revista IA**: ejecuta el **Agente de descubrimiento** para detectar nuevos modelos `-free` / `:free`, inspeccionar qué modelos ofrece cada proveedor gratuito y explorar lanzamientos open source, GitHub (ArtCraft, Graphite), GenAI/Marketing y canales de YouTube/Reddit/Gizmodo.
3. **Equipo Local (8 GB / 16 GB)**: analiza automáticamente la RAM, CPU y GPU de tu laptop (o simula perfiles de 8 GB / 16 GB) para ver qué modelos open source corren en local vía Ollama, manteniendo siempre prioridad en APIs gratuitas en la nube.
4. **Rutas y Guía / Modelos**: consulta qué ruta `selva/auto-*` conviene según el flujo, configura si permites respaldo de pago y verifica salud/latencia real.
5. **Conexión**: pulsa **Conectar todos** para configurar OpenCode, KiloCode, ZCode, DeepSeek Harness, Codex CLI y Claude Code sin sobrescribir otras cuentas.

## Arquitectura

| Archivo | Función |
|---|---|
| `server.py` | Servidor HTTP local, proxy `/v1/chat/completions` y `/v1/messages` con failover |
| `routing.py` | Rutas virtuales `selva/auto-*` (prioridad APIs `$0`), guía de flujos y traductor Anthropic ↔ OpenAI |
| `control.py` | Bootstrap/migración de catálogo (`v3`), estado de 7 agentes y validación |
| `detect.py` | Detección de modelos en `/models` del proveedor, clasificación gratis/pago y soporte local Ollama/LM Studio |
| `discover_radar.py` | Agente de descubrimiento multi-fuente y revista IA con portadas y fuentes curadas (YouTube, Reddit, Gizmodo, GitHub, Quora) |
| `hardware.py` | Analizador de hardware (RAM, CPU, GPU/Apple Silicon) y recomendación de modelos open source para laptops |
| `health.py` | Comprobación de salud, latencia y cooldowns por límite 429 |
| `keychain.py` | Pool multi-clave en Llavero de macOS y almacén local `0600` multiplataforma |
| `logos.py` | Marcas oficiales de proveedores, agentes y modelos + portadas editoriales |
| `connect_agents.py` | Configura OpenCode, KiloCode, ZCode, DeepSeek Harness, Codex CLI y Claude Code |
| `panel.html`, `app.js`, `styles.css` | Interfaz web con tema claro/oscuro y barra lateral colapsable y redimensionable |
| `install.sh`, `install.ps1`, `uninstall.sh` | Instaladores multiplataforma |

## Pruebas

```sh
python3 -m unittest discover -s tests -v
```
